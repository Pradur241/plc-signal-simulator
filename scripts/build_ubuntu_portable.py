"""组装 Ubuntu 免安装版（linux-unpacked 目录）。

用途：在无法运行 electron-builder 交叉打包的环境下，用已有的 Electron Linux
运行时（dist-ubuntu-probe/linux-unpacked）手工组装可运行的免安装目录。
Linux 后端不依赖 PyInstaller，改由 Electron 调用系统 python3 启动随包源码。

用法：
    python scripts/build_ubuntu_portable.py [--runtime DIR] [--out DIR]
"""

from __future__ import annotations

import argparse
import json
import shutil
import stat
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ELECTRON = ROOT / "electron"
DEFAULT_RUNTIME = ROOT / "dist-ubuntu-probe" / "linux-unpacked"
DEFAULT_OUT = ROOT / "dist-ubuntu-portable" / "linux-unpacked"
APP_NAME = "signal-forge"
PRODUCT_NAME = "Signal Forge"


def run(cmd: list[str]) -> None:
    print("[build]", " ".join(str(c) for c in cmd), flush=True)
    subprocess.run([str(c) for c in cmd], cwd=ELECTRON, check=True)


def copy_tree(src: Path, dst: Path, exclude_pycache: bool = False) -> None:
    """增量覆盖：不做整目录删除，规避沙箱批量删除保护。"""
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc") if exclude_pycache else None
    if dst.exists():
        shutil.copytree(src, dst, ignore=ignore, dirs_exist_ok=True)
    else:
        shutil.copytree(src, dst, ignore=ignore)


def main() -> None:
    parser = argparse.ArgumentParser(description="组装 Ubuntu 免安装版")
    parser.add_argument("--runtime", type=Path, default=DEFAULT_RUNTIME, help="Electron Linux 运行时目录")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="输出 linux-unpacked 目录")
    parser.add_argument("--no-archive", action="store_true", help="只生成目录，不打 tar.gz")
    args = parser.parse_args()
    no_archive = args.no_archive

    runtime = args.runtime.resolve()
    out = args.out.resolve()
    if not (runtime / "electron").exists():
        raise SystemExit(f"运行时不完整：{runtime}/electron 不存在")

    # 目录已存在时直接复用：只覆盖需要改动的少量文件，避免整目录删除。
    # 沙箱对批量删除有保护，整目录 rmtree 会失败。
    out.parent.mkdir(parents=True, exist_ok=True)
    if not (out / APP_NAME).exists() and not (out / "electron").exists():
        shutil.copytree(runtime, out)

    resources = out / "resources"
    resources.mkdir(exist_ok=True)

    # 1. 用 asar 打包 Electron 主进程代码。
    # asar pack 只接受目录，先复制主进程文件到临时目录，避免把 node_modules 打进去。
    staging = ROOT / ".build" / "ubuntu-app-staging"
    staging.mkdir(parents=True, exist_ok=True)
    for name in ("package.json", "main.js", "preload.js", "loading.html"):
        shutil.copy2(ELECTRON / name, staging / name)
    app_asar = resources / "app.asar"
    run(["node", "node_modules/@electron/asar/bin/asar.js", "pack", str(staging), str(app_asar)])

    # 2. 注入配置与 Python 源码（Linux 走系统 python3，不依赖冻结后端）
    config_dir = resources / "config"
    config_dir.mkdir(exist_ok=True)
    shutil.copy2(ROOT / "bin" / "signals.gui.json", config_dir / "signals.gui.json")

    src_dir = resources / "src"
    src_dir.mkdir(exist_ok=True)
    copy_tree(ROOT / "s7sim", src_dir / "s7sim", exclude_pycache=True)
    copy_tree(ROOT / "vendor", src_dir / "vendor", exclude_pycache=True)

    # 3. 运行时自带的 default_app.asar 保留即可：
    # Electron 检测到 resources/app.asar 后会优先加载它，default_app.asar 不再被使用。
    # 此处不做删除/改名，规避沙箱文件保护与文件占用。

    # 4. 重命名可执行文件并补可执行位（Linux 上 copytree 会保留，显式设置更稳妥）
    electron_bin = out / "electron"
    app_bin = out / APP_NAME
    if electron_bin.exists() and not app_bin.exists():
        electron_bin.rename(app_bin)
    for name in (APP_NAME, "chrome-sandbox", "chrome_crashpad_handler"):
        p = out / name
        if p.exists():
            p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    # 5. 写构建清单，便于核对内容
    version = json.loads((ELECTRON / "package.json").read_text(encoding="utf-8"))["version"]
    manifest = {
        "product": PRODUCT_NAME,
        "version": version,
        "platform": "linux-x64",
        "backend": "system-python3",
        "python_requires": ">=3.10",
        "notes": "首次启动若端口 102 绑定失败，会自动降级到 1102（非 root 用户）。",
    }
    (out / "BUILD_INFO.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    # 把使用说明复制进包（源文件在 dist-ubuntu-portable 根目录，构建时保留）
    readme_src = out.parent / "README-UBUNTU.md"
    if readme_src.exists():
        shutil.copy2(readme_src, out / "README-UBUNTU.md")

    print(f"[build] Ubuntu 免安装目录: {out}")
    print(f"[build] 启动方式: cd {out.parent} && ./{out.name}/{APP_NAME}")

    # 6. 打 tar.gz（显式设置 Linux 可执行位，Windows 上 copytree 不保留）
    if not no_archive:
        archive = out.parent / f"SignalForge-{version}-ubuntu-x64.tar.gz"
        print(f"[build] 打包: {archive}", flush=True)
        with tarfile.open(archive, "w:gz") as tf:
            tf.add(out, arcname=out.name, filter=_tar_filter)
        print(f"[build] 完成: {archive}")


def _tar_filter(info: tarfile.TarInfo):
    """给可执行文件补 Linux 可执行位。"""
    name = info.name.replace("\\", "/")
    if name.endswith(f"/{APP_NAME}") or name.endswith("/chrome-sandbox") \
            or name.endswith("/chrome_crashpad_handler"):
        info.mode = info.mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
    return info


if __name__ == "__main__":
    main()
