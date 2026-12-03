"""Rotating operational logs, separate from the conversation archive."""
import logging
import os
import sys
import time
from logging.handlers import RotatingFileHandler

from . import config
from .runtime_lock import file_lock


class _BeijingFormatter(logging.Formatter):
    def converter(self, seconds):
        return time.gmtime(seconds + 8 * 3600)


class _RotatingHandler(RotatingFileHandler):
    def doRollover(self):
        try:
            super().doRollover()
        except PermissionError:
            # Older pythonw GUIs may keep their redirected stderr handle open.
            # Keep writing and retry rotation later instead of losing entries.
            pass


def write_log(message, level="INFO", exc_info=False):
    """Close handles after every write so another process can rotate on Windows.

    Only operational metadata belongs here: no prompts, answers, API bodies,
    authorization headers or provider configuration dumps.
    """
    handler = None
    try:
        with file_lock(config.LOG_FILE + ".lock", timeout=2):
            handler = _RotatingHandler(config.LOG_FILE, maxBytes=config.LOG_MAX_BYTES,
                                          backupCount=config.LOG_BACKUP_COUNT, encoding="utf-8", delay=True)
            handler.setFormatter(_BeijingFormatter("%(asctime)s [%(levelname)s] pid=%(process)d %(message)s",
                                                   datefmt="%Y-%m-%d %H:%M:%S"))
            logger = logging.Logger("agentlog", level=logging.DEBUG)
            logger.addHandler(handler)
            logger.log(getattr(logging, level.upper(), logging.INFO), message, exc_info=exc_info)
    except OSError as exc:
        # Do not silently hide the failure of the diagnostics channel itself.
        if sys.stderr is not None:
            print("agentlog: unable to write runtime log: " + str(exc), file=sys.stderr)
    finally:
        if handler is not None:
            handler.close()


def read_log_tail(lines=200):
    lines = max(1, min(int(lines), 5000))
    try:
        with open(config.LOG_FILE, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - 512 * 1024))
            data = handle.read().decode("utf-8", errors="replace")
        return "\n".join(data.splitlines()[-lines:])
    except FileNotFoundError:
        return ""
