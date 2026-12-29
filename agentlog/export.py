"""Rendering and writing of conversation exports."""
import json
import os

from . import config
from .timeutil import fmt, path_tail


def render(agent, cwd, sid, start, msgs, include_thinking=False, output_format="txt", client=None):
    """Render messages to the requested format ("txt", "md", or "json")."""
    if output_format == "md":
        return render_markdown(agent, cwd, sid, start, msgs, include_thinking, client)
    if output_format == "json":
        return render_json(agent, cwd, sid, start, msgs, include_thinking, client)
    return render_txt(agent, cwd, sid, start, msgs, include_thinking, client)


def render_txt(agent, cwd, sid, start, msgs, include_thinking=False, client=None):
    """Render messages in plain text format."""
    out = []
    out.append(f"# Agent: {agent}")
    if client:
        out.append(f"# Client: {client}")
    out.append(f"# Path: {cwd or '(unknown)'}")
    if sid:
        out.append(f"# Session: {sid}")
    out.append(f"# Start (Beijing): {fmt(start)}")
    out.append(f"# Messages: {len(msgs)}")
    out.append("")
    role_label = {"user": "User", "assistant": "Assistant",
                  "system": "System", "tool": "Tool"}
    for dt, role, text, thinking in msgs:
        label = role_label.get(role, role.capitalize() if role else "?")
        out.append(f"[{fmt(dt)}] {label}:")
        if include_thinking and thinking:
            out.append(f"  [Thinking]:")
            for line in thinking.split("\n"):
                out.append(f"    {line}")
        if text:
            out.append(text)
        out.append("")
    return "\n".join(out) + "\n"


def render_markdown(agent, cwd, sid, start, msgs, include_thinking=False, client=None):
    """Render messages in Markdown format."""
    out = []
    out.append(f"# Agent Conversation Log")
    out.append("")
    out.append(f"- **Agent:** {agent}")
    if client:
        out.append(f"- **Client:** {client}")
    out.append(f"- **Path:** `{cwd or '(unknown)'}`")
    if sid:
        out.append(f"- **Session:** `{sid}`")
    out.append(f"- **Start (Beijing):** {fmt(start)}")
    out.append(f"- **Messages:** {len(msgs)}")
    out.append("")
    out.append("---")
    out.append("")

    role_label = {"user": "User", "assistant": "Assistant",
                  "system": "System", "tool": "Tool"}

    for dt, role, text, thinking in msgs:
        label = role_label.get(role, role.capitalize() if role else "?")
        out.append(f"## [{fmt(dt)}] {label}")
        out.append("")

        # Include thinking content if enabled
        if include_thinking and thinking:
            out.append("### Thinking")
            out.append("")
            out.append("```")
            out.append(thinking)
            out.append("```")
            out.append("")

        # Include main text
        if text:
            out.append("### Response")
            out.append("")
            out.append(text)
            out.append("")

        out.append("---")
        out.append("")

    return "\n".join(out) + "\n"


def render_json(agent, cwd, sid, start, msgs, include_thinking=False, client=None):
    """Render messages in JSON format."""
    data = {
        "agent": agent,
        "path": cwd or "(unknown)",
        "session": sid,
        "start_beijing": fmt(start),
        "messages": []
    }
    if client:
        data["client"] = client
    for dt, role, text, thinking in msgs:
        msg = {
            "time": fmt(dt),
            "role": role,
            "text": text
        }
        if include_thinking and thinking:
            msg["thinking"] = thinking
        data["messages"].append(msg)
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def exports_fallback(agent):
    d = os.path.join(config.HERE, "exports", agent)
    os.makedirs(d, exist_ok=True)
    return d


def same_text(path, text):
    """Compare the exact bytes produced by a native UTF-8 text write."""
    try:
        size = os.path.getsize(path)
        if size < len(text):
            return False
        data = text.replace("\n", os.linesep).encode("utf-8")
        if size != len(data):
            return False
        with open(path, "rb") as fh:
            return fh.read() == data
    except OSError:
        return False


def _write_changed(path, text):
    if same_text(path, text):
        return False
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return True


def write_export(agent, cwd, sid, start, msgs, key, mtime, size, state,
                 include_thinking=False, output_formats=None, title=None, client=None,
                 stem=None):
    """Dedupe + render + write one conversation export. Shared by the file
    parser and the opencode SQLite ingestion. `title` (already cleaned) is
    appended to the filename so each conversation group of one project gets
    its own file. An explicit stem lets a caller name the file separately
    from the session ID recorded in its contents."""
    if output_formats is None:
        output_formats = config.OUTPUT_FORMATS

    output_formats = list(output_formats)
    prev = state.get(key)
    if (prev and prev.get("mtime") == mtime and prev.get("size") == size
            and (prev.get("pruned") or (prev.get("client") == client
                 and prev.get("formats", ["md"]) == output_formats
                 and prev.get("thinking", False) == include_thinking
                 and (stem is None or prev.get("stem") == stem)))):
        return False  # unchanged

    if not msgs:
        state[key] = {"mtime": mtime, "size": size, "out": None}
        return False

    # Determine output directory: thinking files go in subfolder
    if include_thinking:
        out_dir = os.path.join(config.OUTPUT_ROOT, agent, config.THINKING_DIR)
    else:
        out_dir = os.path.join(config.OUTPUT_ROOT, agent)
    try:
        os.makedirs(out_dir, exist_ok=True)
    except OSError:
        out_dir = exports_fallback(agent)

    # Generate files for each format
    ext_map = {"txt": ".txt", "md": ".md", "json": ".json"}
    base_name = path_tail(cwd)
    # Conversation-group title names the file (one file per conversation of
    # one project); the short session id keeps legacy per-session exports
    # unique (remove ses_ prefix).
    if title:
        base_name = f"{base_name}-{title}"
    if sid:
        # Remove ses_ prefix if present
        sid_clean = sid[4:] if sid.startswith("ses_") else sid
        sid_short = sid_clean[:8] if len(sid_clean) > 8 else sid_clean
        base_name = f"{base_name}-{sid_short}"
    if stem is not None:
        base_name = stem
    paths = []
    written_paths = []

    for fmt_key in output_formats:
        ext = ext_map.get(fmt_key, ".txt")
        fname = base_name + ext
        out_path = os.path.join(out_dir, fname)
        text = render(agent, cwd, sid, start, msgs, include_thinking, fmt_key, client)
        try:
            changed = _write_changed(out_path, text)
        except OSError:
            # Fallback directory
            fallback_dir = exports_fallback(agent)
            if include_thinking:
                fallback_dir = os.path.join(fallback_dir, config.THINKING_DIR)
                os.makedirs(fallback_dir, exist_ok=True)
            out_path = os.path.join(fallback_dir, fname)
            try:
                changed = _write_changed(out_path, text)
            except OSError as e3:
                from .daemon import log
                log(f"[write-error] {out_path}: {e3}")
                continue
        paths.append(out_path)
        if changed:
            written_paths.append(out_path)

    if paths and len(paths) == len(output_formats):
        state[key] = {"mtime": mtime, "size": size, "out": paths[0], "client": client}
        if output_formats != ["md"]:
            state[key]["formats"] = output_formats
        if include_thinking:
            state[key]["thinking"] = True
        if stem is not None:
            state[key]["stem"] = stem
    if written_paths:
        tag = "(thinking)" if include_thinking else ""
        from .daemon import log
        log(f"[write] {agent} {tag} -> {', '.join(os.path.basename(p) for p in written_paths)} ({len(msgs)} msgs)")
        return True
    return False


_EXPORT_EXTS = ("txt", "md", "json")


_SID_TAIL_RE = None  # compiled lazily


def cleanup_exports(agent, cwd, keep_stems, log=None):
    """Remove this project's superseded export files.

    Ownership is decided by EXACT formats only - a bare path_tail (old
    untitled merge) or path_tail + '-' + 8-hex session id (old per-session
    exports). A plain prefix match would be ambiguous: a conversation run in
    a PARENT directory (e.g. E:\\other\\project) shares its path_tail prefix
    ("other-project") with every child project ("other-project-agentlog-...")
    and would delete all of their exports in a write/delete loop."""
    adir = os.path.join(config.OUTPUT_ROOT, agent)
    prefix = path_tail(cwd)
    for sub in ("", config.THINKING_DIR):
        d = os.path.join(adir, sub) if sub else adir
        if not os.path.isdir(d):
            continue
        for fn in os.listdir(d):
            stem, dot, ext = fn.rpartition(".")
            if not dot or ext not in _EXPORT_EXTS:
                continue
            if stem in keep_stems:
                continue
            if stem == prefix:
                pass  # old untitled merge of exactly this project
            elif stem.startswith(prefix + "-"):
                tail = stem[len(prefix) + 1:]
                if not (len(tail) == 8 and all(c in "0123456789abcdef"
                                                for c in tail)):
                    continue  # titled export of another/sub project - keep
            else:
                continue  # different project
            try:
                os.remove(os.path.join(d, fn))
                if log:
                    log("[cleanup] removed old export " + agent + "/" + fn)
            except OSError:
                pass
