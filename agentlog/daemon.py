"""Daemon: scan orchestration, JSONL ingestion and the watch loop."""
import json
import os
import time
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone

from . import config
from .capture import CAPTURE_DIR, PROXY_PORT, covered_key, ingest_capture, norm_cwd
from .config import (LOG_FILE, POLL_SECONDS,
                     STATE_FILE)
from .export import cleanup_exports, write_export
from .extract import clean_title, first_user_title, is_probe
from .opencode_db import ingest_opencode_db
from .parsers import AGENTS, iter_transcript_sources, parse_transcript, transcript_mtime
from .clients import codex_client_label
from .timeutil import fmt, path_tail
from .diagnostics import write_log
from .runtime_lock import file_lock


def log(msg, level="INFO", exc_info=False):
    write_log(msg, level=level, exc_info=exc_info)


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as fh:
            value = json.load(fh)
            if not isinstance(value, dict):
                raise ValueError("state must be an object")
            return value
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        log("[state] unable to read state", "ERROR", exc_info=True)
        return {}


def save_state(state):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("w", dir=os.path.dirname(STATE_FILE), prefix=".agentlog-state-",
                                         encoding="utf-8", delete=False) as fh:
            temporary = fh.name
            json.dump(state, fh)
        os.replace(temporary, STATE_FILE)
    except OSError:
        log("[state] unable to save state", "ERROR", exc_info=True)
        raise
    finally:
        if temporary and os.path.exists(temporary):
            os.remove(temporary)


@contextmanager
def state_transaction():
    with file_lock(STATE_FILE + ".lock"):
        yield


def scan_and_save(reset=False):
    """Read fresh state under the same lock used by manual cleanup.

    A daemon must not overwrite a GUI's prune markers with its old in-memory
    snapshot. Format changes invalidate render caches but keep prune markers.
    """
    with state_transaction():
        state = load_state()
        if reset:
            state = {key: value for key, value in state.items()
                     if isinstance(value, dict) and value.get("pruned")}
        scan_once(state)
        save_state(state)


def collect_jsonl_groups(watch, errors=None):
    """Collect one agent's JSONL transcripts into conversation groups:
    (cwd, title) -> {"msgs": [deduped, chronological], "start", "mtime"}.

    Shared by the export ingestion and the manual prune so both see exactly
    the same grouping (and therefore the same dedupe keys)."""
    groups = {}
    for paths in iter_transcript_sources(watch):
        path = paths[0]
        try:
            mtime = transcript_mtime(paths)
        except OSError:
            if errors is not None:
                errors.append(path)
            continue
        try:
            (cwd, sid, title, start, msgs), client = parse_transcript(watch, paths)
        except Exception as e:
            log(f"[parse-error] {path}: {e}", "ERROR", exc_info=True)
            if errors is not None:
                errors.append(path)
            continue
        cwd = norm_cwd(cwd)
        if not cwd or not msgs:
            continue
        # Skip connectivity probes (same rule as the opencode ingestion).
        if is_probe(msgs):
            continue
        title = clean_title(title) or first_user_title(msgs)
        if not title:
            continue
        g = groups.setdefault((cwd, title),
                              {"msgs": [], "start": None, "mtime": 0.0, "clients": set()})
        g["msgs"].extend(msgs)
        if g["start"] is None:
            g["start"] = start
        g["mtime"] = max(g["mtime"], mtime)
        if client:
            g["clients"].add(client)
    for g in groups.values():
        seen = set()
        uniq = []
        for m in g["msgs"]:
            k = (m[0], m[1], m[2])
            if k in seen:
                continue
            seen.add(k)
            uniq.append(m)
        uniq.sort(key=lambda m: (m[0] is None, m[0]))
        g["msgs"] = uniq
    return groups


def ingest_jsonl_agent(watch, state):
    """Scrape one agent's JSONL transcripts and export one merged file per
    conversation group (see collect_jsonl_groups for the grouping rules)."""
    agent = watch["agent"]
    groups = collect_jsonl_groups(watch)
    # Export one merged file per conversation group.
    keep = {}   # cwd -> set of stems still valid
    for (cwd, title), g in groups.items():
        # The proxy capture is authoritative for covered projects.
        if covered_key(agent, cwd) in state.get("_capture_covered", {}):
            continue
        key = f"{agent}:grp:{cwd}|{title}"
        stem = f"{path_tail(cwd)}-{title}"
        write_export(agent, cwd, None, g["start"], g["msgs"], key,
                     g["mtime"], len(g["msgs"]), state, title=title,
                     include_thinking=config.INCLUDE_THINKING,
                     output_formats=config.OUTPUT_FORMATS,
                     client=codex_client_label(g["clients"]) if agent == "codex" else None)
        keep.setdefault(cwd, set()).add(stem)
    # Drop superseded files (per-session exports, older merges, or everything
    # when the capture covers the project).
    for cwd in {c for (c, _t) in groups}:
        if covered_key(agent, cwd) in state.get("_capture_covered", {}):
            continue  # the untitled export belongs to capture, not this scan
        cleanup_exports(agent, cwd, keep.get(cwd, set()), log=log)


def start_proxy_thread():
    """Local routing proxy: agents point their API endpoint at
    http://127.0.0.1:<PROXY_PORT>/<agent>[/<upstream-host>]/ and every Q/A
    turn is captured at request time into capture/<agent>/<YYYYMMDD>.jsonl."""
    import threading
    if os.environ.get("AGENTLOG_PROXY", "1") == "0":
        return
    try:
        import agentlog_proxy
    except Exception as e:
        log(f"[proxy] import failed: {e}")
        return
    def _run():
        try:
            agentlog_proxy.serve()
        except Exception as e:
            log(f"[proxy] stopped: {e}")
    threading.Thread(target=_run, daemon=True).start()
    log(f"[proxy] listening on http://127.0.0.1:{PROXY_PORT}")


def scan_once(state):
    try:
        ingest_capture(state)
    except Exception as e:
        log(f"[capture error] {e}")
    for watch in AGENTS:
        if watch.get("source") == "opencode_db":
            try:
                ingest_opencode_db(watch, state)
            except Exception as e:
                log(f"[opencode-db error] {e}")
            continue
        try:
            ingest_jsonl_agent(watch, state)
        except Exception as e:
            log(f"[error] {watch['agent']}: {e}")


def run_loop():
    log("daemon started")
    start_proxy_thread()
    try:
        while True:
            try:
                scan_and_save()
            except Exception:
                log("[scan] scan cycle failed", "ERROR", exc_info=True)
            time.sleep(POLL_SECONDS)
    except KeyboardInterrupt:
        pass
    finally:
        log("daemon stopped")
