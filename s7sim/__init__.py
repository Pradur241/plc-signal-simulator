"""S7 信号模拟器：跨平台、可扩展的假 PLC 调试工具。"""

__version__ = "0.2.0"

from .config import AppConfig
from .engine import S7Engine
from .events import EventBus
from .registry import ACTION_REGISTRY, DRIVER_REGISTRY, ROUTE_REGISTRY, Route

__all__ = [
    "AppConfig",
    "S7Engine",
    "EventBus",
    "ACTION_REGISTRY",
    "DRIVER_REGISTRY",
    "ROUTE_REGISTRY",
    "Route",
]
