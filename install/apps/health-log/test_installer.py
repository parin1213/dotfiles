"""Linux上で、常駐登録を行わず導入スクリプトの生成と冪等性を検証する。"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(sys.platform == "linux" and shutil.which("systemd-analyze"), "導入スクリプトはLinux上で検証します")
class InstallerTests(unittest.TestCase):
    def test_sync_installer_guards_and_second_run(self):
        source = Path(__file__).parent.parent / "health-steps-sync.sh"
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            app = root / "install/apps/health-log"
            app.mkdir(parents=True)
            shutil.copyfile(source, app.parent / "health-steps-sync.sh")
            for name in ("sync_credentials_exec.py", "google_sync.py"):
                shutil.copyfile(Path(__file__).parent / name, app / name)
            config = root / "home/.chezmoidata.toml"
            config.parent.mkdir()
            settings = (
                '[health_steps_sync]\naccount="test@example.invalid"\nproject_id="test-health-project"\n'
                'timezone="{zone}"\ninterval_minutes=60\nrecent_days=2\n'
            )
            config.write_text(settings.format(zone=""))
            user_home = root / "user"
            for child in ("ログ", ".git"):
                (user_home / "obsidian-vault" / child).mkdir(parents=True)
            binaries = root / "bin"
            binaries.mkdir()
            control = binaries / "systemctl"
            control.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$HOME/systemctl-calls"\n')
            control.chmod(0o700)
            env = os.environ | {
                "HOME": str(user_home),
                "OBSIDIAN_VAULT": str(user_home / "obsidian-vault"),
                "PATH": str(binaries) + os.pathsep + os.environ["PATH"],
            }
            script = str(app.parent / "health-steps-sync.sh")

            def run():
                result = subprocess.run(["bash", script], env=env, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)

            units = user_home / ".config/systemd/user"
            run()
            self.assertFalse(units.exists())
            config.write_text(settings.format(zone="UTC"))
            run()
            self.assertFalse(units.exists())

            credential = user_home / ".local/share/health-steps-sync/credentials/google-health.cred"
            credential.parent.mkdir(parents=True)
            credential.write_bytes(b"fixture-encrypted-not-real")
            credential.chmod(0o600)
            run()
            unit = units / "health-steps-sync.service"
            self.assertIn("RuntimeDirectory=health-steps-sync", unit.read_text())
            self.assertIn("OnUnitActiveSec=60min", unit.with_suffix(".timer").read_text())
            calls = user_home / "systemctl-calls"
            self.assertIn("--user restart health-steps-sync.timer", calls.read_text())

            calls.write_text("")
            run()
            repeated = calls.read_text()
            self.assertNotIn("restart", repeated)
            self.assertNotIn("daemon-reload", repeated)
            self.assertIn("--user start health-steps-sync.timer", repeated)


if __name__ == "__main__":
    unittest.main(verbosity=2)
