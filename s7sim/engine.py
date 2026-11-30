"""引擎：配置 + 驱动 + 事件总线 + 动作执行。"""

from __future__ import annotations

import threading
import time
from typing import Any

from . import actions  # noqa: F401  触发内置动作注册
from .address import parse_address
from .auto import AutoManager
from .config import AppConfig
from .events import EventBus
from .opcua import HAS_ASYNCUA
from .probe import ProbeManager
from .registry import ACTION_REGISTRY, DRIVER_REGISTRY


class S7Engine:
    def __init__(
        self,
        config: AppConfig | None = None,
        driver_name: str | None = None,
        bus: EventBus | None = None,
    ):
        self.config = config or AppConfig.default()
        if driver_name:
            self.config.driver = driver_name
        self.driver_name = self.config.driver
        self.bus = bus or EventBus()
        self.running = False
        self.driver = self._new_driver()
        self.auto = AutoManager(self.driver, self.bus.publish, self.log)
        # 客户端调试会话独立管理：连的是外部真实 PLC，不随本工具服务端配置重建/启停而清理。
        self.probe = ProbeManager()

    def _new_driver(self):
        factory = DRIVER_REGISTRY.get(self.driver_name)
        driver = factory(self.config.server, self.log)
        for signal in self.config.signals:
            driver.add_signal(signal.addr, signal.value)
        return driver

    def log(self, msg: str) -> None:
        self.bus.publish("log", text=msg)

    def protocol_status(self) -> dict[str, dict[str, bool]]:
        """每个协议是否可用/在运行；单驱动模式下另一协议不可用。"""
        impl = getattr(self.driver, "protocol_status", None)
        if callable(impl):
            return impl()
        name = str(self.driver_name).lower()
        opc = HAS_ASYNCUA and name in ("opcua", "opc")
        return {
            "s7": {"available": name in ("snap7", "s7"), "running": name in ("snap7", "s7") and self.running},
            "modbus": {"available": name == "modbus", "running": name == "modbus" and self.running},
            "opc": {"available": opc, "running": opc and bool(getattr(self.driver, "started", False))},
        }

    def start_protocol(self, name: str) -> None:
        """启动单个协议（其它协议不受影响）。"""
        impl = getattr(self.driver, "start_protocol", None)
        if callable(impl):
            impl(name)
        else:
            key = str(name).strip().lower()
            if key not in (self.driver_name,):
                raise ValueError(f"当前驱动 {self.driver_name} 无法启动协议 {name}")
            self.driver.start()
        self.running = any(p["running"] for p in self.protocol_status().values())
        self.bus.publish("state", running=self.running, protocols=self.protocol_status())

    def stop_protocol(self, name: str) -> None:
        """停止单个协议（其它协议不受影响）。"""
        impl = getattr(self.driver, "stop_protocol", None)
        if callable(impl):
            impl(name)
        else:
            key = str(name).strip().lower()
            if key not in (self.driver_name,):
                raise ValueError(f"当前驱动 {self.driver_name} 无法停止协议 {name}")
            self.driver.stop()
        self.running = any(p["running"] for p in self.protocol_status().values())
        self.bus.publish("state", running=self.running, protocols=self.protocol_status())

    def start(self) -> None:
        """启动全部可用协议（兼容旧 API）。"""
        for name, state in list(self.protocol_status().items()):
            if state.get("available") and not state.get("running"):
                self.start_protocol(name)

    def stop(self) -> None:
        """停止全部协议（兼容旧 API）。自动规则随协议停止一并清理。"""
        for name, state in list(self.protocol_status().items()):
            if state.get("running"):
                self.stop_protocol(name)
        if self.auto.has_active():
            self.auto.stop_all()
            self.log("[auto] 协议已全部停止，自动规则已清理")

    def apply_config(self, data: AppConfig | dict[str, Any]) -> None:
        cfg = data if isinstance(data, AppConfig) else AppConfig.from_dict(data)
        was = {k: v["running"] for k, v in self.protocol_status().items()}
        if any(was.values()):
            self.driver.stop()
        # driver 即将重建，旧任务持有的写入引用会失效，必须先停
        if self.auto.has_active():
            self.auto.stop_all()
            self.log("[auto] 配置变更，自动规则已清理")
        self.config = cfg
        self.driver_name = cfg.driver
        self.driver = self._new_driver()
        self.auto.rebind(self.driver)
        for name, running in was.items():
            if running and self.protocol_status().get(name, {}).get("available"):
                impl = getattr(self.driver, "start_protocol", None)
                if callable(impl):
                    impl(name)
                else:
                    self.driver.start()
        self.running = any(p["running"] for p in self.protocol_status().values())
        if self.running:
            self.bus.publish("state", running=True, protocols=self.protocol_status())
        self.log(f"[engine] 配置已应用，共 {len(cfg.signals)} 个信号")

    def pulse_async(self, addr: str, count: int, width: float, gap: float) -> None:
        parse_address(addr)
        threading.Thread(
            target=self._pulse, args=(addr, count, width, gap), daemon=True
        ).start()

    def _pulse(self, addr: str, count: int, width: float, gap: float) -> None:
        for i in range(count):
            self.driver.write(addr, 1)
            self.bus.publish("signal", addr=addr, value=1)
            time.sleep(width)
            self.driver.write(addr, 0)
            self.bus.publish("signal", addr=addr, value=0)
            if i + 1 < count:
                time.sleep(gap)
        self.log(f"[pulse] {addr} 0->1->0 ×{count}, width={width:.3f}s")

    def execute(self, action: str, **params: Any) -> dict:
        handler = ACTION_REGISTRY.get(action)
        return handler(self, **params)

    def status(self) -> dict[str, Any]:
        signals = []
        read_value = getattr(self.driver, "read_value", self.driver.read)
        for signal in self.config.signals:
            try:
                current = int(read_value(signal.addr))
            except Exception:
                current = 0
            signals.append(
                {
                    "addr": signal.addr,
                    "name": signal.name,
                    "value": signal.value,
                    "current": current,
                }
            )
        driver_info = getattr(self.driver, "describe", lambda: {"name": self.driver_name})()
        return {
            "running": self.running,
            "protocols": self.protocol_status(),
            "version": self.config.version,
            "config": self.config.to_dict(),
            "signals": signals,
            "driver": driver_info,
            "actions": ACTION_REGISTRY.names(),
            "auto_tasks": self.auto.list(),
            "probe_sessions": self.probe.list(),
        }
