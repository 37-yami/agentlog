"""Command line interface: argparse plus all cmd_* actions."""
import argparse
import shlex
import tempfile
from pathlib import Path
import os
import sys
import time

from . import config
from .capture import PROXY_PORT, proxy_alive
from .config import HERE, ICON_PATH, LOG_FILE, OUTPUT_FORMATS, STATE_FILE
from .daemon import load_state, log, run_loop, save_state, scan_once, scan_and_save
from .prune import prune_exports, prune_and_save, format_prune_feedback
from .winapi import (CREATE_NO_WINDOW, SYSTEMD_UNIT_DIR, SYSTEMD_UNIT_PATH,
                     autostart_blocked, create_shortcut, detach_streams,
                     find_agentlog_pids, kill_all_agentlog, pythonw_exe,
                     read_pid, is_running, run_cmd, set_startup_approved,
                     startup_lnk_path, systemctl_user, write_pid,
                     acquire_run_lock)

import subprocess


def cmd_start():
    pid = read_pid()
    if is_running(pid):
        print(f"agentlog is already running (pid {pid}).")
        if sys.stdin.isatty():
            try:
                while True:
                    r = input(
                        "A daemon is already running. "
                        "Restart it (kill the old process and start a fresh one) "
                        "[r], or cancel this run [c]? "
                    ).strip().lower()
                    if r in ("r", "restart"):
                        kill_all_agentlog()
                        time.sleep(1)
                        break
                    if r in ("c", "cancel"):
                        print("cancelled; the existing daemon keeps running.")
                        return
                    print("Please enter 'r' to restart or 'c' to cancel.")
            except (EOFError, KeyboardInterrupt):
                print("\ncancelled; the existing daemon keeps running.")
                return
        else:
            print("Non-interactive shell: leaving the existing daemon running. "
                  "Re-run in a terminal to restart, or use `stop` then `start`.")
            return
    exe = pythonw_exe()
    script = os.path.join(HERE, "agentlog.py")
    log("launching background daemon")
    if os.name != "nt":
        # POSIX: detach via a new session; keep output in the log file so a
        # terminal-bound launch does not lose daemon messages.
        logfh = open(LOG_FILE, "a", encoding="utf-8")
        subprocess.Popen([exe, script, "run"],
                         stdin=subprocess.DEVNULL, stdout=logfh,
                         stderr=subprocess.STDOUT,
                         start_new_session=True, close_fds=True)
    else:
        subprocess.Popen([exe, script, "run"],
                         creationflags=0x00000008)  # DETACHED_PROCESS
    # give it a moment, then record pid via tasklist? We can't easily get pid,
    # so we rely on the run loop writing the pidfile itself.
    time.sleep(1)
    print("agentlog started in background.")


def cmd_stop():
    pids = kill_all_agentlog()
    if pids:
        print(f"stopped pid(s): {', '.join(pids)}.")
    else:
        print("no agentlog daemon process found.")
    try:
        os.remove(os.path.join(HERE, "agentlog.pid"))
    except OSError:
        pass


def cmd_status():
    pid = read_pid()
    running = is_running(pid)
    print(f"running: {running}" + (f" (pid {pid})" if pid else ""))
    if os.name != "nt":
        print("autostart:", linux_autostart() or "disabled")
    elif os.path.exists(startup_lnk_path()):
        state = ("BLOCKED (disabled via StartupApproved; re-run install "
                 "or re-tick the GUI checkbox to fix)" if autostart_blocked()
                 else "enabled")
        print(f"autostart: {state}")
    # A routed agent cannot reach its API when the proxy is down, so surface
    # proxy health right next to the daemon status.
    if running:
        if proxy_alive():
            print(f"proxy: listening on http://127.0.0.1:{PROXY_PORT}")
        else:
            print("proxy: NOT responding (routed agents will fail!)")
    print(f"log: {LOG_FILE}")
    print(f"state: {STATE_FILE}")


def _set_autostart(value):
    """Write the Run-key value via winreg (avoids reg.exe quote quirks)."""
    import winreg
    from .winapi import run_key
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_key(),
                        0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, "agentlog", 0, winreg.REG_SZ, value)


def _del_autostart():
    import winreg
    from .winapi import run_key
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_key(),
                        0, winreg.KEY_SET_VALUE) as k:
        winreg.DeleteValue(k, "agentlog")


def _systemd_unit(script, exe):
    def quote(path):
        return '"' + path.replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%') + '"'

    return (
        "[Unit]\n"
        "Description=agentlog - capture CLI agent conversations\n"
        "After=network.target\n"
        "\n"
        "[Service]\n"
        f"ExecStart=:{quote(exe)} {quote(script)} run\n"
        "Restart=on-failure\n"
        "RestartSec=5\n"
        "\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


_HOOK_MARK = " # agentlog managed startup"


def _shell_profiles():
    home = Path.home()
    return [home / name for name in (".bashrc", ".bash_profile", ".bash_login", ".profile", ".zshrc")]


def _update_profile(profile, command=None):
    """Replace only our marked line, preserving unrelated bytes and symlinks."""
    path = profile.resolve()
    original = path.read_bytes() if path.exists() else b""
    lines = [line for line in original.splitlines(keepends=True)
             if not line.rstrip(b"\r\n").endswith(_HOOK_MARK.encode())]
    content = b"".join(lines)
    if command:
        if content and not content.endswith(b"\n"):
            content += b"\n"
        content += (command + _HOOK_MARK + "\n").encode()
    if content == original:
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temporary = Path(tmp.name)
        tmp.write(content)
    try:
        if path.exists():
            temporary.chmod(path.stat().st_mode & 0o777)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def linux_autostart():
    for profile in _shell_profiles():
        if profile.is_file() and _HOOK_MARK.encode() in profile.read_bytes():
            return "enabled (interactive shell, not boot)"
    if systemctl_user("show-environment") == 0 and systemctl_user("is-enabled", "agentlog.service") == 0:
        return "enabled (systemd user service)"
    return None


def _install_systemd(script):
    if not os.path.isdir("/run/systemd/system"):
        return False
    linger, _, _ = run_cmd(["loginctl", "enable-linger", str(os.getuid())])
    for _ in range(20 if linger == 0 else 1):
        if systemctl_user("show-environment") == 0:
            break
        time.sleep(0.5)
    else:
        return False
    os.makedirs(SYSTEMD_UNIT_DIR, exist_ok=True)
    with open(SYSTEMD_UNIT_PATH, "w", encoding="utf-8") as fh:
        fh.write(_systemd_unit(script, sys.executable))
    if (systemctl_user("daemon-reload") != 0
            or systemctl_user("enable", "--now", "agentlog.service") != 0):
        return False
    print(f"systemd user service enabled: {SYSTEMD_UNIT_PATH}")
    if linger != 0:
        print("Could not enable lingering. Startup may require login.")
    return True


def _install_shell(script):
    command = shlex.join([sys.executable, script, "start"])
    # Noninteractive SSH commands must stay silent. Redirect stdin so start
    # never prompts to restart an already running daemon.
    hook = f'case $- in *i*) {command} </dev/null >/dev/null 2>&1 || : ;; esac'
    bashrc, bash_profile, bash_login, profile, zshrc = _shell_profiles()
    login = next((p for p in (bash_profile, bash_login, profile) if p.exists()), profile)
    targets = [bashrc, login]
    if zshrc.exists() or os.environ.get("SHELL", "").endswith("/zsh"):
        targets.append(zshrc)
    for path in targets:
        _update_profile(path, hook)
    print("systemd unavailable. Auto-start on interactive shell, not at boot:")
    print(", ".join(map(str, targets)))
    print("For unattended startup, use this command in a platform boot hook:")
    print(command + " </dev/null")
    if not is_running(read_pid()):
        cmd_start()


def cmd_install():
    exe = pythonw_exe()
    script = os.path.join(HERE, "agentlog.py")
    if os.name != "nt":
        try:
            installed = _install_systemd(script)
        except OSError as exc:
            print("Could not install systemd service:", exc)
            installed = False
        if installed:
            for profile in _shell_profiles():
                _update_profile(profile)
        else:
            _install_shell(script)
        return
    # A .lnk in the per-user Startup folder is the primary autostart channel:
    # it needs no admin and survives most Run-key sweeps by OEM startup
    # managers. The shortcut launches `start` (idempotent).
    lnk = startup_lnk_path()
    try:
        create_shortcut(lnk, exe, f'"{script}" start', os.path.dirname(script))
        print(f"autostart enabled via Startup shortcut: {lnk}")
        # Windows skips the lnk at logon when StartupApproved marks it
        # disabled (Task Manager / OEM tools can set this behind our back).
        # Re-assert the enabled flag so the checkbox actually works.
        try:
            set_startup_approved(True)
        except Exception as e:
            print("could not update StartupApproved flag:", e)
    except Exception as e:
        print("could not create Startup shortcut:", e)
        # Fall back to the registry Run key for machines where the Startup
        # folder is read-only.
        try:
            _set_autostart(f'"{exe}" "{script}" start')
            print("autostart enabled via registry Run key (no admin needed).")
        except Exception as e2:
            print("could not set autostart:", e2)
    cmd_start()


def cmd_uninstall():
    if os.name != "nt":
        for profile in _shell_profiles():
            _update_profile(profile)
        # Stop/disable the service FIRST: its Restart=on-failure would
        # resurrect a daemon killed by cmd_stop().
        systemctl_user("disable", "--now", "agentlog.service")
        try:
            os.remove(SYSTEMD_UNIT_PATH)
            systemctl_user("daemon-reload")
            print("systemd user service removed.")
        except OSError:
            pass
        cmd_stop()
        return
    cmd_stop()
    try:
        os.remove(startup_lnk_path())
        print("Startup shortcut removed.")
    except OSError:
        pass
    # Remove the StartupApproved flag too so no stale disabled marker is
    # left behind for a future reinstall.
    try:
        import winreg
        from .winapi import startup_approved_key
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, startup_approved_key(),
                            0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, "agentlog.lnk")
    except OSError:
        pass
    try:
        _del_autostart()
        print("registry autostart removed.")
    except FileNotFoundError:
        pass


def cmd_gui_shortcut():
    """Create a double-click launcher for the GUI: a .lnk that runs
    `pythonw agentlog_gui.py` (no console window) with the agentlog icon.
    Places one next to this repo and one on the Desktop."""
    if os.name != "nt":
        print("GUI launcher shortcuts are Windows-only; on Linux run: "
              "python3 agentlog_gui.py")
        return
    exe = pythonw_exe()
    script = os.path.join(HERE, "agentlog_gui.py")
    icon = ICON_PATH if os.path.exists(ICON_PATH) else ""
    targets = [os.path.join(HERE, "agentlog-gui.lnk")]
    desktop = os.path.join(os.path.expanduser("~"), "Desktop")
    if os.path.isdir(desktop):
        targets.append(os.path.join(desktop, "agentlog 界面.lnk"))
    created = []
    for lnk in targets:
        try:
            create_shortcut(lnk, exe, f'"{script}"', HERE, icon)
            created.append(lnk)
        except Exception as e:
            print(f"could not create shortcut {lnk}: {e}")
    if created:
        print("GUI launcher created (double-click to run, no console):")
        for p in created:
            print("  ", p)
    else:
        print("no GUI launcher created.")


def build_icon(src, dest=ICON_PATH, sizes=(16, 32, 48, 64, 128, 256)):
    """Render a source image (any format Pillow reads) into a multi-size
    .ico for the tray / window / shortcut. Needs Pillow; this is a build-time
    helper, not required at runtime (the .ico is shipped)."""
    try:
        from PIL import Image
    except ImportError:
        print("Pillow is required to build the icon: pip install Pillow")
        return False
    im = Image.open(src).convert("RGBA")
    # center-crop to a square, then fit the largest size
    w, h = im.size
    s = min(w, h)
    left = (w - s) // 2
    top = (h - s) // 2
    im = im.crop((left, top, left + s, top + s)).resize((max(sizes),) * 2,
                                                        Image.LANCZOS)
    im.save(dest, format="ICO", sizes=[(sz, sz) for sz in sizes])
    print("icon written:", dest)
    return True


def cmd_build_icon(src):
    if not src:
        print("usage: python agentlog.py build-icon <path-to-image>")
        return
    if not os.path.exists(src):
        print("image not found:", src)
        return
    build_icon(src)


def cmd_prune(min_messages=None, hours=None, dry_run=False):
    """Manually remove exports of tiny stale conversations (<= n messages,
    newest older than the given hours; defaults from config) plus orphaned
    exports whose source transcripts are already gone."""
    state = load_state()
    kw = {}
    if min_messages is not None:
        kw["min_messages"] = min_messages
    if hours is not None:
        kw["hours"] = hours
    details = {}
    targets = prune_exports(state, dry_run=True, details=details, **kw)
    if not targets:
        print(format_prune_feedback(details, language="en", preview=True))
        return
    for f in targets:
        print("  would remove:", os.path.relpath(f, config.HERE))
    if dry_run:
        print(format_prune_feedback(details, language="en", preview=True))
        return
    prune_and_save(approved_files=targets, details=details, **kw)
    print(format_prune_feedback(details, language="en"))


def cmd_route():
    """Show protocol-based routing for any CLI, with optional gateway chaining."""
    base = "http://127.0.0.1:%d" % PROXY_PORT
    print("agentlog records local transcripts automatically for configured agents.")
    print("Codex rollouts are supported natively; no API routing is needed.")
    print("For other CLIs, point their API base URL at this local proxy:")
    print()
    print("  Claude:     ANTHROPIC_BASE_URL=" + base + "/claude")
    print("  Codex:      provider base_url=" + base + "/codex/v1")
    print("              wire_api=responses, supports_websockets=false (HTTP/SSE)")
    print("  Chat API:   " + base + "/<any-agent>/<provider-host>/v1")
    print("  Gemini API: " + base + "/gemini (preserve the client's API version path)")
    print()
    print("Names are unrestricted: letters, digits, _ and -. No parser registration")
    print("is needed for routed agents. Protocols are detected from the API path:")
    print("  Anthropic messages, OpenAI chat/completions, OpenAI responses,")
    print("  Gemini generateContent / streamGenerateContent (JSON or SSE).")
    print("Other HTTP paths pass through without conversation capture.")
    print()
    print("For an existing gateway (including Magpie), copy routes.example.json to")
    print("routes.json, set routes.<agent>.upstream to its http(s) origin/prefix,")
    print("then use " + base + "/<agent>/<API path> in the CLI.")
    print("The request path is appended to the upstream prefix; include /v1 once.")
    print("Changes to routes.json apply on the next request. Auth stays in the CLI.")
    print()
    print("Project path: X-Agentlog-Cwd header (URL-encode non-ASCII), request cwd /")
    print("metadata.cwd / prompt <cwd>, or routes.<agent>.cwd as a fallback.")
    print("Without a path, exports use unknown. Do not hardcode cwd for a CLI used")
    print("across multiple projects; native transcript capture is more reliable.")
    print()
    print("The daemon must be running: python agentlog.py status")
    print("Installation alone does not intercept unrelated CLI network traffic.")
    print("WebSocket and proprietary/encrypted protocols are not supported.")
    print("Set AGENTLOG_PROXY=0 to disable the proxy thread.")


def main():
    detach_streams()
    ap = argparse.ArgumentParser(description="Capture CLI agent conversations.")
    ap.add_argument("action", nargs="?", default="once",
                    choices=["run", "once", "start", "stop",
                             "status", "install", "uninstall",
                             "gui-shortcut", "build-icon", "route",
                             "prune", "daily", "logs"])
    ap.add_argument("path", nargs="?", default="")
    ap.add_argument("--date", help="daily: Beijing calendar date (YYYY-MM-DD; default: today)")
    ap.add_argument("--agent", help="daily: show only this agent")
    ap.add_argument("--output", help="daily: export to a file instead of printing")
    ap.add_argument("--dry-run", action="store_true", help="prune: report without deleting files")
    ap.add_argument("--lines", type=int, default=200, help="logs: number of recent lines (default: 200)")
    ap.add_argument("-t", "--include-thinking", action="store_true",
                    help="Include thinking/reasoning content in output")
    ap.add_argument("-f", "--format", nargs="+", choices=["txt", "md", "json"],
                    default=["md"],
                    help="Output format(s): md (default), txt, json. "
                         "Multiple formats can be specified.")
    ap.add_argument("-n", "--min-messages", type=int, default=None,
                    help="prune: message-count threshold (default: %d)"
                         % config.MIN_MESSAGES)
    ap.add_argument("--hours", type=float, default=None,
                    help="prune: conversation idle hours threshold "
                         "(default: %g)" % config.PRUNE_AFTER_HOURS)
    args = ap.parse_args()

    # Update the mutable run-time options via the config module.
    config.set_options(include_thinking=args.include_thinking,
                       formats=args.format)

    if args.action == "run":
        if not acquire_run_lock():
            print("another agentlog daemon is already running; exiting.")
            sys.exit(0)
        write_pid(os.getpid())
        run_loop()
    elif args.action == "once":
        scan_and_save()
        print("scan complete. see log:", LOG_FILE)
    elif args.action == "start":
        cmd_start()
    elif args.action == "stop":
        cmd_stop()
    elif args.action == "status":
        cmd_status()
    elif args.action == "install":
        cmd_install()
    elif args.action == "uninstall":
        cmd_uninstall()
    elif args.action == "gui-shortcut":
        cmd_gui_shortcut()
    elif args.action == "build-icon":
        cmd_build_icon(args.path)
    elif args.action == "route":
        cmd_route()
    elif args.action == "prune":
        cmd_prune(min_messages=args.min_messages, hours=args.hours, dry_run=args.dry_run)
    elif args.action == "logs":
        from .diagnostics import read_log_tail
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        print("Runtime log:", config.LOG_FILE)
        print(read_log_tail(args.lines) or "No runtime log entries yet.")
    elif args.action == "daily":
        from .daily import collect_day, export_day, render_day
        if len(args.format) != 1:
            ap.error("daily: choose one output format")
        try:
            report = collect_day(args.date, args.agent)
        except ValueError:
            ap.error("daily: --date must be YYYY-MM-DD")
        if args.output:
            try:
                print(export_day(report, args.output, args.format[0]))
            except OSError as exc:
                ap.exit(1, "daily export failed: " + str(exc) + "\n")
        else:
            print(render_day(report, args.format[0]))
