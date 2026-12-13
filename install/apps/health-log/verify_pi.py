"""既存SSH alias経由で、一時フォルダだけを使いPi上のテストを実行する。"""
import base64
import io
from pathlib import Path
import subprocess
import sys
import zipfile

FILES = (
    "dashboard.py", "google_calories.py", "google_enroll.py", "google_once.py",
    "google_sleep.py", "google_steps.py", "google_sync.py", "health_scopes.py",
    "server.py", "sync_credentials.py", "sync_credentials_exec.py", "sync_dashboard.py",
    "sync_state.py", "test_dashboard.py", "test_google_calories.py", "test_google_enroll.py",
    "test_google_once.py", "test_google_sleep.py", "test_google_steps.py", "test_google_sync.py",
    "test_installer.py", "test_server.py", "test_sync_credentials_production.py", "test_sync_state_sleep.py",
)


if __name__ == "__main__":
    archive = io.BytesIO()
    apps = Path(__file__).resolve().parent.parent
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as package:
        paths = [f"health-log/{name}" for name in FILES]
        for path in [*paths, "health-steps-sync.sh", "obsidian-mcp/health.py"]:
            package.write(apps / path, f"install/apps/{path}")
    encoded = base64.b64encode(archive.getvalue()).decode("ascii")
    remote = f'''import base64, io, os, pathlib, subprocess, sys, tempfile, zipfile
print("Pi の Python", sys.version.split()[0], flush=True)
with tempfile.TemporaryDirectory(prefix="health-log-test-") as folder:
    os.environ["HOME"] = folder
    with zipfile.ZipFile(io.BytesIO(base64.b64decode({encoded!r}))) as package:
        package.extractall(folder)
    apps = pathlib.Path(folder) / "install/apps"
    subprocess.run(["bash", "-n", apps / "health-steps-sync.sh"], check=True)
    result = subprocess.run([sys.executable, "-m", "unittest"], cwd=apps / "health-log")
sys.exit(result.returncode)
'''
    result = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "raspi4", "python3 -"], input=remote.encode("utf-8"))
    sys.exit(result.returncode)
