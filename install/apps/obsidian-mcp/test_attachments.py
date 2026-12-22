"""一時Vaultで画像の保存、読取、参照と書き込み拒否を確認する。"""

import base64
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

import attachments
from server import build_server


def sample(fmt):
    data = BytesIO()
    with Image.new("RGB", (4, 3), "green") as image:
        image.save(data, format=fmt)
    return data.getvalue()


class AttachmentTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for folder in ("Attachments/health", "Notes", "_scans", ".git", ".obsidian"):
            (self.root / folder).mkdir(parents=True)
        self.server = build_server(self.root)
        self.path = "Attachments/写真.png"
        self.raw = sample("PNG")
        self.encoded = base64.b64encode(self.raw).decode()
        self.file = {"download_url": "https://files.oaiusercontent.com/fixture?sig=test",
                     "file_id": "sample"}

    async def call(self, tool, **args):
        blocks = await self.server.call_tool(tool, args)
        if tool == "read_attachment":
            return blocks[0]
        return json.loads(blocks[0].text)

    async def test_formats(self):
        for suffix, fmt in attachments.FORMATS.items():
            with self.subTest(suffix=suffix):
                data = sample(fmt)
                path = f"Attachments/資料{suffix.upper()}"
                saved = await self.call("create_attachment", path=path, data_base64=base64.b64encode(data).decode())
                self.assertEqual(saved["embed"], f"![[{path}]]")
                self.assertEqual(saved["bytes"], len(data))
                self.assertEqual((self.root / path).read_bytes(), data)
                result = await self.call("read_attachment", path=path)
                self.assertEqual(result.type, "image")
                self.assertEqual(result.mimeType, "image/" + fmt.lower())
                self.assertEqual(base64.b64decode(result.data), data)

    async def test_list_and_resolve_images_without_changing_note_defaults(self):
        (self.root / self.path).write_bytes(self.raw)
        (self.root / "_scans/資料.png").write_bytes(self.raw)
        (self.root / ".obsidian/隠し.png").write_bytes(self.raw)
        body = "![[写真.png|300]]\n![図](../Attachments/写真.png)\n![[Attachments/写真.png]]\n"
        (self.root / "Notes/例.md").write_text(body, encoding="utf-8")
        self.assertEqual((await self.call("files"))["results"], ["Notes/例.md"])
        self.assertEqual((await self.call("files", ext="image"))["results"], [self.path, "_scans/資料.png"])
        self.assertEqual((await self.call("files", ext="png", folder="Attachments"))["results"], [self.path])
        links = (await self.call("links", path="Notes/例.md"))["results"]
        self.assertEqual([link["path"] for link in links], [self.path] * 3)

    async def test_paths_and_sync(self):
        for path in ("../outside.png", "/outside.png", ".obsidian/隠し.png", "Attachments/../out.png",
                     "Attachments/健康.md", "Attachments/health/test.png", "Attachments/図|300.png",
                     "_scans/new.png", "Notes/写真.png", "Attachments/missing/x.png"):
            with self.subTest(path=path), self.assertRaises(Exception):
                await self.call("create_attachment", path=path, data_base64=self.encoded)
        self.assertEqual(list(self.root.rglob("*.png")), [])
        lock = self.root / ".git/obsidian-vault-sync.lock"
        lock.mkdir()
        with self.assertRaisesRegex(Exception, "同期"):
            await self.call("create_attachment", path=self.path, data_base64=self.encoded)
        self.assertTrue(lock.is_dir())
        self.assertFalse((self.root / self.path).exists())

    async def test_input_and_limits(self):
        for options in ({}, {"file": self.file, "data_base64": self.encoded}, {"data_base64": "$$"},
                        {"data_base64": "eHl6"}, {"data_base64": self.encoded[:24]}):
            with self.assertRaises(Exception):
                await self.call("create_attachment", path=self.path, **options)
        with self.assertRaisesRegex(Exception, "拡張子"):
            await self.call("create_attachment", path="Attachments/写真.jpg", data_base64=self.encoded)
        with patch.object(attachments, "MAX_PIXELS", 11), self.assertRaisesRegex(Exception, "画素"):
            await self.call("create_attachment", path=self.path, data_base64=self.encoded)
        with patch.object(attachments, "MAX_BYTES", 32), self.assertRaisesRegex(Exception, "MiB"):
            await self.call("create_attachment", path=self.path, data_base64=self.encoded)
        self.assertFalse((self.root / self.path).exists())
        (self.root / self.path).write_bytes(b"invalid")
        with self.assertRaisesRegex(Exception, "壊れて"):
            await self.call("read_attachment", path=self.path)
        with self.assertRaisesRegex(Exception, "同名"):
            await self.call("create_attachment", path=self.path, data_base64=self.encoded)
        self.assertEqual((self.root / self.path).read_bytes(), b"invalid")

    async def test_chat_file(self):
        with patch("attachments.HTTPSConnection") as connect:
            client = connect.return_value
            response = client.getresponse.return_value.__enter__.return_value
            response.status = 200
            response.length = None
            response.read1.side_effect = [self.raw, b""]
            await self.call("create_attachment", path=self.path, file=self.file)
            connect.assert_called_once_with("files.oaiusercontent.com", timeout=10)
            client.request.assert_called_once_with("GET", "/fixture?sig=test")
            client.close.assert_called_once()
        self.assertEqual((self.root / self.path).read_bytes(), self.raw)

    async def test_untrusted_urls_redirects_and_size(self):
        with patch("attachments.HTTPSConnection") as connect:
            for url in ("http://files.oaiusercontent.com/test", "https://example.org/",
                        "https://files.oaiusercontent.com@example.org/"):
                with self.assertRaisesRegex(Exception, "一時ファイル"):
                    await self.call("create_attachment", path=self.path, file=self.file | {"download_url": url})
            connect.assert_not_called()
            response = connect.return_value.getresponse.return_value.__enter__.return_value
            response.status = 302
            with self.assertRaisesRegex(Exception, "一時ファイル") as error:
                await self.call("create_attachment", path=self.path, file=self.file)
            self.assertNotIn("sig=test", str(error.exception))
            response.status = 200
            response.length = attachments.MAX_BYTES + 1
            with self.assertRaisesRegex(Exception, "MiB"):
                await self.call("create_attachment", path=self.path, file=self.file)
            response.read1.assert_not_called()
        self.assertFalse((self.root / self.path).exists())

    async def test_static_svg(self):
        def svg(body):
            return f'<svg xmlns="http://www.w3.org/2000/svg">{body}</svg>'.encode()
        path = "Attachments/図.svg"
        for bad in (svg("<script/>"), svg('<g onload="test"/>'), svg('<image href="a.jpg"/>'),
                    svg("<style>@import 'test';</style>"), svg('<rect fill="url(other.svg)"/>'),
                    b"<!DOCTYPE svg>" + svg("")):
            with self.assertRaisesRegex(Exception, "SVG"):
                await self.call("create_attachment", path=path, data_base64=base64.b64encode(bad).decode())
        data = svg('<rect width="2" height="3"/>')
        await self.call("create_attachment", path=path, data_base64=base64.b64encode(data).decode())
        image = await self.call("read_attachment", path=path)
        self.assertEqual(image.mimeType, "image/svg+xml")
        self.assertEqual(base64.b64decode(image.data), data)
