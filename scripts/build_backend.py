"""把 Signal Forge 后端冻结成独立目录，供 Electron 作为 extraResources 打包。

用法：
    python scripts/build_backend.py [--clean]

产物：dist/signal-forge-backend/（Windows 为 signal-forge-backend.exe，其余为 signal-forge-backend）
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BINARY = "signal-forge-backend"
DIST = ROOT / "dist" / BINARY


def run(cmd: list[str]) -> None:
    print("[build]", " ".join(str(c) for c in cmd), flush=True)
    subprocess.run([str(c) for c in cmd], cwd=ROOT, check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="冻结 Signal Forge 后端")
    parser.add_argument("--clean", action="store_true", help="清理旧的构建产物")
    args = parser.parse_args()

    if args.clean:
        for target in (DIST, ROOT / ".build"):
            if target.exists():
                shutil.rmtree(target)

    pyinstaller = shutil.which("pyinstaller")
    cmd = [pyinstaller] if pyinstaller else [sys.executable, "-m", "PyInstaller"]
    cmd += [
        "--noconfirm",
        "--clean",
        "--onedir",
        "--name",
        BINARY,
        "--paths",
        str(ROOT),
        "--paths",
        str(ROOT / "vendor"),
        "--collect-data",
        "s7sim",
        "--distpath",
        str(ROOT / "dist"),
        "--workpath",
        str(ROOT / ".build"),
        "--specpath",
        str(ROOT / ".build"),
        str(ROOT / "scripts" / "backend_entry.py"),
    ]
    run(cmd)

    exe = DIST / (f"{BINARY}.exe" if sys.platform == "win32" else BINARY)
    if not exe.exists():
        raise SystemExit(f"构建失败：未生成 {exe}")
    print(f"[build] 后端目录: {DIST}")
    print("[build] 下一步: cd electron && npm install && npm run dist")


if __name__ == "__main__":
    main()
