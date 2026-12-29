"""Agent registry: parser mapping and agent discovery globs.

Adjust via agents.json (overrides/additions) without touching code.
"""
import json
import os
import glob

from ..config import HERE, IGNORE_DIR_PARTS
from .codebuddy import parse_codebuddy
from .pi import parse_pi
from .claude import parse_claude
from .opencode import parse_opencode
from .generic import parse_generic
from .codex import parse_codex, codex_identity, merge_codex_copies

PARSERS = {
    "codebuddy": parse_codebuddy,
    "pi": parse_pi,
    "claude": parse_claude,
    "opencode": parse_opencode,
    "generic": parse_generic,
    "codex": parse_codex,
}

DEFAULT_AGENTS = [
    {"name": "codebuddy", "parser": "codebuddy",
     "globs": [r"~/.codebuddy/projects/**/*.jsonl"]},
    {"name": "workbuddy", "parser": "codebuddy",
     "globs": [os.path.join(os.environ.get("WORKBUDDY_HOME") or "~/.workbuddy",
                            "projects/**/*.jsonl")]},
    {"name": "pi", "parser": "pi",
     "globs": [r"~/.pi/agent/sessions/**/*.jsonl"]},
    {"name": "claude", "parser": "claude",
     "globs": [r"~/.claude/projects/**/*.jsonl"]},
    {"name": "opencode", "parser": "opencode",
     "source": "opencode_db",
     "globs": [r"~/.config/opencode/**/session/*.jsonl",
               r"~/.local/share/opencode/**/*.jsonl"]},
    {"name": "codex", "parser": "codex",
     "globs": [os.path.join(os.environ.get("CODEX_HOME") or "~/.codex",
                            "sessions/**/*.jsonl"),
               os.path.join(os.environ.get("CODEX_HOME") or "~/.codex",
                            "archived_sessions/**/*.jsonl"),
               r"~/.config/codex/sessions/**/*.jsonl"]},
    # Best-effort stubs for future agents (adjust globs/parser as needed):
    {"name": "mimo", "parser": "generic",
     "globs": [r"~/.mimo/**/*.jsonl", r"~/.config/mimo/**/*.jsonl"]},
]


def load_agents():
    """Load agent specs, allowing overrides/additions from agents.json."""
    agents = {a["name"]: dict(a) for a in DEFAULT_AGENTS}
    cfg = os.path.join(HERE, "agents.json")
    if os.path.exists(cfg):
        try:
            with open(cfg, encoding="utf-8") as fh:
                extra = json.load(fh)
            for a in extra.get("agents", []):
                agents[a["name"]] = a
        except Exception as e:
            import sys
            print(f"[config-error] agents.json: {e}", file=sys.stderr)
    result = []
    for a in agents.values():
        parser = PARSERS.get(a.get("parser"), parse_generic)
        globs = [os.path.expanduser(g) for g in a.get("globs", [])]
        entry = {"agent": a["name"], "parser": parser, "globs": globs}
        if a.get("source"):
            entry["source"] = a["source"]
        if isinstance(a.get("client_overrides"), dict):
            entry["client_overrides"] = a["client_overrides"]
        result.append(entry)
    return result


def iter_transcript_paths(watch):
    """Discover files without reading session metadata."""
    seen = set()
    for pattern in watch["globs"]:
        for path in glob.iglob(pattern, recursive=True):
            key = os.path.normcase(os.path.abspath(path))
            if key in seen or any(p in IGNORE_DIR_PARTS
                                  for p in path.replace("\\", "/").split("/")):
                continue
            seen.add(key)
            yield path


def iter_transcript_sources(watch):
    """Use the same discovery and exclusion rules for exports and the GUI."""
    codex_copies = {}
    for path in iter_transcript_paths(watch):
        if watch["parser"] is parse_codex:
            sid, priority, source = codex_identity(path, watch.get("client_overrides"))
            if sid:
                try:
                    stat = os.stat(path)
                except OSError:
                    continue
                rank = priority, stat.st_mtime_ns, stat.st_size
                codex_copies.setdefault(sid, []).append((rank, path))
                continue
        yield (path,)
    for copies in codex_copies.values():
        yield tuple(path for rank, path in sorted(copies, reverse=True))


def iter_transcripts(watch):
    """Compatibility iterator yielding the preferred source of each session."""
    for paths in iter_transcript_sources(watch):
        yield paths[0]


def parse_transcript(watch, paths):
    if watch["parser"] is parse_codex:
        return merge_codex_copies(paths, watch.get("client_overrides"))
    return watch["parser"](paths[0]), ""


def transcript_mtime(paths):
    times = []
    for path in paths:
        try:
            times.append(os.stat(path).st_mtime)
        except OSError:
            pass
    if not times:
        raise FileNotFoundError(paths[0])
    return max(times)


AGENTS = load_agents()
