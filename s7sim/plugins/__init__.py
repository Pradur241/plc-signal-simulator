"""插件入口：内置插件 + 第三方 entry point。"""

from __future__ import annotations

from ..registry import load_entry_points


def load_plugins(group: str = "s7sim.plugins") -> list[str]:
    from . import builtin  # noqa: F401

    return load_entry_points(group)
