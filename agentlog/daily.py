"""Read original messages for a Beijing calendar day, independently of exports.

Files' modification times and conversation start dates are never used to decide
which day a message belongs to. Small old sessions remain available here too.
"""
import json
import os
import re
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from pathlib import Path

from . import config
from .export import same_text
from .capture import collect_capture_groups, covered_key, norm_cwd
from .extract import clean_title, first_user_title
from .opencode_db import collect_opencode_groups
from .parsers import iter_transcript_sources, parse_transcript, load_agents
from .parsers.codex import codex_identity
from .clients import codex_client_label
from .timeutil import fmt, path_tail


@dataclass(frozen=True)
class DayConversation:
    agent: str
    cwd: str
    title: str
    session: str
    source: str
    messages: tuple
    source_files: tuple = ()
    active_dates: tuple = ()
    client: str = ""
    archive_stem: str = ""

    @property
    def time_range(self):
        times = [m[0] for m in self.messages if m[0] is not None]
        return (fmt(min(times)), fmt(max(times))) if times else ("", "")


def archive_paths(conversation, output_root=None):
    """Exact archive lookup; never open another conversation by prefix match."""
    base = path_tail(conversation.cwd)
    stems = [base] if conversation.source == "API proxy" else [base + "-" + clean_title(conversation.title)]
    if conversation.session:
        sid = conversation.session
        short = (sid[4:] if sid.startswith("ses_") else sid)[:8]
        stems.append(base + "-" + short)  # older per-session exports
    if conversation.archive_stem:
        stems = [conversation.archive_stem]
    elif conversation.source.startswith("API proxy") or covered_key(conversation.agent, conversation.cwd) in collect_capture_groups():
        stems = [base] + stems  # routed project archives include native fallback turns
    roots = [Path(output_root or config.OUTPUT_ROOT) / conversation.agent,
             Path(config.HERE) / "exports" / conversation.agent]
    paths = []
    for root in roots:
        for directory in (root, root / config.THINKING_DIR):
            for stem in stems:
                for extension in ("md", "txt", "json"):
                    path = directory / (stem + "." + extension)
                    if path.is_file():
                        paths.append(str(path))
    return tuple(dict.fromkeys(paths))


@dataclass(frozen=True)
class DayReport:
    day: str
    conversations: tuple
    warnings: tuple = ()

    @property
    def agents(self):
        return tuple(sorted({c.agent for c in self.conversations}))

    @property
    def message_count(self):
        return sum(len(c.messages) for c in self.conversations)

    @property
    def question_count(self):
        return sum(m[1] == "user" for c in self.conversations for m in c.messages)

    def select(self, agent=None, conversation=None):
        return replace(self, conversations=tuple(c for c in self.conversations
                       if (not agent or c.agent == agent)
                       and (conversation is None or c == conversation)))

    def select_conversations(self, conversations):
        """Union selected conversations in report order, without duplicates."""
        keys = {(c.agent, c.cwd, c.session or c.title) for c in conversations}
        return replace(self, conversations=tuple(c for c in self.conversations
                       if (c.agent, c.cwd, c.session or c.title) in keys))


def today():
    return (datetime.now(timezone.utc) + config.BJ).date().isoformat()


def _origin(agent, path):
    if agent != "codex":
        return "local transcript"
    sid, priority, source = codex_identity(path)
    if priority == 2:
        return "Codex CLI"
    try:
        with open(path, encoding="utf-8") as fh:
            event = json.loads(fh.readline())
        meta = event.get("payload") or {}
        source = meta.get("source")
        if isinstance(source, str):
            return "Codex / " + source
    except (OSError, ValueError, AttributeError):
        pass
    return "Codex"


def ide_status():
    """Report discovered local stores honestly; never try to decrypt IDE data."""
    statuses = []
    for agent, root in (("workbuddy", os.environ.get("WORKBUDDY_HOME") or "~/.workbuddy"),
                        ("codex", os.environ.get("CODEX_HOME") or "~/.codex")):
        p = Path(os.path.expanduser(root))
        try:
            state = "ready" if p.is_dir() else "not_found"
        except OSError:
            state = "unreadable"
        statuses.append((agent, state, str(p)))
    roots = [Path(os.environ.get("APPDATA", "~")) / name for name in
             ("TRAE", "TRAE CN", "TRAE SOLO", "TRAE SOLO CN", "Trae", "Trae CN")]
    roots += [Path.home() / "Library/Application Support" / name for name in ("Trae", "TRAE", "TRAE CN")]
    roots += [Path.home() / ".config" / name for name in ("Trae", "TRAE", "TRAE CN")]
    found = False
    seen = set()
    for root in roots:
        p = root / "ModularData/ai-agent/database.db"
        key = os.path.normcase(str(p))
        if key in seen:
            continue
        seen.add(key)
        try:
            if not p.is_file():
                continue
        except OSError:
            found = True
            statuses.append(("trae", "unreadable", str(p)))
            continue
        found = True
        try:
            with p.open("rb") as fh:
                header = fh.read(16)
            status = "unsupported_schema" if header == b"SQLite format 3\x00" else "unsupported_format"
        except OSError:
            status = "unreadable"
        statuses.append(("trae", status, str(p)))
    if not found:
        statuses.append(("trae", "not_found", ""))
    return statuses


def collect_day(day=None, agent=None):
    day = day or today()
    selected_day = date.fromisoformat(day)
    if selected_day.isoformat() != day:
        raise ValueError("date must be YYYY-MM-DD")
    return _collect_report(selected_day, agent)


def collect_history(agent=None):
    """Full merged history, also used by routing exports to retain native turns."""
    return _collect_report(None, agent)


def _collect_report(selected_day, agent):
    conversations, warnings = [], []
    merged = {}

    def add(name, cwd, title, sid, source, messages, source_files=(), client="", archive_stem=""):
        if agent and name != agent:
            return
        cwd = norm_cwd(cwd) or "(unknown)"
        # Keep a stable original title when available, even for cross-day chats.
        title = (title if archive_stem else clean_title(title)) or first_user_title(messages) or sid or "Conversation"
        undated = sum(m[0] is None and m[1] in ("user", "assistant") and bool(m[2]) for m in messages)
        if undated:
            warnings.append("%s: %d messages without timestamps omitted" % (name, undated))
        items = [m for m in messages if m[0] is not None
                 and m[1] in ("user", "assistant") and m[2]]
        if not items:
            return False
        # Distinct sessions can have the same first question (e.g. "continue").
        # A real session ID takes precedence over the display title.
        key = name, cwd, sid or title
        if key not in merged:
            merged[key] = [title, sid or "", source, [], set(), set(), set(), archive_stem]
        merged[key][3].extend(items)
        merged[key][4].update(os.path.abspath(p) for p in source_files)
        merged[key][5].update(m[0].date().isoformat() for m in messages if m[0] is not None
                             and m[1] in ("user", "assistant") and m[2])
        if client:
            merged[key][6].add(client)
        return True

    try:
        captured = collect_capture_groups()
    except Exception as exc:
        captured = {}
        warnings.append("capture: " + str(exc))
    for watch in load_agents():
        name = watch["agent"]
        if agent and agent != name:
            continue
        if watch.get("source") == "opencode_db":
            try:
                for sid, group in collect_opencode_groups().items():
                    add(name, group["cwd"], group["title"], sid, "OpenCode SQLite",
                        group["msgs"], group["source_files"], archive_stem=group["stem"])
            except Exception as exc:
                warnings.append(name + ": " + str(exc))
            continue
        for paths in iter_transcript_sources(watch):
            try:
                (cwd, sid, title, start, messages), client = parse_transcript(watch, paths)
                add(name, cwd, title, sid, client or _origin(name, paths[0]), messages, paths, client)
            except Exception as exc:
                warnings.append(name + ": " + str(exc))

    # Prefer routed Q/A content, using native sessions and message times to
    # identify the actual conversation/day. Keep native-only (e.g. free-model)
    # turns instead of suppressing an entire project as soon as routing starts.
    for group in captured.values():
        name, cwd = group["agent"], norm_cwd(group["cwd"]) or "(unknown)"
        if agent and agent != name:
            continue
        candidates = [value for key, value in merged.items()
                      if key[0] == name and covered_key(name, key[1]) == covered_key(name, cwd)
                      and value[2] != "API proxy"]
        for turn in _capture_turns(group):
            ts, user, answer = turn["ts"], turn.get("user", ""), turn.get("assistant", "")
            matches = [(value, i) for value in candidates for i, m in enumerate(value[3])
                       if user and m[1] == "user" and _same_text(m[2], user)]
            # A fork can copy a question and its exact timestamp. The proxy
            # cannot choose between those sessions from the question alone.
            shared_question = name == "opencode" and len({value[1] for value, _ in matches}) > 1
            if shared_question:
                matches = [(value, i) for value, i in matches
                           if answer and any(_same_text(value[3][j][2], answer)
                                             for j in _turn_answers(value[3], i)[1])]
                if len({value[1] for value, _ in matches}) > 1:
                    continue  # the copied answer already exists in both histories
            elif not matches:
                matches = [(value, i) for value in candidates for i, m in enumerate(value[3])
                           if answer and m[1] == "assistant" and _same_text(m[2], answer)]
            if not matches:
                messages = ([(ts, "user", user, "")] if user else []) + (
                    [(ts, "assistant", answer, "")] if answer else [])
                add(name, cwd, "Captured conversation", "", "API proxy", messages,
                    group.get("source_files", ()))
                continue
            value, index = min(matches, key=lambda pair: abs((pair[0][3][pair[1]][0] - ts).total_seconds()))
            messages = value[3]
            if messages[index][1] == "user":
                original = messages[index]
                messages[index] = original[0], "user", user, ""
                stop, answers = _turn_answers(messages, index)
                if answer:
                    target = next((i for i in answers if _same_text(messages[i][2], answer)), answers[-1] if answers else None)
                    if target is None:
                        messages.insert(stop, (ts, "assistant", answer, ""))
                    else:
                        messages[target] = messages[target][0], "assistant", answer, ""
            elif answer:
                messages[index] = messages[index][0], "assistant", answer, ""
            if not value[2].startswith("API proxy"):
                value[2] = "API proxy + " + value[2]
            value[4].update(os.path.abspath(p) for p in group.get("source_files", ()))
            value[5].update(m[0].date().isoformat() for m in messages)

    for (name, cwd, identity), (title, sid, source, messages, files, days, clients, archive_stem) in merged.items():
        unique = {(m[0], m[1], m[2]): m for m in messages if selected_day is None or m[0].date() == selected_day}
        if not unique:
            continue
        ordered = tuple(sorted(unique.values(), key=lambda m: m[0]))
        conversations.append(DayConversation(name, cwd, title, sid, source, ordered,
                                              tuple(sorted(files)), tuple(sorted(days)),
                                              codex_client_label(clients) if name == "codex" else "",
                                              archive_stem))
    conversations.sort(key=lambda c: (c.agent, c.messages[0][0], c.title))
    return DayReport(selected_day.isoformat() if selected_day else "", tuple(conversations), tuple(warnings))


def _same_text(left, right):
    return " ".join(left.split()) == " ".join(right.split())


def _turn_answers(messages, index):
    stop = next((i for i in range(index + 1, len(messages)) if messages[i][1] == "user"), len(messages))
    return stop, [i for i in range(index + 1, stop) if messages[i][1] == "assistant"]


def _capture_turns(group):
    if "turns" in group:
        return sorted(group["turns"], key=lambda turn: turn["ts"])
    turns = []
    for ts, role, text, _ in group["msgs"]:
        if role == "assistant" and turns and turns[-1]["ts"] == ts and not turns[-1].get("assistant"):
            turns[-1]["assistant"] = text
        else:
            turns.append({"ts": ts, "user" if role == "user" else "assistant": text})
    return turns


def _markdown_message(text):
    """Keep message headings below the day/agent/conversation/message outline.

    Normalize both ATX and setext headings; fenced and indented code stays code.
    Close an unfinished fence so it cannot swallow later conversation headings.
    """
    parts = []  # (original line, heading level or zero, heading text)
    fence = None
    paragraph_start = None
    for line in text.splitlines():
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
        if fence:
            parts.append((line, 0, ""))
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= fence[1] and not marker[2].strip():
                fence = None
            paragraph_start = None
            continue
        if marker and (marker[1][0] == "~" or "`" not in marker[2]):
            fence = marker[1][0], len(marker[1])
            parts.append((line, 0, ""))
            paragraph_start = None
            continue
        heading = re.match(r"^ {0,3}(#{1,6})(?:[ \t]+(.*)|[ \t]*)$", line)
        if heading:
            title = re.sub(r"[ \t]+#+[ \t]*$", "", heading[2] or "")
            parts.append((line, len(heading[1]), title))
            paragraph_start = None
        elif paragraph_start is not None and re.fullmatch(r" {0,3}(?:=+|-+)[ \t]*", line):
            title = " ".join(part[0].strip() for part in parts[paragraph_start:])
            parts[paragraph_start:] = [(title, 1 if line.lstrip().startswith("=") else 2, title)]
            paragraph_start = None
        else:
            parts.append((line, 0, ""))
            if (not line.strip() or re.match(r"^(?: {4}|\t| {0,3}(?:>|[-+*](?:[ \t]|$)|\d+[.)][ \t]))", line)
                    or re.fullmatch(r" {0,3}(?:(?:\*[ \t]*){3,}|(?:-[ \t]*){3,}|(?:_[ \t]*){3,})", line)):
                paragraph_start = None
            elif paragraph_start is None:
                paragraph_start = len(parts) - 1
    shallowest = min((level for _, level, _ in parts if level), default=1)
    lines = ["#" * min(6, 5 + level - shallowest) + " " + title if level else line
             for line, level, title in parts]
    if fence:
        lines.append(fence[0] * fence[1])
    return "\n".join(lines)


def render_day(report, output_format="md"):
    if output_format not in ("md", "txt", "json"):
        raise ValueError("unsupported daily export format")
    if output_format == "json":
        return json.dumps({"date": report.day, "timezone": "Asia/Shanghai",
                           "agents": list(report.agents), "warnings": list(report.warnings),
                           "conversations": [
                               {"agent": c.agent, "project": c.cwd, "title": c.title,
                                "session": c.session, "source": c.source,
                                "client": c.client,
                                "source_files": list(c.source_files), "active_dates": list(c.active_dates),
                                "messages": [{"time": fmt(m[0]), "role": m[1], "text": m[2]}
                                             for m in c.messages]}
                               for c in report.conversations]}, ensure_ascii=False, indent=2) + "\n"
    md = output_format == "md"
    lines = [("# " if md else "") + "Daily conversations / " + report.day,
             "Timezone: Asia/Shanghai (UTC+8)",
             "Agents: %d | Conversations: %d | Questions: %d | Messages: %d" % (
                 len(report.agents), len(report.conversations), report.question_count, report.message_count), ""]
    for agent in report.agents:
        lines.extend([("## " if md else "") + agent, ""])
        for c in report.conversations:
            if c.agent != agent:
                continue
            lines.extend([("### " if md else "") + c.title, "Project: " + c.cwd,
                          "Source: " + c.source, "Session: " + c.session, ""])
            lines.extend(["This day's segment: " + " - ".join(c.time_range),
                          "Conversation dates: " + ", ".join(c.active_dates or (report.day,)), ""])
            if c.source_files:
                lines.extend(["Original files:", *c.source_files, ""])
            for ts, role, text, _thinking in c.messages:
                lines.extend([("#### " if md else "") + "[" + fmt(ts) + "] " + role, "",
                              _markdown_message(text) if md else text, ""])
    if report.warnings:
        lines.extend(["Read warnings:", *report.warnings, ""])
    return "\n".join(lines)


def export_day(report, path, output_format=None):
    path = Path(path)
    output_format = output_format or path.suffix.lower().lstrip(".")
    content = render_day(report, output_format)
    if same_text(path, content):
        return str(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Write atomically; a failed write leaves a previous export intact.
    import tempfile
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=str(path.parent),
                                         prefix=".agentlog-day-", delete=False) as fh:
            temporary = fh.name
            fh.write(content)
        os.replace(temporary, str(path))
    finally:
        if temporary and os.path.exists(temporary):
            os.remove(temporary)
    return str(path)
