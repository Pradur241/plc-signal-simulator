"""插件注册表：驱动、动作、HTTP 路由统一走这里。"""

from __future__ import annotations

import importlib.metadata
import threading
from dataclasses import dataclass
from typing import Any, Callable


class Registry:
    def __init__(self, kind: str) -> None:
        self.kind = kind
        self._items: dict[str, Any] = {}
        self._lock = threading.RLock()

    def register(self, name: str, item: Any | None = None):
        def decorator(obj: Any) -> Any:
            with self._lock:
                self._items[name] = obj
            return obj

        if item is not None:
            return decorator(item)
        return decorator

    def get(self, name: str) -> Any:
        with self._lock:
            if name not in self._items:
                raise KeyError(f"未注册的{self.kind}: {name}")
            return self._items[name]

    def names(self) -> list[str]:
        with self._lock:
            return sorted(self._items)

    def all(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._items)


@dataclass(frozen=True)
class Route:
    method: str
    path: str
    handler: Callable[..., None]


DRIVER_REGISTRY = Registry("驱动")
ACTION_REGISTRY = Registry("动作")
ROUTE_REGISTRY = Registry("路由")


def load_entry_points(group: str = "s7sim.plugins") -> list[str]:
    """加载第三方包声明的插件，返回已加载的入口点名称。"""
    loaded = []
    try:
        entries = importlib.metadata.entry_points(group=group)
    except TypeError:  # Python 3.9 兼容
        entries = importlib.metadata.entry_points().get(group, [])
    for entry in entries:
        try:
            entry.load()
            loaded.append(entry.name)
        except Exception:
            continue
    return loaded
