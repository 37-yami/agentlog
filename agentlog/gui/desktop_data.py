"""Display data for the desktop UI, independent of the widget toolkit."""
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .i18n import tr
from ..clients import export_client


@dataclass(frozen=True)
class ExportFile:
    path: str
    agent: str
    name: str
    extension: str
    thinking: bool
    modified: float
    messages: int
    size: int
    client: str = ""

    @property
    def agent_label(self):
        return self.client or self.agent

    @property
    def title(self):
        return Path(self.name).stem

    @property
    def modified_text(self):
        return datetime.fromtimestamp(self.modified).strftime("%Y-%m-%d %H:%M")


def message_count(path, extension):
    try:
        with open(path, encoding="utf-8") as handle:
            if extension == "json":
                data = json.load(handle)
                messages = data.get("messages") if isinstance(data, dict) else None
                return len(messages) if isinstance(messages, list) else -1
            for _ in range(14):
                line = handle.readline()
                match = re.search(r"Messages:\**\s*(\d+)", line)
                if match:
                    return int(match[1])
    except (OSError, UnicodeError, ValueError):
        pass
    return -1


def list_exports(root, cache=None):
    """Read metadata once per file revision; tolerate concurrent daemon writes."""
    cache = cache if cache is not None else {}
    result, live = [], set()
    base = Path(root)
    if not base.is_dir():
        cache.clear()
        return []
    for agent in base.iterdir():
        if not agent.is_dir():
            continue
        for directory in (agent, agent / "_thinking"):
            try:
                paths = list(directory.iterdir())
            except OSError:
                continue
            for path in paths:
                extension = path.suffix.lower().lstrip(".")
                if extension not in ("md", "txt", "json") or not path.is_file():
                    continue
                try:
                    stat = path.stat()
                except OSError:
                    continue
                key = (str(path), stat.st_mtime_ns, stat.st_size)
                live.add(key)
                if key not in cache:
                    cache[key] = (message_count(path, extension), export_client(path) if agent.name == "codex" else "")
                count, client = cache[key]
                result.append(ExportFile(str(path), agent.name, path.name, extension,
                                         directory.name == "_thinking", stat.st_mtime,
                                         count, stat.st_size, client))
    for key in list(cache):
        if key not in live:
            del cache[key]
    return sorted(result, key=lambda item: item.modified, reverse=True)


def filter_exports(items, query="", agent=None, extension=None, thinking=None):
    """Filter with language-aware 'all' sentinels: the combobox values are
    translated, so the comparisons run through tr() as well."""
    agent = agent if agent is not None else tr("全部 Agent")
    extension = extension if extension is not None else tr("全部格式")
    thinking = thinking if thinking is not None else tr("全部内容")
    query = query.strip().casefold()
    return [item for item in items
            if (agent == tr("全部 Agent") or item.agent == agent)
            and (extension == tr("全部格式") or item.extension == extension.lower())
            and (thinking == tr("全部内容") or item.thinking == (thinking == tr("含思考内容")))
            and (not query or query in (item.name + " " + item.agent_label).casefold())]


def read_preview(path, limit=12000):
    """A bounded plain-text preview, never an executable HTML document."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            text = handle.read(limit + 1)
        return text[:limit] + (tr("\n\n… 其余内容请打开文件查看")
                               if len(text) > limit else "")
    except OSError as exc:
        return f"{tr('暂时无法读取文件：')}{exc}"


def load_settings(path):
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(path, changes):
    data = load_settings(path)
    if data == {**data, **changes}:
        return
    data.update(changes)
    temporary = str(path) + ".tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
    os.replace(temporary, path)
