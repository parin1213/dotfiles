"""同期した台帳から健康ダッシュボードを生成し、Gitに記録する。"""
import argparse
import subprocess
from pathlib import Path

from dashboard import CHART_PATHS, DASHBOARD_PATH, generate


def sync_dashboard(vault, *, merge=False):
    def git(*args, check=True):
        return subprocess.run(["git", "-C", vault, *args], check=check, stdout=subprocess.PIPE)

    outputs = (DASHBOARD_PATH, *CHART_PATHS.values())
    if merge:
        git("rev-parse", "--verify", "MERGE_HEAD")
        unmerged = git("diff", "--name-only", "--diff-filter=U", "-z").stdout
        conflicts = set(unmerged.split(b"\0")[:-1])
        if not conflicts or not conflicts.issubset(path.encode("utf-8") for path in outputs):
            return False
        # 上流の生成日時は、合流した記録の表示内容が同じときに引き継ぐ。
        git("restore", "--source=MERGE_HEAD", "--staged", "--worktree", "--",
            *(path.decode("utf-8") for path in sorted(conflicts)))

    generate(vault)
    git("add", "--", *outputs)
    if merge:
        git("commit", "--no-edit")
    else:
        diff = git("diff", "--cached", "--quiet", "--", *outputs, check=False)
        if diff.returncode == 1:
            git("commit", "--only", "-m", "docs: 健康グラフを記録から更新", "--", *outputs)
        else:
            diff.check_returncode()
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vault", type=Path, required=True)
    parser.add_argument("--merge", action="store_true", help="生成物だけの競合を解決してマージする")
    args = parser.parse_args()
    raise SystemExit(0 if sync_dashboard(args.vault, merge=args.merge) else 1)
