"""内置动作。新动作只需 @ACTION_REGISTRY.register("名字") 即可。"""

from __future__ import annotations

from typing import Any

from .address import ModbusArea, is_modbus_key, parse_address
from .frame import (
    apply_parsed_writes,
    build_modbus_request,
    build_s7_request,
    hex_to_bytes,
    parse_frame,
)
from .registry import ACTION_REGISTRY


def _resolve_addr(engine, addr: str) -> str:
    """校验地址已配置且可写，返回规范化地址。"""
    text = str(addr).strip()
    parse_address(text)
    if text not in {s.addr for s in engine.config.signals}:
        raise ValueError(f"{text} 不在当前信号表中")
    return text


def _check_value(addr: str, value: int) -> int:
    """位地址只接受 0/1；寄存器接受 0~65535。"""
    value = int(value)
    key, _byte, _bit = parse_address(addr)
    if is_modbus_key(key) and key[0] in (ModbusArea.HR, ModbusArea.IR):
        if not 0 <= value <= 0xFFFF:
            raise ValueError(f"{addr} 寄存器值必须在 0~65535")
    elif value not in (0, 1):
        raise ValueError(f"{addr} 位信号值只能是 0 或 1")
    return value


def _normalize_items(items: Any) -> list[dict[str, Any]]:
    """入参兼容 [{addr,value}] 与 {addr: value} 两种形态。"""
    if isinstance(items, dict):
        return [{"addr": k, "value": v} for k, v in items.items()]
    if isinstance(items, list):
        if not all(isinstance(x, dict) for x in items):
            raise ValueError("items 必须是 [{addr,value}] 对象数组或 {addr:value} 映射")
        return items
    raise ValueError("items 必须是数组或对象")


@ACTION_REGISTRY.register("pulse")
def pulse(
    engine,
    addr: str,
    count: int | None = None,
    width_ms: float | None = None,
    gap_ms: float | None = None,
) -> dict:
    cfg = engine.config.pulse
    count = int(cfg.count if count is None else count)
    width = float(cfg.width_ms if width_ms is None else width_ms) / 1000.0
    gap = float(cfg.gap_ms if gap_ms is None else gap_ms) / 1000.0
    if count <= 0 or width < 0 or gap < 0:
        raise ValueError("脉冲参数非法")
    engine.pulse_async(addr, count, width, gap)
    return {"action": "pulse", "addr": addr, "count": count, "width_ms": width * 1000}


@ACTION_REGISTRY.register("protocol_start")
def protocol_start(engine, name: str) -> dict:
    engine.start_protocol(name)
    return {"action": "protocol_start", "name": name, "protocols": engine.protocol_status()}


@ACTION_REGISTRY.register("protocol_stop")
def protocol_stop(engine, name: str) -> dict:
    engine.stop_protocol(name)
    return {"action": "protocol_stop", "name": name, "protocols": engine.protocol_status()}


@ACTION_REGISTRY.register("set")
def set_value(engine, addr: str, value: int) -> dict:
    value = int(value)
    if value not in (0, 1):
        raise ValueError("value 只能是 0 或 1")
    engine.driver.write(addr, value)
    engine.bus.publish("signal", addr=addr, value=value)
    engine.log(f"[action] {addr} = {value}")
    return {"action": "set", "addr": addr, "value": value}


@ACTION_REGISTRY.register("auto_start")
def auto_start(engine, addr: str, rule: str, **params) -> dict:
    if addr not in {s.addr for s in engine.config.signals}:
        raise ValueError(f"{addr} 不在当前信号表中，请先在配置中添加")
    task = engine.auto.start(addr, rule, params)
    return {"action": "auto_start", **task}


@ACTION_REGISTRY.register("auto_stop")
def auto_stop(engine, addr: str | None = None) -> dict:
    if addr:
        task = engine.auto.stop(addr)
        return {"action": "auto_stop", **task}
    count = engine.auto.stop_all()
    return {"action": "auto_stop", "all": True, "stopped": count}


@ACTION_REGISTRY.register("auto_list")
def auto_list(engine) -> dict:
    tasks = engine.auto.list()
    return {"action": "auto_list", "tasks": tasks, "count": len(tasks)}


@ACTION_REGISTRY.register("batch_set")
def batch_set(engine, items: Any, atomic: bool = False) -> dict:
    """批量写：atomic=True 时先全量校验再写；否则逐条执行并汇总失败项。"""
    entries = _normalize_items(items)
    if not entries:
        raise ValueError("items 不能为空")
    normalized: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for item in entries:
        if "addr" not in item or "value" not in item:
            errors.append({"item": item, "error": "缺少 addr 或 value"})
            continue
        try:
            addr = _resolve_addr(engine, item["addr"])
            value = _check_value(addr, item["value"])
            normalized.append({"addr": addr, "value": value})
        except Exception as exc:
            errors.append({"item": item, "error": str(exc)})
    if atomic and errors:
        raise ValueError(f"原子模式校验失败：{errors[0]['error']}（共 {len(errors)} 项错误）")
    read_value = getattr(engine.driver, "read_value", engine.driver.read)
    applied: list[dict[str, Any]] = []
    for item in normalized:
        addr, value = item["addr"], item["value"]
        try:
            engine.driver.write(addr, value)
            engine.bus.publish("signal", addr=addr, value=value)
            applied.append({"addr": addr, "value": value,
                            "current": int(read_value(addr)), "ok": True})
        except Exception as exc:
            applied.append({"addr": addr, "value": value, "ok": False, "error": str(exc)})
    failed = len(errors) + sum(1 for x in applied if not x["ok"])
    engine.log(f"[batch_set] 写入 {len(applied) - sum(1 for x in applied if not x['ok'])}/{len(entries)} 成功，失败 {failed}")
    return {"action": "batch_set", "total": len(entries), "applied": len(applied) - sum(1 for x in applied if not x["ok"]),
            "failed": failed, "atomic": bool(atomic), "results": errors + applied}


@ACTION_REGISTRY.register("batch_get")
def batch_get(engine, addrs: list[str] | None = None, protocol: str | None = None) -> dict:
    """批量读：不传 addrs 时读全部；protocol 取 s7/modbus 过滤。"""
    known = {s.addr: s for s in engine.config.signals}
    if addrs is None:
        targets = list(known)
    elif isinstance(addrs, list):
        targets = [str(a) for a in addrs]
    else:
        raise ValueError("addrs 必须是地址数组")
    read_value = getattr(engine.driver, "read_value", engine.driver.read)
    want = str(protocol).strip().lower() if protocol else None
    if want and want not in ("s7", "modbus"):
        raise ValueError("protocol 只能是 s7 或 modbus")
    values: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for addr in targets:
        try:
            key, _byte, _bit = parse_address(addr)
        except Exception as exc:
            errors.append({"addr": addr, "error": str(exc)})
            continue
        kind = "modbus" if is_modbus_key(key) else "s7"
        if want and kind != want:
            continue
        if addr not in known:
            errors.append({"addr": addr, "error": "地址不在当前信号表中"})
            continue
        try:
            values.append({"addr": addr, "name": known[addr].name,
                           "value": int(read_value(addr)), "protocol": kind})
        except Exception as exc:
            errors.append({"addr": addr, "error": str(exc)})
    return {"action": "batch_get", "total": len(values), "values": values,
            "errors": errors}


@ACTION_REGISTRY.register("frame_parse")
def frame_parse(engine, hex: str, apply: bool = False) -> dict:
    """解析 Hex 报文；apply=True 时把写操作回灌到模拟器。"""
    parsed = parse_frame(hex)
    result: dict[str, Any] = {"action": "frame_parse", "parsed": parsed}
    if apply:
        result["apply"] = apply_parsed_writes(engine, parsed)
    return result


@ACTION_REGISTRY.register("frame_build")
def frame_build(engine, protocol: str, func: int, unit_id: int = 1,
                address: int = 0, value: int | None = None, count: int = 1,
                pdu_ref: int = 1) -> dict:
    """构造测试报文；protocol=modbus 走 MBAP 帧，protocol=s7 走标准 ANY 指针帧。"""
    kind = str(protocol).strip().lower()
    if kind == "modbus":
        data = build_modbus_request(int(unit_id), int(func), int(address),
                                    value=value, count=int(count))
    elif kind == "s7":
        # S7 用 func 区分读(0x04)/写(0x05)，address 按 DB 号传（普通区填 0）
        area_map = {0x81: "I", 0x82: "Q", 0x83: "M", 0x84: "DB"}
        letter = area_map.get(int(func))
        if letter is None:
            raise ValueError("S7 构造时 func 用区域码 0x81(I)/0x82(Q)/0x83(M)/0x84(DB)")
        data = build_s7_request(letter, int(address), 0, 0, size=int(count),
                                values=bytes([int(value)]) if value is not None else None,
                                pdu_ref=int(pdu_ref))
    else:
        raise ValueError("protocol 只能是 modbus 或 s7")
    return {"action": "frame_build", "protocol": kind,
            "hex": " ".join(f"{b:02X}" for b in data), "length": len(data)}


# ---------- 客户端调试（主动连真实 PLC） ----------

@ACTION_REGISTRY.register("probe_connect")
def probe_connect(engine, protocol: str, host: str, port: int | None = None,
                  rack: int = 0, slot: int = 1, unit_id: int = 1,
                  timeout_ms: int = 3000) -> dict:
    """连接真实 PLC，返回会话。S7 用 rack/slot；Modbus 用 unit_id。"""
    session = engine.probe.connect(protocol, host, port, rack, slot, unit_id, timeout_ms)
    engine.log(f"[probe] 已连接 {protocol} {host}:{session['port']} → {session['id']}")
    return {"action": "probe_connect", **session}


@ACTION_REGISTRY.register("probe_disconnect")
def probe_disconnect(engine, session_id: str | None = None) -> dict:
    """断开指定会话；不传 session_id 则断开全部。"""
    result = engine.probe.disconnect(session_id)
    engine.log(f"[probe] 已断开 {result['count']} 个会话")
    return result


@ACTION_REGISTRY.register("probe_read")
def probe_read(engine, session_id: str, addr: str, count: int = 1) -> dict:
    """从真实 PLC 读信号；位地址返回 0/1，字节段返回整数列表。"""
    return engine.probe.read(session_id, addr, count)


@ACTION_REGISTRY.register("probe_write")
def probe_write(engine, session_id: str, addr: str, value: int) -> dict:
    """向真实 PLC 写信号。DI/IR 只读区会被拒绝。"""
    return engine.probe.write(session_id, addr, value)


@ACTION_REGISTRY.register("probe_list")
def probe_list(engine) -> dict:
    """列出所有客户端会话。"""
    sessions = engine.probe.list()
    return {"action": "probe_list", "sessions": sessions, "count": len(sessions)}


@ACTION_REGISTRY.register("probe_frames")
def probe_frames(engine, session_id: str) -> dict:
    """查看会话最近 50 条收发记录。"""
    return engine.probe.frames(session_id)
