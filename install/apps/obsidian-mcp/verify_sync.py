"""Linuxの一時HOMEとローカルのbareリポジトリで、実際の自動Pushを検証する。"""

import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from verify_http import tool_payload

APP = Path(__file__).resolve().parent


@asynccontextmanager
async def client(environment):
    params = StdioServerParameters(command=sys.executable, env=environment,
        args=["-B", str(APP / "server.py"), "--vault", str(Path(environment["HOME"]) / "obsidian-vault")])
    async with stdio_client(params) as streams, ClientSession(*streams) as session:
        await session.initialize()

        async def call(tool, *, error=False, **kwargs):
            response = await session.call_tool(tool, kwargs)
            assert bool(response.isError) == error, (tool, response)
            return None if error else tool_payload(response)

        yield call


async def verify():
    with tempfile.TemporaryDirectory(prefix="mcp-sync-") as folder:
        home = Path(folder)
        vault = home / "obsidian-vault"
        vault.mkdir()
        remote = home / "remote.git"
        script = home / ".local/bin/obsidian-vault-sync"
        script.parent.mkdir(parents=True)
        shutil.copyfile(APP.parents[2] / "home/dot_local/bin/executable_obsidian-vault-sync", script)
        script.chmod(0o700)
        env = {"HOME": folder, "PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1",
               "GIT_CONFIG_GLOBAL": os.devnull, "GIT_ALLOW_PROTOCOL": "file", "LANG": "C.UTF-8"}

        def run(*args):
            return subprocess.run(args, cwd=vault, env=env, check=True, capture_output=True,
                                  text=True, timeout=15).stdout.strip()

        def git(*args):
            return run("git", *args)

        def count():
            return int(git("-C", remote, "rev-list", "--count", "main"))

        git("init", "--bare", "-b", "main", remote)
        git("init", "-b", "fixture")
        git("config", "user.name", "テスト")
        git("config", "user.email", "test@example.invalid")
        message = home / "message"
        message.write_text("同期確認用の空リポジトリを初期化\n", encoding="utf-8")
        git("commit", "--allow-empty", "-F", message)
        git("branch", "-m", "main")
        git("remote", "add", "origin", remote)
        git("push", "-u", "origin", "main")
        pending = vault / ".git/obsidian-mcp-sync.pending"
        lock = vault / ".git/obsidian-vault-sync.lock"
        path = "動作確認 [1].md"
        async with client(env) as call:
            created = await call("create", path=path, content="一回目\n")
            assert pending.is_file()
            first, due = map(int, pending.read_text().split())
            assert due - first == 30_000_000_000
            await asyncio.sleep(2)
            await call("append", path=path, version=created["version"], content="二回目")
            initial, extended = map(int, pending.read_text().split())
            assert initial == first and extended > due
            # 待機中の定期実行と失効した自動予約はコミットしない。
            run(script)
            early = subprocess.run([script, "--mcp-due"], cwd=vault, env=env, timeout=15)
            assert early.returncode == 75
            assert pending.is_file() and count() == 1 and git("rev-list", "--count", "HEAD") == "1"

        # サーバーを起動し直しても最後の保存からの期限を引き継ぐ。
        async with client(env) as call:
            while count() == 1 and time.time_ns() < extended + 15_000_000_000:
                await asyncio.sleep(0.4)
            elapsed = (time.time_ns() - extended) / 1e9 + 30
            assert 30 <= elapsed < 46 and count() == 2, elapsed
            assert git("-C", remote, "show", "main:" + path) == "一回目\n二回目"
            assert not pending.exists()
            print("自動同期を確認", round(elapsed, 1), "秒、2回の保存を1コミット", flush=True)
            await call("create", path="即時.md", content="即時反映")
            lock.mkdir()
            try:
                run(script)
                await call("sync", error=True)
                assert lock.is_dir() and pending.exists() and count() == 2
            finally:
                lock.rmdir()
            result = await call("sync")
            assert result == {"status": "pushed", "commits_pushed": 1}
            assert not pending.exists() and count() == 3
            run(script, "--mcp-due")
            assert (await call("sync"))["commits_pushed"] == 0 and count() == 3
            git("remote", "set-url", "--push", "origin", home / "unavailable.git")
            await call("create", path="再送.md", content="一度だけ")
            await call("sync", error=True)
            assert count() == 3 and git("rev-list", "--count", "HEAD") == "4"
            git("remote", "set-url", "--push", "origin", remote)
            run(script)
            assert count() == 4 and git("status", "--porcelain") == ""
            print(json.dumps({"即時同期": "成功", "同時起動": "拒否", "空コミット": "なし",
                              "送信失敗後の定期同期": "重複なし"}, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(verify())
