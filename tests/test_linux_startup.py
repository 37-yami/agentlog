import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentlog import cli, winapi


class TestLinuxStartup(unittest.TestCase):
    def test_shell_install_reinstall_and_remove(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(Path, "home", return_value=Path(directory)), \
                patch.object(cli, "read_pid", return_value=None), patch.object(cli, "cmd_start") as start:
            home = Path(directory)
            original = b"export EXAMPLE=1\n"
            (home / ".bash_profile").write_bytes(original)
            for _ in range(2):
                cli._install_shell("/root/my project's/agentlog.py")
            self.assertTrue(start.called)
            self.assertIn("interactive shell", cli.linux_autostart())
            self.assertFalse((home / ".profile").exists())
            for name in (".bashrc", ".bash_profile"):
                content = (home / name).read_text()
                self.assertEqual(content.count(cli._HOOK_MARK), 1)
                self.assertIn("</dev/null", content)
            for path in cli._shell_profiles():
                cli._update_profile(path)
            self.assertEqual((home / ".bash_profile").read_bytes(), original)
            self.assertEqual((home / ".bashrc").read_bytes(), b"")

    def test_container_without_systemd(self):
        with patch.object(os.path, "isdir", return_value=False), patch.object(cli, "run_cmd") as run:
            self.assertFalse(cli._install_systemd("/root/agentlog.py"))
            run.assert_not_called()

    def test_systemd_service_install(self):
        with tempfile.TemporaryDirectory() as directory:
            unit = Path(directory) / "agentlog.service"
            with patch.object(cli, "SYSTEMD_UNIT_DIR", directory), patch.object(cli, "SYSTEMD_UNIT_PATH", unit), \
                    patch.object(os, "getuid", return_value=1000, create=True), \
                    patch.object(cli, "run_cmd", return_value=(0, "", "")), \
                    patch.object(cli, "systemctl_user", return_value=0) as service, \
                    patch.object(os.path, "isdir", return_value=True):
                self.assertTrue(cli._install_systemd("/home/my project/agentlog.py"))
                service.assert_called_with("enable", "--now", "agentlog.service")
                self.assertIn('"/home/my project/agentlog.py" run', unit.read_text())

    def test_reused_pid_is_ignored(self):
        from io import BytesIO, StringIO
        with patch.object(winapi.sys, "platform", "linux"), patch.object(os.path, "isdir", return_value=True), \
                patch("builtins.open", side_effect=[StringIO("42"), BytesIO(b"python\0other.py\0run\0")]):
            self.assertIsNone(winapi.read_pid())
