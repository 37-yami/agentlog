"""opencode SQLite ingestion (newer builds store sessions in a database)."""
import json
import os
import re
import sqlite3

from . import config
from .capture import covered_key, norm_cwd
from .config import DROP_PRE_TOOL_ASSISTANT
from .export import cleanup_exports, write_export
from .extract import clean_title, first_user_title, is_probe
from .timeutil import parse_ts, path_tail

FORK_SUFFIX_RE = re.compile(r"\s*[（(]fork\s*#\d+[）)]\s*$", re.IGNORECASE)


def opencode_title(title, msgs):
    title = (title or "").strip()
    fork = FORK_SUFFIX_RE.search(title)
    if fork:
        suffix = fork[0].strip()
        limit = max(1, 40 - len(suffix) - 1)
        base = clean_title(title[:fork.start()], limit) or first_user_title(msgs, limit)
        return f"{base} {suffix}".strip()
    return clean_title(title) or first_user_title(msgs) or "Untitled"


def log(msg):
    """Lazy forward to daemon.log (daemon imports this module at top level,
    so importing daemon back here at import time would be circular)."""
    from .daemon import log as _log
    return _log(msg)


def opencode_db_path():
    for p in (os.path.expanduser("~/.local/share/opencode/opencode.db"),
              os.path.expanduser("~/.config/opencode/opencode.db")):
        if os.path.exists(p):
            return p
    return None


def _append_db_message(msgs, m, role, chunks, other_parts, has_tool, mtc):
    text = "\n".join(chunks).strip()
    # opencode keeps "narrating while acting" texts in the same
    # assistant message as the tool parts; the final answer comes
    # as a plain text message without tools. Mirror the
    # DROP_PRE_TOOL_ASSISTANT rule here.
    if role == "assistant" and DROP_PRE_TOOL_ASSISTANT and has_tool:
        text = ""
    thinking = "\n".join(other_parts).strip()
    if not text:
        return
    ts = (m.get("time") or {}).get("created") or mtc
    msgs.append((parse_ts(ts), role, text, thinking))


def _read_legacy_session_messages(con, sid):
    """Messages from the legacy `message`/`part` tables."""
    msgs = []
    cur2 = con.cursor()
    cur2.execute("SELECT id, data, time_created FROM message "
                 "WHERE session_id=? ORDER BY time_created ASC", (sid,))
    for mid, mdata, mtc in cur2.fetchall():
        try:
            m = json.loads(mdata)
        except Exception:
            continue
        role = m.get("role")
        if role not in ("user", "assistant"):
            continue
        chunks = []
        other_parts = []
        has_tool = False
        cur3 = con.cursor()
        cur3.execute("SELECT data FROM part WHERE message_id=? "
                     "ORDER BY time_created ASC", (mid,))
        for (pdata,) in cur3.fetchall():
            try:
                p = json.loads(pdata)
            except Exception:
                continue
            ptype = p.get("type")
            if ptype == "text":
                t = p.get("text")
                if t:
                    chunks.append(t)
            else:
                if ptype and ptype.startswith("tool"):
                    has_tool = True
                # All non-text parts go to thinking (reasoning, tool, step-start, etc.)
                t = p.get("text") or p.get("reasoning") or p.get("tool") or ""
                if t:
                    if isinstance(t, dict):
                        t = json.dumps(t, ensure_ascii=False)
                    other_parts.append(f"[{ptype}] {t}")
        _append_db_message(msgs, m, role, chunks, other_parts, has_tool, mtc)
    return msgs


def _read_session_v2_messages(con, sid):
    """Messages from the newer event-sourced `session_message` table, where
    user text and assistant content parts are embedded in the message JSON."""
    msgs = []
    cur2 = con.cursor()
    # Newer builds normalize assistant content into session_part and leave
    # content=[] in session_message. Older v2 databases embed content inline.
    parts = {}
    try:
        for mid, ptype, pdata in con.execute(
                "SELECT message_id, type, data FROM session_part "
                "WHERE session_id=? ORDER BY message_id, ordinal", (sid,)):
            try:
                part = json.loads(pdata)
            except (ValueError, TypeError):
                continue
            if isinstance(part, dict):
                part.setdefault("type", ptype)
                parts.setdefault(mid, []).append(part)
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc).lower():
            raise
    cur2.execute("SELECT id, type, data, time_created FROM session_message "
                 "WHERE session_id=? ORDER BY seq ASC", (sid,))
    for mid, mtype, mdata, mtc in cur2.fetchall():
        if mtype not in ("user", "assistant"):
            continue
        try:
            m = json.loads(mdata)
        except Exception:
            continue
        chunks = []
        other_parts = []
        has_tool = False
        if mtype == "user":
            t = m.get("text")
            if t:
                chunks.append(t)
        else:
            # Prefer the authoritative part table when both representations
            # exist during migration; never concatenate both copies.
            for p in parts.get(mid, m.get("content") or []):
                if not isinstance(p, dict):
                    continue
                ptype = p.get("type")
                if ptype == "text":
                    t = p.get("text")
                    if t:
                        chunks.append(t)
                    continue
                if ptype == "tool":
                    has_tool = True
                    st = p.get("state") or {}
                    t = st.get("input") or ""
                else:
                    t = p.get("text") or p.get("reasoning") or ""
                if t:
                    if isinstance(t, (dict, list)):
                        t = json.dumps(t, ensure_ascii=False)
                    other_parts.append(f"[{ptype}] {t}")
        _append_db_message(msgs, m, mtype, chunks, other_parts, has_tool, mtc)
    return msgs


def collect_opencode_groups(strict=False):
    """Collect OpenCode conversations keyed by SQLite session ID."""
    dbp = opencode_db_path()
    if not dbp:
        return {}
    try:
        con = sqlite3.connect(f"file:{dbp}?mode=ro", uri=True)
    except Exception as e:
        log(f"[opencode-db] cannot open {dbp}: {e}")
        if strict:
            raise
        return {}
    try:
        sessions = {}
        # v2 supersedes legacy data for any session present in both tables.
        for table, reader in (("session", _read_legacy_session_messages),
                              ("session_v2", _read_session_v2_messages)):
            try:
                rows = con.execute(f"SELECT id, directory, title, time_created, time_updated, "
                                   f"parent_id FROM {table}").fetchall()
            except sqlite3.OperationalError as e:
                if strict and "no such table" not in str(e).lower():
                    raise
                continue
            for sid, cwd, title, created, updated, parent in rows:
                sessions[sid] = cwd, title, created, updated, parent, reader

        groups = {}
        for sid, (cwd, title, created, updated, parent, reader) in sorted(
                sessions.items(), key=lambda entry: (entry[1][2] or 0, entry[0])):
            # Parent IDs normally identify internal subagents. Also accept a
            # fork title when a database stores a link to its original session.
            if not cwd or (parent and not FORK_SUFFIX_RE.search(title or "")):
                continue
            cwd = norm_cwd(cwd)
            msgs = reader(con, sid)
            if not msgs or is_probe(msgs):
                continue
            title = opencode_title(title, msgs)
            groups[sid] = {"cwd": cwd, "title": title, "tcreate": created,
                           "tupdate": updated or created or 0,
                           "msgs": sorted(msgs, key=lambda m: (m[0] is None, m[0])),
                           "source_files": [os.path.abspath(dbp)],
                           "key": f"opencode-db:session:{sid}",
                           "stem": f"{path_tail(cwd)}-{title}"}

        # Keep existing readable filenames when possible. Disambiguate titles
        # that collide after truncation, sanitization or case folding.
        reserved = {g["stem"].casefold() for g in groups.values()}
        used = set()
        for sid, g in groups.items():
            stem = g["stem"]
            if stem.casefold() in used:
                stem = f"{stem}-{sid}"
                while stem.casefold() in reserved or stem.casefold() in used:
                    stem = f"{stem}-{sid}"
            g["stem"] = stem
            used.add(stem.casefold())
        return groups
    finally:
        con.close()


def ingest_opencode_db(watch, state):
    """Export one file per OpenCode session, including forked sessions."""
    agent = watch["agent"]
    groups = collect_opencode_groups()
    if not groups:
        return
    for sid, g in groups.items():
        mtime, size = g["tupdate"] / 1000.0, len(g["msgs"])
        if g["key"] not in state and g["stem"] == f'{path_tail(g["cwd"])}-{g["title"]}':
            legacy = state.get(f'opencode-db:grp:{g["cwd"]}|{g["title"]}', {})
            if legacy.get("pruned") and (legacy.get("mtime"), legacy.get("size")) == (mtime, size):
                state[g["key"]] = legacy.copy()
        # Proxy archives aggregate by project and cannot identify fork sessions.
        write_export(agent, g["cwd"], sid, parse_ts(g["tcreate"]), g["msgs"],
                     g["key"], mtime, size, state,
                     stem=g["stem"],
                     include_thinking=config.INCLUDE_THINKING,
                     output_formats=config.OUTPUT_FORMATS)
    keep = {g["stem"] for g in groups.values()}
    for cwd in {g["cwd"] for g in groups.values()}:
        if covered_key(agent, cwd) in state.get("_capture_covered", {}):
            continue
        cleanup_exports(agent, cwd, keep, log=log)
