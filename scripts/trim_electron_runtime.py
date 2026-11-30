"""裁剪 Electron 运行时，降低 Gitee Release 附件体积。

用法：
    python scripts/trim_electron_runtime.py [win-unpacked 目录]

默认目录：dist-electron/win-unpacked

动作（均为移动，不删除，便于回退）：
- locales 仅保留 zh-CN.pak / en-US.pak，其余移到 _locales-backup/
- 移出非必需的 Chromium 组件到 _runtime-backup/：
  dxcompiler.dll、d3dcompiler_47.dll、vk_swiftshader.dll、
  vulkan-1.dll、ffmpeg.dll、LICENSES.chromium.html

裁剪后需用 --prepackaged 重新生成安装包，参见 docs/打包发布.md。
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

KEEP_LOCALES = {"zh-CN.pak", "en-US.pak"}
RUNTIME_EXTRAS = (
    "dxcompiler.dll",
    "d3dcompiler_47.dll",
    "vk_swiftshader.dll",
    "vulkan-1.dll",
    "ffmpeg.dll",
    "LICENSES.chromium.html",
)


def move_to(src: Path, backup_dir: Path) -> bool:
    """移动单个文件到备份目录；已不存在则跳过。"""
    if not src.exists():
        return False
    backup_dir.mkdir(parents=True, exist_ok=True)
    target = backup_dir / src.name
    if target.exists():
        return False
    shutil.move(str(src), str(target))
    print(f"[trim] {src.name} -> {backup_dir.name}/")
    return True


def main(root: Path) -> None:
    if not root.is_dir():
        raise SystemExit(f"目录不存在: {root}")

    locales = root / "locales"
    if locales.is_dir():
        for pak in sorted(locales.glob("*.pak")):
            if pak.name not in KEEP_LOCALES:
                move_to(pak, root.parent / "_locales-backup")

    extras = root.parent / "_runtime-backup"
    for name in RUNTIME_EXTRAS:
        move_to(root / name, extras)

    print(f"[trim] 完成，当前体积: {dir_size(root) / 1024 / 1024:.1f} MiB")


def dir_size(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("dist-electron/win-unpacked")
    main(target.resolve())
