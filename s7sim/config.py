"""配置模型：版本化 JSON，兼容旧版扁平信号表。"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .address import parse_address


@dataclass
class ServerConfig:
    port: int = 102
    bind_ip: str = "0.0.0.0"
    area_size: int = 4096
    http_enabled: bool = True
    http_host: str = "127.0.0.1"
    http_port: int = 8080
    modbus_port: int = 5020
    modbus_unit_id: int = 1
    opc_port: int = 4840
    opc_namespace: str = "http://signalforge.local/opcua"


@dataclass
class PulseConfig:
    width_ms: float = 600
    gap_ms: float = 50
    count: int = 1


@dataclass
class SignalDef:
    addr: str
    name: str = ""
    value: int = 0


@dataclass
class AppConfig:
    version: int = 1
    driver: str = "snap7"
    server: ServerConfig = field(default_factory=ServerConfig)
    pulse: PulseConfig = field(default_factory=PulseConfig)
    signals: list[SignalDef] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AppConfig":
        if not isinstance(data, dict):
            raise ValueError("配置必须是 JSON 对象")

        server_raw = data.get("server") or {}
        pulse_raw = data.get("pulse") or {}
        server = ServerConfig(
            port=int(server_raw.get("port", 102)),
            bind_ip=str(server_raw.get("bind_ip", "0.0.0.0")),
            area_size=int(server_raw.get("area_size", 4096)),
            http_enabled=bool(server_raw.get("http_enabled", True)),
            http_host=str(server_raw.get("http_host", "127.0.0.1")),
            http_port=int(server_raw.get("http_port", 8080)),
            modbus_port=int(server_raw.get("modbus_port", 5020)),
            modbus_unit_id=int(server_raw.get("modbus_unit_id", 1)),
            opc_port=int(server_raw.get("opc_port", 4840)),
            opc_namespace=str(server_raw.get("opc_namespace", "http://signalforge.local/opcua")),
        )
        pulse = PulseConfig(
            width_ms=float(pulse_raw.get("width_ms", 600)),
            gap_ms=float(pulse_raw.get("gap_ms", 50)),
            count=int(pulse_raw.get("count", 1)),
        )
        # http_port=0 表示由系统分配随机端口（Electron 桌面壳 / --web-port 0 场景），合法
        if server.port <= 0 or server.area_size <= 0 or server.http_port < 0:
            raise ValueError("端口和区域大小必须大于 0")
        if server.modbus_port <= 0:
            raise ValueError("modbus_port 必须大于 0")
        if server.opc_port <= 0:
            raise ValueError("opc_port 必须大于 0")
        if not server.opc_namespace.strip():
            raise ValueError("opc_namespace 不能为空")
        if not 1 <= server.modbus_unit_id <= 247:
            raise ValueError("modbus_unit_id 必须在 1~247 之间")
        if pulse.width_ms < 0 or pulse.gap_ms < 0 or pulse.count <= 0:
            raise ValueError("脉冲参数非法")

        driver = str(data.get("driver", "snap7")).strip().lower()
        if not driver:
            raise ValueError("driver 不能为空")

        if "signals" in data:
            raw_signals = data["signals"]
            if isinstance(raw_signals, dict):
                items = [
                    {"addr": addr, "value": value} for addr, value in raw_signals.items()
                ]
            elif isinstance(raw_signals, list):
                items = raw_signals
            else:
                raise ValueError("signals 必须是数组或地址到初始值的映射")
            signals = []
            seen = set()
            for item in items:
                if not isinstance(item, dict) or "addr" not in item:
                    raise ValueError("每个信号必须有 addr")
                addr = str(item["addr"]).strip()
                parse_address(addr)
                if addr in seen:
                    raise ValueError(f"重复地址: {addr}")
                seen.add(addr)
                value = int(item.get("value", 0))
                if value not in (0, 1):
                    raise ValueError(f"{addr} 初始值只能是 0 或 1")
                signals.append(SignalDef(addr, str(item.get("name", addr)), value))
        else:
            signals = []
            for addr, value in data.items():
                if addr in {"server", "pulse", "version", "driver"}:
                    continue
                addr = str(addr).strip()
                parse_address(addr)
                value = int(value)
                if value not in (0, 1):
                    raise ValueError(f"{addr} 初始值只能是 0 或 1")
                signals.append(SignalDef(addr, addr, value))
        if not signals:
            raise ValueError("至少配置一个信号")
        return cls(
            version=int(data.get("version", 1)),
            driver=driver,
            server=server,
            pulse=pulse,
            signals=signals,
        )

    @classmethod
    def from_file(cls, path: str | Path) -> "AppConfig":
        with Path(path).open(encoding="utf-8") as f:
            return cls.from_dict(json.load(f))

    @classmethod
    def default(cls) -> "AppConfig":
        return cls(
            signals=[
                SignalDef("I0.1", "input-1", 0),
                SignalDef("DB200.DBX1082.0", "signal-1", 0),
            ]
        )
