"""自动变化规则：按周期更新信号值，用于持续变化的模拟数据。

规则：
- toggle  : 0↔1 方波翻转，所有地址可用（位与寄存器均可）
- counter : start→stop 递增循环，仅 Modbus 保持/输入寄存器（HR/IR）
- random  : [min,max] 范围随机整数，仅 Modbus 保持/输入寄存器（HR/IR）

生命周期：apply_config / engine.stop 时自动停止全部任务（避免 driver 重建后引用失效）。
"""

from __future__ import annotations

import random
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from .address import ModbusArea, is_modbus_key, parse_address

REGISTER_AREAS = (ModbusArea.HR, ModbusArea.IR)
MAX_REG_VALUE = 65535
MIN_INTERVAL_MS = 20


@dataclass
class AutoTask:
    addr: str
    rule: str
    params: dict[str, Any]
    started_at: float = field(default_factory=time.time)
    ticks: int = 0
    last_value: int = 0
    error: str = ""
    stop_evt: threading.Event = field(default_factory=threading.Event)
    thread: threading.Thread | None = field(default=None, repr=False)

    def snapshot(self) -> dict[str, Any]:
        return {
            "addr": self.addr,
            "rule": self.rule,
            "params": dict(self.params),
            "running": not self.stop_evt.is_set(),
            "ticks": self.ticks,
            "last_value": self.last_value,
            "started_at": self.started_at,
            "error": self.error,
        }


class AutoManager:
    """管理自动变化任务的生命周期。不直接依赖 S7Engine 类型，便于测试。"""

    def __init__(self, driver, publish, log):
        self._driver = driver
        self._publish = publish
        self._log = log
        self._tasks: dict[str, AutoTask] = {}
        self._lock = threading.RLock()

    def rebind(self, driver) -> None:
        """driver 重建后重新绑定写入目标（调用前须已 stop_all）。"""
        with self._lock:
            self._driver = driver

    def start(self, addr: str, rule: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        rule = str(rule).strip().lower()
        if rule not in ("toggle", "counter", "random"):
            raise ValueError(f"未知规则 {rule!r}，可选 toggle / counter / random")
        key, _, _ = parse_address(addr)
        is_register = is_modbus_key(key) and key[0] in REGISTER_AREAS
        if rule in ("counter", "random") and not is_register:
            raise ValueError(f"{rule} 规则仅支持 Modbus 寄存器地址（HR/IR），{addr} 不是寄存器")
        normalized = self._normalize_params(rule, params or {}, is_register)

        with self._lock:
            if addr in self._tasks and not self._tasks[addr].stop_evt.is_set():
                raise ValueError(f"{addr} 已有运行中的自动规则，请先停止")
            task = AutoTask(addr=addr, rule=rule, params=normalized)
            thread = threading.Thread(
                target=self._run, args=(task,), daemon=True,
                name=f"auto-{addr}-{rule}",
            )
            task.thread = thread
            self._tasks[addr] = task
            thread.start()
        self._log(f"[auto] {addr} {rule} 已启动 interval={normalized['interval_ms']}ms")
        return task.snapshot()

    def stop(self, addr: str) -> dict[str, Any]:
        with self._lock:
            task = self._tasks.get(addr)
            if task is None or task.stop_evt.is_set():
                raise ValueError(f"{addr} 没有运行中的自动规则")
            task.stop_evt.set()
            # 立即移除已停止任务，释放其持有的 Thread 对象与快照数据
            self._tasks.pop(addr, None)
        self._log(f"[auto] {addr} 已停止")
        return task.snapshot()

    def stop_all(self) -> int:
        with self._lock:
            count = 0
            for task in self._tasks.values():
                if not task.stop_evt.is_set():
                    task.stop_evt.set()
                    count += 1
            self._tasks.clear()
        return count

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            return [t.snapshot() for t in self._tasks.values() if not t.stop_evt.is_set()]

    def has_active(self) -> bool:
        with self._lock:
            return any(not t.stop_evt.is_set() for t in self._tasks.values())

    @staticmethod
    def _normalize_params(rule: str, raw: dict[str, Any], is_register: bool) -> dict[str, Any]:
        def num(name: str, default: float, lo: float, hi: float) -> float:
            try:
                v = float(raw.get(name, default))
            except (TypeError, ValueError):
                raise ValueError(f"{name} 必须是数字")
            if not lo <= v <= hi:
                raise ValueError(f"{name} 必须在 {lo}~{hi} 之间")
            return v

        interval = num("interval_ms", 500, MIN_INTERVAL_MS, 3_600_000)
        params: dict[str, Any] = {"interval_ms": interval}

        if rule == "toggle":
            if is_register:
                params["on_value"] = int(num("on_value", 1, 0, MAX_REG_VALUE))
                params["off_value"] = int(num("off_value", 0, 0, MAX_REG_VALUE))
        elif rule == "counter":
            start = int(num("start", 0, 0, MAX_REG_VALUE))
            stop_v = int(num("stop", MAX_REG_VALUE, 0, MAX_REG_VALUE))
            step = int(num("step", 1, 1, MAX_REG_VALUE))
            if stop_v < start:
                raise ValueError("stop 不能小于 start")
            params.update(start=start, stop=stop_v, step=step)
        elif rule == "random":
            lo = int(num("min", 0, 0, MAX_REG_VALUE))
            hi = int(num("max", 1 if is_register else 1, 0, MAX_REG_VALUE))
            if hi < lo:
                raise ValueError("max 不能小于 min")
            params.update(min=lo, max=hi)
        return params

    def _run(self, task: AutoTask) -> None:
        params = task.params
        interval = float(params["interval_ms"]) / 1000.0
        rule = task.rule

        if rule == "counter":
            value = int(params["start"])
        elif rule == "random":
            value = int(params["min"])
        else:
            value = int(params["off_value"]) if "off_value" in params else 0

        # 立即写入第一个值，便于调用方马上看到效果
        if not self._write(task, value):
            return

        while not task.stop_evt.wait(interval):
            if rule == "toggle":
                if "on_value" in params:
                    value = int(params["on_value"]) if value == int(params["off_value"]) else int(params["off_value"])
                else:
                    value = 1 - value
            elif rule == "counter":
                value += int(params["step"])
                if value > int(params["stop"]):
                    value = int(params["start"])
            else:
                value = random.randint(int(params["min"]), int(params["max"]))
            if not self._write(task, value):
                return

    def _write(self, task: AutoTask, value: int) -> bool:
        try:
            self._driver.write(task.addr, value)
        except Exception as exc:
            task.error = str(exc)
            self._log(f"[auto] {task.addr} 写入失败: {exc}")
            return False
        task.last_value = value
        task.ticks += 1
        self._publish("signal", addr=task.addr, value=value)
        return True
