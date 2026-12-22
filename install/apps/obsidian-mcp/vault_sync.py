"""MCPから保存した変更をまとめ、定期同期と同じコマンドで送る。"""

import logging
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Lock, Timer
import time


QUIET_SECONDS = 30
MAX_SECONDS = 180
NS = 1_000_000_000
BUSY = 75
LOG = logging.getLogger(__name__)


class VaultSync:
    @classmethod
    def for_vault(cls, root):
        # 同期スクリプトの対象は固定。テスト用・別のVaultから本番を同期させない。
        home = Path.home()
        command = home / ".local/bin/obsidian-vault-sync"
        git = root / ".git"
        if (sys.platform != "linux" or root != (home / "obsidian-vault").resolve()
                or not git.is_dir() or git.is_symlink() or not os.access(command, os.X_OK)):
            return None
        return cls(git, command)

    def __init__(self, git, command):
        self.command = command
        self.pending = git / "obsidian-mcp-sync.pending"
        self.lock = Lock()
        self.timer = None
        self._arm()

    def _read(self):
        try:
            first, due = map(int, self.pending.read_text(encoding="ascii").split())
            if 0 < first <= due <= first + MAX_SECONDS * NS:
                return first, due
        except FileNotFoundError:
            pass
        except (ValueError, OSError):
            LOG.warning("同期予約を読めません。次の定期同期で回収します")
        return None

    def saved(self):
        """書き込みと同じ同期ロックの内側で、公開済みの変更にだけ予約を残す。"""
        now = time.time_ns()
        previous = self._read()
        first = min(previous[0], now) if previous else now
        due = min(now + QUIET_SECONDS * NS, first + MAX_SECONDS * NS)
        try:
            fd, name = tempfile.mkstemp(dir=self.pending.parent, prefix=".mcp-sync-")
            temp = Path(name)
            try:
                with os.fdopen(fd, "w", encoding="ascii") as handle:
                    handle.write(f"{first} {due}\n")
                temp.replace(self.pending)
            finally:
                temp.unlink(missing_ok=True)
            self._arm()
        except (OSError, RuntimeError):
            # 保存自体は成功している。書き込みを再試行させない。
            LOG.error("保存済みの変更を予約できません。次の定期同期で回収します")

    def _arm(self, delay=0):
        with self.lock:
            state = self._read()
            if self.timer:
                self.timer.cancel()
            if state:
                remaining = (state[1] - time.time_ns()) / NS
                self.timer = Timer(max(delay, remaining), self._automatic)
                self.timer.daemon = True
                self.timer.start()

    def _run(self, mode):
        # systemdの定期同期と同様に対話を止め、子プロセスを含めて時間を制限する。
        return subprocess.run(
            ["/usr/bin/timeout", "-k", "10", "120", self.command, mode],
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )

    def _automatic(self):
        if not self.pending.exists():
            return
        try:
            result = self._run("--mcp-due")
            if result.returncode == BUSY:
                self._arm(delay=1)
                return
            if result.returncode == 0:
                return
        except OSError:
            pass
        LOG.error("MCPの自動同期に失敗しました。次の定期同期で再試行します")

    def now(self):
        try:
            result = self._run("--mcp-now")
        except OSError:
            raise ValueError("同期コマンドを起動できません") from None
        if result.returncode == BUSY:
            raise ValueError("保存または同期の処理中です。少し待ってからsyncを再実行してください")
        receipt = result.stdout.rstrip().rpartition(b"\n")[2]
        count = receipt.removeprefix(b"mcp-pushed=")
        if result.returncode or not receipt.startswith(b"mcp-pushed=") or not count.isdigit():
            raise ValueError("同期完了を確認できません。保存を繰り返さず、同期ログを確認してください")
        return {"status": "pushed" if int(count) else "up_to_date", "commits_pushed": int(count)}
