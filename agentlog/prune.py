"""Manual prune: remove exports of tiny stale conversations on demand.

Nothing is deleted automatically - the GUI button / `agentlog.py prune`
collects the candidates first (dry run), then removes them after the user
confirms. Pruned groups get a state marker with the same (mtime, size) the
export ingestion would compute, so the next scan's dedupe skips them and
they are NOT regenerated. Orphan files (whose source transcripts are gone
already, e.g. a deleted project) have no source left and can never come
back either.
"""
import os
import re
import json
from collections import Counter
from datetime import datetime, timezone

from . import config
from .export import _EXPORT_EXTS
from .extract import should_prune
from .parsers import AGENTS
from .timeutil import path_tail

_MSG_RE = re.compile(r"Messages:\**\s*(\d+)")
_MESSAGE_TIME_RE = re.compile(r"^(?:##\s+)?\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\]\s*(?:User|Assistant)\b")


def _read_header_msg_count(path):
    """Messages count from an export header ('?' when unknown)."""
    try:
        if path.lower().endswith(".json"):
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            return len(data["messages"]) if isinstance(data, dict) and isinstance(data.get("messages"), list) else None
        with open(path, encoding="utf-8") as fh:
            for _ in range(12):
                line = fh.readline()
                if not line:
                    break
                m = _MSG_RE.search(line)
                if m:
                    return int(m.group(1))
    except (OSError, ValueError, UnicodeError):
        pass
    return None


def _orphan_recent(path, hours):
    """Prefer actual message dates, not the date an old archive was rewritten."""
    times = []
    if path.lower().endswith(".json"):
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        values = [m.get("time") for m in data.get("messages", []) if isinstance(m, dict)]
    else:
        with open(path, encoding="utf-8") as fh:
            values = [m.group(1) for line in fh if (m := _MESSAGE_TIME_RE.match(line))]
    for value in values:
        try:
            times.append(datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc))
        except (TypeError, ValueError):
            continue
    if times:
        return (datetime.now(timezone.utc) + config.BJ - max(times)).total_seconds() <= hours * 3600
    return datetime.now().timestamp() - os.path.getmtime(path) <= hours * 3600


def _iter_export_files(agent):
    """Yield (dir, filename) for every export file of one agent."""
    adir = os.path.join(config.OUTPUT_ROOT, agent)
    for sub in ("", config.THINKING_DIR):
        d = os.path.join(adir, sub) if sub else adir
        if not os.path.isdir(d):
            continue
        for fn in os.listdir(d):
            stem, dot, ext = fn.rpartition(".")
            if dot and ext.lower() in _EXPORT_EXTS:
                yield d, fn, stem


def _collect_source_groups(agents=None, include_db=True,
                           include_capture=True, failures=None):
    """All conversation groups from every source, as
    {(agent, stem): (key, mtime, size, msgs)} plus per-agent stem sets."""
    from .daemon import collect_jsonl_groups, log
    from .capture import collect_capture_exports
    from .opencode_db import collect_opencode_groups

    groups = {}
    live_stems = {}   # agent -> set of stems backed by live source data
    for watch in (agents if agents is not None else AGENTS):
        agent = watch["agent"]
        if watch.get("source") == "opencode_db":
            if not include_db:
                continue
            try:
                collected = collect_opencode_groups(strict=True)
            except Exception as e:
                log(f"[prune] opencode collect failed: {e}")
                if failures is not None:
                    failures.add(agent)
                continue
            for (cwd, gtitle), g in collected.items():
                stem = f"{path_tail(cwd)}-{gtitle}"
                groups[(agent, stem)] = (f"opencode-db:grp:{cwd}|{gtitle}",
                                         g["tupdate"] / 1000.0,
                                         len(g["msgs"]), g["msgs"])
                live_stems.setdefault(agent, set()).add(stem)
        else:
            try:
                errors = []
                collected = collect_jsonl_groups(watch, errors=errors)
                if errors and failures is not None:
                    failures.add(agent)
            except Exception as e:
                log(f"[prune] {agent} collect failed: {e}")
                if failures is not None:
                    failures.add(agent)
                continue
            for (cwd, title), g in collected.items():
                stem = f"{path_tail(cwd)}-{title}"
                groups[(agent, stem)] = (f"{agent}:grp:{cwd}|{title}",
                                         g["mtime"], len(g["msgs"]),
                                         g["msgs"])
                live_stems.setdefault(agent, set()).add(stem)
    if include_capture:
        try:
            capture_groups = list(collect_capture_exports().items())
        except Exception as e:
            from .daemon import log as _log
            _log(f"[prune] capture collect failed: {e}")
            if failures is not None:
                failures.add("*")
            capture_groups = []
    else:
        capture_groups = []
    for ck, p in capture_groups:
        stem = path_tail(p["cwd"])
        groups[(p["agent"], stem)] = ("capture:" + ck, p["mtime"],
                                      p["size"], p["msgs"])
        live_stems.setdefault(p["agent"], set()).add(stem)
    return groups, live_stems


def prune_exports(state, min_messages=None, hours=None, dry_run=False,
                  agents=None, include_db=True, include_capture=True,
                  details=None, approved_files=None):
    """Collect (dry_run=True) or delete (dry_run=False) exports of tiny
    stale conversations. Returns the list of affected file paths. `agents`
    and the include_* flags exist so tests can point the collection at
    fixture sources."""
    from .daemon import log
    min_messages = config.MIN_MESSAGES if min_messages is None else min_messages
    hours = config.PRUNE_AFTER_HOURS if hours is None else hours
    if min_messages < 0 or hours < 0:
        raise ValueError("Cleanup thresholds cannot be negative")
    stats = details if details is not None else {}
    stats.update(total=0, candidates=0, removed=0, min_messages=min_messages, hours=hours,
                 skipped={}, errors={})
    failed_sources = set()
    groups, live_stems = _collect_source_groups(
        agents, include_db=include_db, include_capture=include_capture, failures=failed_sources)
    skipped = Counter()
    unapproved_keys = set()
    files = {}  # path -> source fingerprint, or None for an orphan
    if os.path.isdir(config.OUTPUT_ROOT):
        for agent in os.listdir(config.OUTPUT_ROOT):
            for d, fn, stem in _iter_export_files(agent):
                full = os.path.join(d, fn)
                stats["total"] += 1
                reason = None
                fingerprint = None
                try:
                    if agent in failed_sources or "*" in failed_sources:
                        reason = "source_unavailable"
                    elif (agent, stem) in groups:
                        key, mtime, size, msgs = groups[(agent, stem)]
                        if len(msgs) > min_messages:
                            reason = "above_threshold"
                        elif not any(m[0] is not None for m in msgs):
                            reason = "no_timestamp"
                        elif not should_prune(msgs, min_messages, hours):
                            reason = "recent"
                        else:
                            fingerprint = key, mtime, size
                    else:
                        count = _read_header_msg_count(full)
                        if count is None:
                            reason = "unknown_count"
                        elif count > min_messages:
                            reason = "above_threshold"
                        elif _orphan_recent(full, hours):
                            reason = "recent"
                except (OSError, ValueError, UnicodeError) as exc:
                    reason = "unreadable"
                    stats["errors"][full] = str(exc)
                    log(f"[prune-read-error] {full}: {exc}", "ERROR", exc_info=True)
                if reason:
                    skipped[reason] += 1
                    continue
                if approved_files is not None and full not in approved_files:
                    skipped["not_approved"] += 1
                    if fingerprint:
                        unapproved_keys.add(fingerprint[0])
                    continue
                files[full] = fingerprint
    stats["candidates"] = len(files)
    stats["skipped"] = dict(skipped)
    removed = []
    if not dry_run:
        failed_keys = set(unapproved_keys)
        for f, fingerprint in files.items():
            try:
                os.remove(f)
                removed.append(f)
                log(f"[prune-remove] {f}")
            except FileNotFoundError:
                pass
            except OSError as exc:
                stats["errors"][f] = str(exc)
                if fingerprint:
                    failed_keys.add(fingerprint[0])
                log(f"[prune-delete-error] {f}: {exc}", "ERROR", exc_info=True)
        for fingerprint in {fp for fp in files.values() if fp is not None}:
            key, mtime, size = fingerprint
            if key in failed_keys:
                continue
            state[key] = {"mtime": mtime, "size": size, "out": None,
                          "pruned": True}
    stats["removed"] = len(removed)
    log("[prune-summary] " + json.dumps({"dry_run": dry_run, **stats}, ensure_ascii=False))
    return sorted(files) if dry_run else sorted(removed)


def prune_and_save(**kwargs):
    """Serialize cleanup with daemon/manual scans, including its state markers."""
    from .daemon import load_state, save_state, state_transaction
    with state_transaction():
        state = load_state()
        result = prune_exports(state, **kwargs)
        if not kwargs.get("dry_run", False):
            save_state(state)
        return result


def format_prune_feedback(details, language="zh", preview=False):
    count = details.get("candidates" if preview else "removed", 0)
    skipped = details.get("skipped", {})
    hours, threshold = details.get("hours", config.PRUNE_AFTER_HOURS), details.get("min_messages", config.MIN_MESSAGES)
    if language == "en":
        parts = [("Eligible: %d archives." if preview else "Removed: %d archives.") % count]
        if skipped.get("recent"):
            parts.append("Kept %d small archives active within %g hours." % (skipped["recent"], hours))
        if skipped.get("above_threshold"):
            parts.append("Kept %d archives exceeding %d messages (questions + answers)." % (skipped["above_threshold"], threshold))
        other = sum(n for reason, n in skipped.items() if reason not in ("recent", "above_threshold"))
        if other:
            parts.append("Kept %d archives without enough information or approval to remove." % other)
        if details.get("errors"):
            parts.append("%d file operations failed; see the runtime log." % len(details["errors"]))
    else:
        parts = [("可清理 %d 份归档。" if preview else "已清理 %d 份归档。") % count]
        if skipped.get("recent"):
            parts.append("另有 %d 份小会话因未满 %g 小时而保留。" % (skipped["recent"], hours))
        if skipped.get("above_threshold"):
            parts.append("%d 份超过 %d 条消息（提问和回答合计），予以保留。" % (skipped["above_threshold"], threshold))
        other = sum(n for reason, n in skipped.items() if reason not in ("recent", "above_threshold"))
        if other:
            parts.append("%d 份因缺少可靠信息或不在确认范围内而保留。" % other)
        if details.get("errors"):
            parts.append("%d 项文件操作失败，详情请查看运行日志。" % len(details["errors"]))
    return "\n".join(parts)
