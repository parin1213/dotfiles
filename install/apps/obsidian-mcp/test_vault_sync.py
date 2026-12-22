"""時刻を固定し、予約の更新、復旧、対象外の操作をテストする。"""

import json
from pathlib import Path
from subprocess import CompletedProcess
import tempfile
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from server import build_server
from vault_sync import NS, VaultSync


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.git = Path(directory.name)
        self.timer = self.enterContext(patch("vault_sync.Timer"))
        self.clock = self.enterContext(patch("vault_sync.time.time_ns", return_value=1000 * NS))
        self.sync = VaultSync(self.git, "test")
        self.timer.assert_not_called()

    def test_last_save_and_limit(self):
        self.sync.saved()
        self.assertEqual(self.timer.call_args.args[0], 30)
        for elapsed in range(15, 180, 15):
            self.clock.return_value = (1000 + elapsed) * NS
            self.sync.saved()
            self.assertEqual(self.sync._read(), (1000 * NS, min(1000 + elapsed + 30, 1180) * NS))
        self.assertEqual(self.timer.call_args.args[0], 15)
        self.timer.return_value.cancel.assert_called()
        self.clock.return_value = 1181 * NS
        self.sync.saved()
        self.assertEqual(self.timer.call_args.args[0], 0)

    def test_resume_remaining_time(self):
        self.sync.saved()
        self.clock.return_value += 12 * NS
        VaultSync(self.git, "test")
        self.assertEqual(self.timer.call_args.args[0], 18)

    def test_busy_retries_but_finished_timer_does_not(self):
        self.sync.saved()
        self.clock.return_value += 31 * NS
        with patch.object(self.sync, "_run", return_value=CompletedProcess([], 75)) as run:
            self.sync._automatic()
            self.assertEqual(self.timer.call_args.args[0], 1)
            self.sync.pending.unlink()
            self.sync._automatic()
            run.assert_called_once_with("--mcp-due")

    def test_manual_needs_receipt(self):
        for code, output in [(0, b""), (75, b""), (1, b"mcp-pushed=1\n")]:
            with patch.object(self.sync, "_run", return_value=CompletedProcess([], code, output)):
                with self.assertRaises(ValueError):
                    self.sync.now()

    def test_reservation_failure_does_not_fail_the_write(self):
        with patch("vault_sync.tempfile.mkstemp", side_effect=OSError), self.assertLogs("vault_sync"):
            self.sync.saved()
        self.timer.assert_not_called()


class WriteTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_successful_writes_before_unlock(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for folder in (".git", "Attachments", "ログ"):
                (root / folder).mkdir()
            sync = Mock()
            sync.saved.side_effect = lambda: self.assertTrue((root / ".git/obsidian-vault-sync.lock").is_dir())
            with patch.object(VaultSync, "for_vault", return_value=sync):
                server = build_server(root)

            async def call(name, **arguments):
                blocks = await server.call_tool(name, arguments)
                return json.loads(blocks[0].text)

            path = "例.md"
            await call("create_note", path=path, content="例\n")
            data = await call("read", path=path)
            await call("files")
            with self.assertRaisesRegex(Exception, "同名"):
                await call("create", path=path, content="失敗")
            sync.saved.assert_called_once()
            data = await call("append", path=path, version=data["version"], content="末尾")
            data = await call("prepend", path=path, version=data["version"], content="冒頭")
            await call("replace", path=path, version=data["version"], changes=[{"old": "例", "new": "例文"}])
            self.assertEqual(sync.saved.call_count, 4)
            await call("create_attachment", path="Attachments/例.png",
                       data_base64="iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
            self.assertEqual(sync.saved.call_count, 5)
            entry = dict(kind="steps", record_id=str(uuid4()), value=77, occurred_at="2026-11-06T12:00:00+09:00")
            await call("health_record", **entry)
            await call("health_record", **entry)
            self.assertEqual(sync.saved.call_count, 6)
