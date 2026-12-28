"""Session-list data collection (opencode SQLite + JSONL agents).

Pure data layer, no tkinter - directly unit-testable.
"""
import os
import sqlite3
from datetime import datetime

from .. import extract as _extract
from ..opencode_db import collect_opencode_groups, opencode_db_path
from ..parsers import AGENTS, iter_transcript_sources, parse_transcript, transcript_mtime
from ..timeutil import parse_ts

# (agent, project, title, sid_short, start_time, update_time, msg_count, full_sid, cwd)
class Session(tuple):
    """Keep the nine-field tuple API, with a separate display-only client."""
    def __new__(cls, fields, client="", archive_stem=""):
        obj = super().__new__(cls, fields)
        obj.client = client
        obj.archive_stem = archive_stem
        return obj

    @property
    def agent_label(self):
        return self.client or self[0]


def collect_sessions(sel_agent="全部", search_key=""):
    """Return all known sessions across agents, newest first."""
    sessions = []
    agents_set = set()

    # 1. opencode sessions from the SQLite database
    if opencode_db_path():
        try:
            db_sessions = collect_opencode_groups()
        except (OSError, sqlite3.Error):
            db_sessions = {}
        for sid, group in db_sessions.items():
            directory, title = group["cwd"], group["title"]
            sid_short = (sid[4:] if sid.startswith("ses_") else sid)[:8]
            start_dt = parse_ts(group["tcreate"])
            update_dt = parse_ts(group["tupdate"])
            start_time = start_dt.strftime("%Y-%m-%d %H:%M") if start_dt else "unknown"
            update_time = update_dt.strftime("%Y-%m-%d %H:%M") if update_dt else "unknown"
            agent = "opencode"
            agents_set.add(agent)
            if sel_agent != "全部" and agent != sel_agent:
                continue
            if search_key and not any(search_key in value.lower()
                                      for value in (directory, title, sid, agent)):
                continue
            sessions.append(Session((agent, directory, title, sid_short, start_time, update_time,
                                     len(group["msgs"]), sid, directory), archive_stem=group["stem"]))

    # 2. All configured JSONL agents, including Codex and custom entries.
    for watch in AGENTS:
        if watch.get("source") == "opencode_db":
            continue
        agent_name = watch["agent"]
        for paths in iter_transcript_sources(watch):
            full_path = paths[0]
            try:
                (cwd, sid, title, start_dt, msgs), client = parse_transcript(watch, paths)
            except Exception:
                continue
            if not msgs:
                continue
            if not sid:
                sid = os.path.basename(full_path)[:-6]  # strip ".jsonl"
            sid_clean = sid[4:] if sid.startswith("ses_") else sid
            sid_short = sid_clean[:8] if len(sid_clean) > 8 else sid_clean
            conv_title = _extract.clean_title(title) or _extract.first_user_title(msgs)
            try:
                mtime = transcript_mtime(paths)
            except OSError:
                continue
            project = cwd or "unknown"
            start_time = start_dt.strftime("%Y-%m-%d %H:%M") if start_dt else "unknown"
            update_time = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")
            agents_set.add(agent_name)
            if sel_agent != "全部" and agent_name != sel_agent:
                continue
            if search_key:
                if (search_key not in project.lower()
                        and search_key not in (conv_title or "").lower()
                        and search_key not in sid_short.lower()
                        and search_key not in agent_name.lower()):
                    continue
            sessions.append(Session((agent_name, project, conv_title, sid_short,
                             start_time, update_time, len(msgs), sid,
                             cwd or ""), client=client))

    sessions.sort(key=lambda x: x[5], reverse=True)
    return sessions, sorted(agents_set)
