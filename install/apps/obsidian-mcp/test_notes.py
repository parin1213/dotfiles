"""実Vaultに触れず、読み取り・編集と失敗時のファイルを検証する。"""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import notes
from server import build_server
from vault import MAX_BYTES


class NoteTools(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        for folder in ("Notes", "_wiki", "_scans", "_raw", "ログ", ".git", "Attachments/health/records"):
            (self.root / folder).mkdir(parents=True)
        self.server = build_server(self.root)
        self.path = "Notes/記録.md"
        self.file = self.root / self.path
        self.body = ("---\ntype: note\ntags: [til, '開発']\ntopic:\n  - engineering\n---\n"
                     "# 表題\n## 今日\n本文 #実験/一\n### 子\n[[関連#資料|参照]]\n## 翌日\n"
                     "[本文](../_wiki/%E9%96%A2%E9%80%A3.md)\n[[未作成]]\n"
                     "~~~md\n## 例\n[[関連]] #見本\n~~~\n")
        self.file.write_bytes(self.body.encode())
        (self.root / "_wiki/関連.md").write_bytes("# 資料\n".encode())

    async def call(self, tool, **args):
        result = await self.server.call_tool(tool, args)
        return json.loads(result[0].text)

    async def reject(self, tool, reason, **args):
        with self.assertRaisesRegex(Exception, reason):
            await self.call(tool, **args)

    async def test_priority_scope_and_pagination(self):
        for i in range(25):
            (self.root / f"Attachments/health/records/{i}.md").write_bytes(b"2026-12-20")
        (self.root / "ログ/食事ログ.md").write_bytes(b"2026-12-20 Meal\nMeal\n")
        (self.root / ".git/hidden.md").write_bytes(b"2026-12-20")
        result = await self.call("search", query="2026-12-20")
        self.assertEqual(result["results"][0]["id"], "ログ/食事ログ.md")
        more = await self.call("search", query="2026-12-20", offset=result["next_offset"])
        self.assertEqual(len(more["results"]), 6)
        self.assertIsNone(more["next_offset"])
        scoped = await self.call("search", path="ログ", query="2026-12-20")
        self.assertEqual(len(scoped["results"]), 1)
        result = await self.call("search_context", query="meal", path="ログ/食事ログ.md")
        self.assertEqual([row["line"] for row in result["results"]], [1, 2])
        self.assertFalse((await self.call("search_context", query="meal", case=True))["results"])
        self.assertEqual((await self.call("files", folder="Notes"))["results"], [self.path])
        self.assertNotIn(".git", (await self.call("folders"))["results"])
        await self.reject("folders", "相対パス", folder="..")
        await self.reject("search", "件数", query="x", limit=51)
        await self.reject("search", "件数", query="x", offset=-1)

    async def test_sections(self):
        rows = (await self.call("outline", path=self.path))["results"]
        self.assertEqual([h["heading"] for h in rows], ["表題", "今日", "子", "翌日"])
        part = await self.call("read", path=self.path, heading="今日")
        self.assertEqual(part["text"], "## 今日\n本文 #実験/一\n### 子\n[[関連#資料|参照]]\n")
        self.assertEqual((part["start_line"], part["end_line"]), (8, 11))
        single = await self.call("read", path=self.path, start_line=9, end_line=9)
        self.assertEqual(single["text"], "本文 #実験/一\n")
        self.assertEqual(part["version"], single["version"])
        await self.reject("read", "行範囲", path=self.path, start_line=0)
        await self.reject("read", "見出し", path=self.path, heading="例")

    async def test_links_and_tags(self):
        links = (await self.call("links", path=self.path))["results"]
        self.assertEqual([link["path"] for link in links], ["_wiki/関連.md", "_wiki/関連.md", None])
        refs = await self.call("backlinks", path="_wiki/関連.md")
        self.assertEqual(refs["results"], [{"path": self.path, "count": 2}])
        self.assertEqual({t["tag"] for t in (await self.call("tags", path=self.path))["results"]},
                         {"til", "開発", "実験/一"})
        self.assertEqual((await self.call("tags", name="#開発"))["results"], [{"path": self.path}])
        paths = await self.call("properties", name="topic", value="engineering", folder="Notes")
        self.assertEqual(paths["results"], [{"path": self.path, "value": ["engineering"]}])
        self.assertIn({"name": "type", "count": 1}, (await self.call("properties"))["results"])
        self.assertIn({"name": "type", "value": "note"},
                      (await self.call("properties", path=self.path))["results"])

    async def test_create_insert_replace_and_stale_version(self):
        path = "Notes/別.md"
        created = await self.call("create", path=path, content="---\ntype: note\n---\n# 題\n元\n## 次\n")
        await self.reject("create", "同名", path=path, content="上書き")
        first = await self.call("prepend", path=path, content="概要", version=created["version"])
        await self.reject("append", "再取得", path=path, content="古い", version=created["version"])
        second = await self.call("append", path=path, content="追記", version=first["version"], heading="次")
        third = await self.call("replace", path=path, version=second["version"],
                                changes=[{"old": "元", "new": "元の文"}, {"old": "追記", "new": "修正"}])
        self.assertEqual((await self.call("read", path=path))["version"], third["version"])
        self.assertEqual((self.root / path).read_bytes().decode(),
                         "---\ntype: note\n---\n概要\n# 題\n元の文\n## 次\n修正\n")

    async def test_failed_updates_leave_original(self):
        version = (await self.call("read", path=self.path))["version"]
        for changes in ([("本文", "a")], [("表題", "b"), ("存在しない文字", "a")],
                        [("今日", "b"), ("## 今日", "a")], [("表題", "")]):
            await self.reject("replace", "置換", path=self.path, version=version,
                              changes=[{"old": a, "new": b} for a, b in changes])
        await self.reject("append", "256KiB", path=self.path, content="A" * MAX_BYTES, version=version)
        lock = self.root / ".git/obsidian-vault-sync.lock"
        lock.mkdir()
        await self.reject("prepend", "同期", path=self.path, content="一文", version=version)
        self.assertTrue(lock.is_dir())
        lock.rmdir()
        with patch("vault.os.replace", side_effect=OSError("保存エラー")):
            await self.reject("append", "保存エラー", path=self.path, content="一文", version=version)
        self.assertFalse(lock.exists())
        self.assertEqual(list(self.file.parent.iterdir()), [self.file])
        self.assertEqual(self.file.read_bytes(), self.body.encode())

    async def test_protected_files_and_newlines(self):
        for path in ("_raw/原文.md", "_scans/索引.md", "Attachments/health/records/記録.md",
                     "ログ/健康ダッシュボード.md", "AGENTS.md", "Notes/CLAUDE.md"):
            await self.reject("create_note", "対象外", path=path, content="書き込み")
            (self.root / path).write_bytes(b"test")
            await self.reject("replace", "対象外", path=path, version="unknown", changes=[])
        self.file.write_bytes(b"\xef\xbb\xbfabc\r\ndef\r\n")
        version = (await self.call("read", path=self.path))["version"]
        await self.call("prepend", path=self.path, version=version, content="line")
        self.assertEqual(self.file.read_bytes(), b"\xef\xbb\xbfline\r\nabc\r\ndef\r\n")

    async def test_dashboard_after_ledger_save(self):
        path = "ログ/体重記録.md"
        (self.root / path).write_bytes(b"# test\n")
        version = (await self.call("read", path=path))["version"]
        with patch("health.storage_module") as storage:
            storage.return_value.refresh_dashboard.return_value = "success"
            result = await self.call("append", path=path, content="測定", version=version)
            self.assertEqual(result["dashboard_status"], "success")
            storage.return_value.refresh_dashboard.assert_called_once_with(self.root.resolve())

    async def test_inline_and_line_numbers(self):
        self.file.write_bytes("# A\n1\u20282\n# B\n".encode())
        part = await self.call("read", path=self.path, start_line=3)
        self.assertEqual(part["text"], "# B\n")
        await self.call("append", path=self.path, heading="A", version=part["version"],
                        content="3", inline=True)
        self.assertEqual(self.file.read_bytes(), "# A\n1\u202823\n# B\n".encode())

    def test_overlapping_text_and_duplicate_heading(self):
        with self.assertRaises(ValueError):
            notes.replace_unique("aaa", [("aa", "bb")])
        with self.assertRaises(ValueError):
            notes.section("# A\n# A", "A")
