"""内置动作。新动作只需 @ACTION_REGISTRY.register("名字") 即可。"""

from __future__ import annotations

from .registry import ACTION_REGISTRY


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
