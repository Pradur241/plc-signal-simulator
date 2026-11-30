"""Signal Forge：跨平台、可扩展的 PLC 信号模拟器（S7 / Modbus TCP / OPC UA）。"""

__version__ = "0.3.0"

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
