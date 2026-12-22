"""Obsidianのノートを相対パスで検索・参照・編集する。"""

import argparse
from hashlib import sha256
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict

import health
import notes
from vault import Vault, decode, page


READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
ADD = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
EDIT = ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    old: str
    new: str


def build_server(root: Path, port: int = 8765) -> FastMCP:
    vault = Vault(root)
    mcp = FastMCP("obsidian_mcp", host="127.0.0.1", port=port,
                  stateless_http=True, json_response=True)

    @mcp.tool(annotations=READ)
    def files(folder: str = "", limit: int = 50, offset: int = 0) -> dict:
        """フォルダ以下のMarkdownの相対パスを列挙。続きはnext_offsetをoffsetに指定。"""
        return page(vault.paths(folder), limit, offset)

    @mcp.tool(annotations=READ)
    def folders(folder: str = "", limit: int = 50, offset: int = 0) -> dict:
        """フォルダ以下のサブフォルダを再帰的に列挙。省略時はVault全体。"""
        return page(vault.paths(folder, folders=True), limit, offset)

    @mcp.tool(annotations=READ)
    def search(query: str, limit: int = 20, path: str = "", case: bool = False, offset: int = 0) -> dict:
        """名前・本文の部分一致検索。pathはフォルダか.md。caseで大小区別。limitは1〜50。台帳はログを指定。"""
        return page(vault.search(query, path, case), limit, offset)

    @mcp.tool(annotations=READ)
    def search_context(query: str, path: str = "", case: bool = False,
                       limit: int = 20, offset: int = 0) -> dict:
        """本文の一致行を相対パス・行番号・抜粋で取得。pathはフォルダか.md。続きはnext_offset。"""
        return page(vault.search(query, path, case, context=True), limit, offset)

    @mcp.tool(annotations=READ)
    def fetch(id: str) -> dict:
        """searchのidからMarkdown全文を取得。部分読み取り・編集前の確認にはreadを使う。"""
        return {"id": id, "text": vault.read(id)}

    @mcp.tool(annotations=READ)
    def read(path: str, heading: str | None = None, start_line: int | None = None,
             end_line: int | None = None) -> dict:
        """相対パスの全文、見出し（子見出し含む）、または行範囲（1始まり、両端含む）と編集用versionを取得。"""
        raw = vault.raw(path)
        body = decode(raw)
        first, last = notes.bounds(body, heading, start_line, end_line)
        return {"path": path, "version": sha256(raw).hexdigest(), "start_line": first,
                "end_line": last, "total_lines": notes.line_count(body),
                "text": body[notes.after_line(body, first - 1):notes.after_line(body, last)]}

    @mcp.tool(annotations=READ)
    def outline(path: str, limit: int = 50, offset: int = 0) -> dict:
        """ノートの見出し名、階層、開始・終了行を列挙。長いノートのread範囲を選ぶ。"""
        return page(notes.outline(vault.read(path)), limit, offset)

    @mcp.tool(annotations=READ)
    def links(path: str, limit: int = 50, offset: int = 0) -> dict:
        """ノートの内部リンクを行番号付きで列挙。リンク先を特定できないときはpathがnull。"""
        return page(vault.links(path), limit, offset)

    @mcp.tool(annotations=READ)
    def backlinks(path: str, limit: int = 50, offset: int = 0) -> dict:
        """指定ノートにリンクするノートの相対パスとリンク数を列挙。"""
        return page(vault.links(path, incoming=True), limit, offset)

    @mcp.tool(annotations=READ)
    def properties(path: str = "", name: str = "", value: str | None = None, folder: str = "",
                   limit: int = 50, offset: int = 0) -> dict:
        """pathのプロパティを読む。省略時は名前ごとの件数。nameと任意のvalueで該当ノートを検索。配列は要素一致。"""
        return page(vault.metadata(path, folder, name, value), limit, offset)

    @mcp.tool(annotations=READ)
    def tags(path: str = "", name: str = "", folder: str = "", limit: int = 50, offset: int = 0) -> dict:
        """ノートのタグ、またはVault・folder内のタグ別ノート数を列挙。nameで該当ノートを検索。"""
        return page(vault.metadata(path, folder, name.lstrip("#"), None, tags=True), limit, offset)

    @mcp.tool(annotations=ADD)
    def create(path: str, content: str) -> dict:
        """既存フォルダに.mdを新規作成。上書き不可。食事・体重は新規作成せず、既存の台帳をreadしてreplace。"""
        return vault.save(path, content=content)

    @mcp.tool(annotations=ADD)
    def create_note(path: str, content: str) -> dict:
        """互換用。createと同じ新規作成。既存ノートは上書きしない。"""
        return create(path, content)

    @mcp.tool(annotations=ADD)
    def append(path: str, content: str, version: str, heading: str | None = None, inline: bool = False) -> dict:
        """readのversionを指定し、ノート末尾か一意の見出し節の末尾に追記。inlineなら改行を補わない。"""
        return vault.save(path, version=version, transform=lambda body: notes.insert(
            body, content, before=False, heading=heading, inline=inline))

    @mcp.tool(annotations=ADD)
    def prepend(path: str, content: str, version: str, heading: str | None = None, inline: bool = False) -> dict:
        """readのversionを指定し、プロパティ直後か一意の見出し直後に追記。inlineなら改行を補わない。"""
        return vault.save(path, version=version, transform=lambda body: notes.insert(
            body, content, before=True, heading=heading, inline=inline))

    @mcp.tool(annotations=EDIT)
    def replace(path: str, version: str, changes: list[Change]) -> dict:
        """readのversionと1〜20組のold・newで一括置換。元の本文で各oldが一度だけ一致し範囲が重ならない場合のみ保存。"""
        return vault.save(path, version=version, transform=lambda body: notes.replace_unique(
            body, [(change.old, change.new) for change in changes]))

    @mcp.tool(annotations=READ)
    def health_status() -> dict:
        """健康記録の保存範囲、同期の前回成否とタイマー稼働を確認する。健康値や資格情報は返さない。"""
        return health.status()

    @mcp.tool(annotations=READ)
    def health_day(date: str) -> dict:
        """YYYY-MM-DDのアプリ形式の健康記録を取得。欠測はnull、同日の歩数・睡眠の観測値は足さない。食事・体重の台帳はsearch_contextとreadで読む。"""
        return health.day(vault, date)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                        idempotentHint=True, openWorldHint=False))
    def health_record(record_id: str, kind: str, occurred_at: str, text: str = "", value: float | None = None) -> dict:
        """アプリ形式の互換保存専用。食事・体重の台帳には使わずreadとreplaceで更新。kindはmeal/weight/steps/sleep。再送時は同じUUID、時刻は秒とUTCオフセット付き。"""
        return health.record(vault.root, record_id, kind, occurred_at, text, value)

    return mcp


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vault", type=Path, required=True)
    parser.add_argument("--transport", choices=("stdio", "streamable-http"), default="stdio")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    build_server(args.vault, args.port).run(transport=args.transport)
