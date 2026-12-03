"""Agent family stays stable; client labels describe where a session started."""
import json
import re


CODEX_CLI = "Codex CLI"
CODEX_IDE = "Codex IDE"
CODEX_MIXED = "Codex CLI + IDE"


def codex_client_label(labels):
    labels = set(labels)
    cli = CODEX_CLI in labels or CODEX_MIXED in labels
    ide = CODEX_IDE in labels or CODEX_MIXED in labels
    return CODEX_MIXED if cli and ide else CODEX_CLI if cli else CODEX_IDE if ide else "codex"


def export_client(path):
    """Read a stored client label, without guessing from the model or title."""
    try:
        with open(path, encoding="utf-8") as fh:
            if str(path).lower().endswith(".json"):
                data = json.load(fh)
                label = data.get("client", "") if isinstance(data, dict) else ""
                return label if isinstance(label, str) else ""
            for _ in range(14):
                line = fh.readline()
                match = re.match(r"^(?:# |\- \*\*)Client:(?:\*\*)?\s*(.*?)\s*$", line)
                if match:
                    return match.group(1)
    except (OSError, ValueError, UnicodeError):
        pass
    return ""
