"""Read original messages for a Beijing calendar day, independently of exports.

Files' modification times and conversation start dates are never used to decide
which day a message belongs to. Small old sessions remain available here too.
"""
import json
import os
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from pathlib import Path

from . import config
from .capture import collect_capture_groups, covered_key, norm_cwd
from .extract import clean_title, first_user_title
from .opencode_db import collect_opencode_groups
from .parsers import iter_transcripts, load_agents
from .parsers.codex import codex_identity
from .timeutil import fmt


@dataclass(frozen=True)
class DayConversation:
    agent: str
    cwd: str
    title: str
    session: str
    source: str
    messages: tuple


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
    day = selected_day.isoformat()
    conversations, warnings = [], []
    merged = {}
    native_projects = set()

    def add(name, cwd, title, sid, source, messages):
        if agent and name != agent:
            return
        cwd = norm_cwd(cwd) or "(unknown)"
        # Keep a stable original title when available, even for cross-day chats.
        title = clean_title(title) or first_user_title(messages) or sid or "Conversation"
        undated = sum(m[0] is None and m[1] in ("user", "assistant") and bool(m[2]) for m in messages)
        if undated:
            warnings.append("%s: %d messages without timestamps omitted" % (name, undated))
        items = [m for m in messages if m[0] is not None
                 and m[0].date() == selected_day and m[1] in ("user", "assistant") and m[2]]
        if not items:
            return False
        # Distinct sessions can have the same first question (e.g. "continue").
        # A real session ID takes precedence over the display title.
        key = name, cwd, sid or title
        if key not in merged:
            merged[key] = [title, sid or "", source, []]
        merged[key][3].extend(items)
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
                for (cwd, title), group in collect_opencode_groups().items():
                    if add(name, cwd, title, "", "OpenCode SQLite", group["msgs"]):
                        native_projects.add(covered_key(name, cwd))
            except Exception as exc:
                warnings.append(name + ": " + str(exc))
            continue
        for path in iter_transcripts(watch):
            try:
                cwd, sid, title, start, messages = watch["parser"](path)
                if add(name, cwd, title, sid, _origin(name, path), messages):
                    native_projects.add(covered_key(name, cwd))
            except Exception as exc:
                warnings.append(name + ": " + str(exc))

    # Native messages retain conversation boundaries and avoid repeated prompts
    # from tool-loop API calls. Proxy data fills projects without native messages
    # on THIS day; routing must not hide native history from earlier days.
    for key, group in captured.items():
        if key not in native_projects:
            add(group["agent"], group["cwd"], "Captured conversation", "", "API proxy", group["msgs"])

    for (name, cwd, identity), (title, sid, source, messages) in merged.items():
        unique = {(m[0], m[1], m[2]): m for m in messages}
        ordered = tuple(sorted(unique.values(), key=lambda m: m[0]))
        conversations.append(DayConversation(name, cwd, title, sid, source, ordered))
    conversations.sort(key=lambda c: (c.agent, c.messages[0][0], c.title))
    return DayReport(day, tuple(conversations), tuple(warnings))


def render_day(report, output_format="md"):
    if output_format not in ("md", "txt", "json"):
        raise ValueError("unsupported daily export format")
    if output_format == "json":
        return json.dumps({"date": report.day, "timezone": "Asia/Shanghai",
                           "agents": list(report.agents), "warnings": list(report.warnings),
                           "conversations": [
                               {"agent": c.agent, "project": c.cwd, "title": c.title,
                                "session": c.session, "source": c.source,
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
            for ts, role, text, _thinking in c.messages:
                lines.extend([("#### " if md else "") + "[" + fmt(ts) + "] " + role, "", text, ""])
    if report.warnings:
        lines.extend(["Read warnings:", *report.warnings, ""])
    return "\n".join(lines)


def export_day(report, path, output_format=None):
    path = Path(path)
    output_format = output_format or path.suffix.lower().lstrip(".")
    content = render_day(report, output_format)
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
