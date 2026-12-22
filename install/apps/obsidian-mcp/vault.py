"""Vault内のMarkdownに限定した探索と、同期・同時編集を考慮した保存。"""

from collections import Counter
from contextlib import contextmanager
from hashlib import sha256
from itertools import islice
import os
from pathlib import Path
import stat
import tempfile

import notes


MAX_BYTES = 256 * 1024
LEDGERS = {"ログ/食事ログ.md", "ログ/体重記録.md"}


def page(items, limit, offset):
    if not 1 <= limit <= 50 or offset < 0:
        raise ValueError("件数は1〜50、開始位置は0以上で指定してください")
    rows = list(islice(items, offset, offset + limit + 1))
    return {"results": rows[:limit], "next_offset": offset + limit if len(rows) > limit else None}


def priority(path):
    # 普通の検索で機械記録や書籍の本文が台帳・知見を押し出さないようにする。
    if path.startswith("Attachments/health/records/"):
        return 3, path
    if path.startswith(("_scans/", "_raw/")):
        return 2, path
    return (0 if path.startswith(("Notes/", "_wiki/", "ログ/")) else 1), path


def linked(path):
    return path.is_symlink() or path.is_junction()


def decode(raw):
    return raw.decode("utf-8-sig").replace("\r\n", "\n")


def validate_size(raw):
    if len(raw) > MAX_BYTES:
        raise ValueError("ノートは256KiB以下にしてください")


class Vault:
    def __init__(self, root: Path):
        self.root = root.resolve(strict=True)
        if not self.root.is_dir():
            raise ValueError("vaultには既存のディレクトリを指定してください")

    def path(self, relative, *, folder=False):
        if folder and not relative:
            return self.root
        parts = relative.replace("\\", "/").split("/")
        current = self.root
        for part in parts:
            if not part or part.startswith(".") or ":" in part or "\0" in part:
                raise ValueError("隠しファイルや上位ディレクトリを含まない相対パスを指定してください")
            current /= part
            if linked(current):
                raise ValueError("シンボリックリンクは対象外です")
        if not current.resolve().is_relative_to(self.root):
            raise ValueError("vault外のファイルは対象外です")
        if not folder and current.suffix.lower() != ".md":
            raise ValueError("対象は.mdファイルです")
        return current

    def paths(self, folder="", *, folders=False):
        base = self.path(folder, folder=True)
        if not base.is_dir():
            raise ValueError("既存のフォルダを指定してください")
        result = []
        for here, dirs, files in base.walk():
            dirs[:] = [d for d in dirs if not d.startswith(".") and not linked(here / d)]
            for name in dirs if folders else files:
                if not folders and (name.startswith(".") or not name.lower().endswith(".md")):
                    continue
                entry = here / name
                if not folders and (linked(entry) or not entry.is_file()):
                    continue
                result.append(entry.relative_to(self.root).as_posix())
        return sorted(result, key=priority)

    def raw(self, path):
        target = self.path(path)
        if not target.is_file():
            raise ValueError("ノートがありません。searchで相対パスを確認してください")
        with target.open("rb") as stream:
            value = stream.read(MAX_BYTES + 1)
        validate_size(value)
        return value

    def read(self, path):
        return decode(self.raw(path))

    def documents(self, scope="", paths=None):
        if scope and self.path(scope, folder=True).is_file():
            yield scope, self.read(scope)
            return
        for path in self.paths(scope) if paths is None else paths:
            try:
                yield path, self.read(path)
            except (ValueError, OSError):
                continue

    def search(self, query, path="", case=False, *, context=False):
        if not query.strip():
            raise ValueError("検索語を指定してください")
        key = query if case else query.casefold()
        for name, body in self.documents(path):
            if context:
                for number, line in enumerate(body.split("\n"), 1):
                    at = (line if case else line.casefold()).find(key)
                    if at >= 0:
                        yield {"path": name, "line": number, "text": line[max(0, at-120):at+360]}
                continue
            at = (body if case else body.casefold()).find(key)
            if at < 0 and key not in (name if case else name.casefold()):
                continue
            start = max(at - 80, 0)
            yield {"id": name, "title": Path(name).stem, "excerpt": body[start:start + 320]}

    def metadata(self, path, folder, name, value, *, tags=False):
        if path and folder:
            raise ValueError("ノートとフォルダは片方だけ指定してください")
        if value is not None and not name:
            raise ValueError("値で絞るときは名前も指定してください")
        counts = Counter()
        source = [(path, self.read(path))] if path else self.documents(folder)
        for relative, body in source:
            try:
                data = notes.fields(body)
                keys = notes.tags(body, data) if tags else data
            except ValueError:
                if path:
                    raise
                continue
            if name:
                if name not in keys:
                    continue
                actual = None if tags else data[name]
                values = actual if isinstance(actual, list) else [actual]
                if value is None or value in values:
                    yield {"path": relative} if tags else {"path": relative, "value": actual}
            elif path:
                for key in keys:
                    yield {"tag": key} if tags else {"name": key, "value": data[key]}
            else:
                counts.update(list(keys))
        for key, count in sorted(counts.items()):
            yield {"name": key, "count": count}

    def links(self, path, *, incoming=False):
        target = self.path(path).relative_to(self.root).as_posix()
        body = self.read(target)
        paths = self.paths()
        index = notes.Links(paths)
        if not incoming:
            yield from index.outgoing(target, body)
            return
        for name, text in self.documents(paths=paths):
            try:
                count = sum(1 for item in index.outgoing(name, text) if item["path"] == target)
            except ValueError:
                continue
            if count:
                yield {"path": name, "count": count}

    @contextmanager
    def writing(self, path):
        target = self.path(path)
        relative = target.relative_to(self.root).as_posix().casefold()
        if (relative.startswith(("_raw/", "_scans/", "attachments/health/"))
                or target.name.casefold() in {"agents.md", "claude.md", "健康ダッシュボード.md"}
                or (relative.startswith("ログ/") and "_健康記録_" in target.name)):
            raise ValueError("原本・自動生成物・エージェント指示は編集対象外です")
        if not target.parent.is_dir():
            raise ValueError("保存先フォルダがありません。既存のフォルダを指定してください")
        staging = self.root / ".git"
        if linked(staging) or (staging.exists() and not staging.is_dir()):
            raise ValueError("同期ロックの場所が不正です")
        lock = (staging if staging.is_dir() else self.root) / "obsidian-vault-sync.lock"
        try:
            lock.mkdir()
        except FileExistsError:
            raise ValueError("同期または保存の処理中です。少し待って再試行してください") from None
        try:
            yield self.path(path)
        finally:
            lock.rmdir()

    def save(self, path, *, content=None, version=None, transform=None):
        with self.writing(path) as target:
            if transform is None:
                raw = content.encode("utf-8")
            else:
                old = self.raw(path)
                if version != sha256(old).hexdigest():
                    raise ValueError("読み取り後に変更されています。readで再取得してください")
                body = decode(old)
                updated = transform(body).replace("\r\n", "\n")
                if updated == body:
                    raise ValueError("変更がありません")
                if b"\r\n" in old:
                    if b"\n" in old.replace(b"\r\n", b""):
                        raise ValueError("改行コードが混在しているため編集できません")
                    updated = updated.replace("\n", "\r\n")
                raw = updated.encode("utf-8-sig" if old.startswith(b"\xef\xbb\xbf") else "utf-8")
            validate_size(raw)
            # 作成時は同名を拒否。更新時は既存の権限を保ち、書きかけの本文を公開しない。
            fd, name = tempfile.mkstemp(dir=target.parent, prefix=".obsidian-")
            temp = Path(name)
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(raw)
                if transform is None:
                    os.link(temp, target)
                else:
                    temp.chmod(stat.S_IMODE(target.stat().st_mode))
                    if self.raw(path) != old:
                        raise ValueError("保存中に内容が変わりました。readで再取得してください")
                    os.replace(temp, target)
            except FileExistsError:
                raise ValueError("同名ノートがあります。別名で新規保存してください") from None
            finally:
                temp.unlink(missing_ok=True)
            result = {"id": path, "bytes": len(raw), "version": sha256(raw).hexdigest()}
            if target.relative_to(self.root).as_posix() in LEDGERS:
                import health
                result["dashboard_status"] = health.storage_module().refresh_dashboard(self.root)
            return result
