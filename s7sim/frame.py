"""报文解析：把 Hex 格式的 Modbus TCP / S7comm 报文翻译成可读字段与地址。

用途：联调时拿到上游发的原始报文，粘贴进来即可看到功能码、区域、地址、
数值，并可直接把解析出的写操作回灌到本模拟器（批量回写）。
纯解析，不依赖 driver 与网络；仅支持请求帧（客户端 -> 服务端）的常用子集。
"""

from __future__ import annotations

import struct
from typing import Any

from .address import ModbusArea, parse_address

# ---------- 通用 ----------

class FrameError(ValueError):
    """报文格式错误或不受支持。"""


def hex_to_bytes(text: str) -> bytes:
    """把 Hex 字符串转为 bytes，容忍空格/冒号/换行/0x 前缀。"""
    s = str(text).strip()
    for ch in (" ", "\t", "\r", "\n", ":", "-", "_"):
        s = s.replace(ch, "")
    if s[:2].lower() == "0x":
        s = s[2:]
    if not s:
        raise FrameError("报文为空")
    if len(s) % 2:
        raise FrameError("Hex 字符数必须为偶数")
    try:
        return bytes.fromhex(s)
    except ValueError as exc:
        raise FrameError(f"非法 Hex: {exc}") from exc


def bytes_to_hex(data: bytes, separator: str = " ") -> str:
    """bytes -> 大写 Hex 展示串。"""
    return separator.join(f"{b:02X}" for b in data)


# ---------- Modbus TCP ----------

MODBUS_FUNC_NAMES = {
    0x01: "读线圈", 0x02: "读离散输入", 0x03: "读保持寄存器", 0x04: "读输入寄存器",
    0x05: "写单线圈", 0x06: "写单寄存器", 0x0F: "写多线圈", 0x10: "写多寄存器",
}

_AREA_BY_FUNC = {
    0x01: ModbusArea.COIL, 0x05: ModbusArea.COIL, 0x0F: ModbusArea.COIL,
    0x02: ModbusArea.DI,
    0x03: ModbusArea.HR, 0x06: ModbusArea.HR, 0x10: ModbusArea.HR,
    0x04: ModbusArea.IR,
}


def _mb_addr(area: ModbusArea, index: int) -> str:
    return f"{area.name}{index}"


def parse_modbus_request(data: bytes) -> dict[str, Any]:
    """解析 Modbus TCP ADU（MBAP + PDU），仅请求帧。"""
    if len(data) < 8:
        raise FrameError("Modbus ADU 至少 8 字节")
    tx, proto, length, unit = struct.unpack(">HHHB", data[:7])
    if proto != 0:
        raise FrameError(f"MBAP 协议标识应为 0，实际为 {proto}")
    if length != len(data) - 6:
        raise FrameError(f"MBAP 长度={length}，实际 PDU 长度={len(data) - 6}")
    pdu = data[7:]
    func = pdu[0]
    is_exception = bool(func & 0x80)
    base = func & 0x7F
    result: dict[str, Any] = {
        "protocol": "modbus",
        "transport": "Modbus TCP",
        "transaction_id": tx,
        "unit_id": unit,
        "function": func,
        "function_name": MODBUS_FUNC_NAMES.get(base, f"未知功能码 0x{base:02X}"),
        "is_exception": is_exception,
        "operation": "unknown",
        "writes": [],           # [{addr, value}]，可直接批量回写
        "reads": [],            # [{addr, ...}]，读请求描述
        "raw_hex": bytes_to_hex(data),
    }
    if is_exception:
        result["exception_code"] = pdu[1] if len(pdu) > 1 else None
        return result
    if base not in MODBUS_FUNC_NAMES:
        return result
    area = _AREA_BY_FUNC[base]

    if base in (0x01, 0x02, 0x03, 0x04):
        if len(pdu) != 5:
            raise FrameError(f"FC{base:02X} 读请求 PDU 应为 5 字节")
        start, count = struct.unpack(">HH", pdu[1:5])
        if count == 0:
            raise FrameError("读取数量为 0")
        result["operation"] = "read"
        result["address"] = start
        result["quantity"] = count
        result["reads"] = [{"addr": _mb_addr(area, start), "count": count}]
        return result

    if base == 0x05:  # 写单线圈
        if len(pdu) != 5:
            raise FrameError("FC05 PDU 应为 5 字节")
        address, raw = struct.unpack(">HH", pdu[1:5])
        if raw not in (0x0000, 0xFF00):
            raise FrameError("FC05 值必须为 0x0000 或 0xFF00")
        result["operation"] = "write"
        result["address"] = address
        result["writes"] = [{"addr": _mb_addr(area, address), "value": 1 if raw == 0xFF00 else 0}]
        return result

    if base == 0x06:  # 写单寄存器
        if len(pdu) != 5:
            raise FrameError("FC06 PDU 应为 5 字节")
        address, value = struct.unpack(">HH", pdu[1:5])
        result["operation"] = "write"
        result["address"] = address
        result["writes"] = [{"addr": _mb_addr(area, address), "value": value}]
        return result

    if base in (0x0F, 0x10):  # 写多线圈 / 写多寄存器
        if len(pdu) < 6:
            raise FrameError(f"FC{base:02X} PDU 至少 6 字节")
        start, count = struct.unpack(">HH", pdu[1:5])
        byte_count = pdu[5]
        per_unit = 1 if base == 0x0F else 2
        if count == 0 or byte_count != count * per_unit:
            raise FrameError(f"FC{base:02X} 字节数不符（count={count}, byte_count={byte_count}）")
        if len(pdu) != 6 + byte_count:
            raise FrameError("PDU 长度与字节数不符")
        if base == 0x0F:
            values = [(pdu[6 + i // 8] >> (i % 8)) & 1 for i in range(count)]
        else:
            values = [struct.unpack(">H", pdu[6 + i * 2:8 + i * 2])[0] for i in range(count)]
        result["operation"] = "write"
        result["address"] = start
        result["quantity"] = count
        result["writes"] = [
            {"addr": _mb_addr(area, start + i), "value": value}
            for i, value in enumerate(values)
        ]
        return result

    return result


def build_modbus_request(unit_id: int, func: int, address: int,
                         value: int | None = None, count: int = 1,
                         transaction_id: int = 1) -> bytes:
    """构造常用 Modbus TCP 请求帧（自检/自动生成测试报文用）。"""
    if func in (0x01, 0x02, 0x03, 0x04):
        pdu = struct.pack(">BHH", func, address, count)
    elif func == 0x05:
        if value not in (0, 1):
            raise FrameError("FC05 value 只能是 0 或 1")
        pdu = struct.pack(">BHH", func, address, 0xFF00 if value else 0x0000)
    elif func == 0x06:
        pdu = struct.pack(">BHH", func, address, int(value or 0))
    else:
        raise FrameError(f"不支持构造 FC{func:02X}")
    return struct.pack(">HHHB", transaction_id, 0, len(pdu) + 1, unit_id) + pdu


# ---------- S7comm ----------

S7_FUNC_NAMES = {0x04: "读区域 (Read Area)", 0x05: "写区域 (Write Area)"}
S7_AREA_CODES = {0x81: "I", 0x82: "Q", 0x83: "M", 0x84: "DB"}
_S7_CODE_BY_AREA = {v: k for k, v in S7_AREA_CODES.items()}


def _s7_area_letter(srv_area: int) -> str:
    return {0: "I", 1: "Q", 2: "M", 3: "DB"}.get(srv_area, "M")


def parse_s7_request(data: bytes) -> dict[str, Any]:
    """解析 S7comm JOB 请求帧（TPKT + COTP + S7 Header + Parameter + Data）。"""
    if len(data) < 12 or data[0] != 0x03:
        raise FrameError("不是 S7comm TPKT 帧")
    tpk_len = struct.unpack(">H", data[2:4])[0]
    if tpk_len != len(data):
        raise FrameError(f"TPKT 长度={tpk_len}，实际={len(data)}")
    # S7 协议标识 0x32；COTP 头长度可变（02 01 00 00 或 02 F0 80），按 0x32 定位
    try:
        pos = data.index(0x32, 4)
    except ValueError as exc:
        raise FrameError("未找到 S7 协议标识 0x32") from exc
    if pos + 10 > len(data):
        raise FrameError("S7 头不完整")
    header = data[pos:pos + 10]
    if header[0] != 0x32:
        raise FrameError("S7 协议标识错误")
    pdu_type = header[1]
    if pdu_type != 0x01:
        raise FrameError(f"仅支持 JOB 请求（PDU 类型 0x01），实际 0x{pdu_type:02X}")
    ref = struct.unpack(">H", header[4:6])[0]
    param_len = struct.unpack(">H", header[6:8])[0]
    data_len = struct.unpack(">H", header[8:10])[0]
    param = data[pos + 10:pos + 10 + param_len]
    payload = data[pos + 10 + param_len:pos + 10 + param_len + data_len]
    result: dict[str, Any] = {
        "protocol": "s7",
        "transport": "ISO-on-TCP",
        "pdu_ref": ref,
        "function": None,
        "function_name": "",
        "operation": "unknown",
        "writes": [],
        "reads": [],
        "raw_hex": bytes_to_hex(data),
    }
    if not param:
        return result
    func = param[0]
    result["function"] = func
    result["function_name"] = S7_FUNC_NAMES.get(func, f"功能码 0x{func:02X}")
    if func not in (0x04, 0x05):
        return result
    if len(param) < 13 or param[1] != 0x01:
        raise FrameError("仅支持单变量项（item count=1）的标准 ANY 指针")
    if param[2:4] != b"\x12\x0A":
        raise FrameError("不支持的非标准地址描述结构")
    any_ptr = param[4:14]
    if len(any_ptr) < 10 or any_ptr[0] != 0x10:
        raise FrameError("不支持的 S7ANY 语法标识")
    req_len = _s7_any_length(any_ptr[1:3])  # 字节数（兼容大小端）
    db_number = struct.unpack(">H", any_ptr[4:6])[0]
    area_code = any_ptr[6]
    start_bits = int.from_bytes(any_ptr[7:10], "big")  # bit 地址 = byte*8 + bit
    byte_offset, bit_offset = divmod(start_bits, 8)
    letter = S7_AREA_CODES.get(area_code)
    if not letter:
        raise FrameError(f"未知 S7 区域码 0x{area_code:02X}")
    if letter == "DB":
        base_addr = f"DB{db_number}.DBX{byte_offset}.{bit_offset}"
    else:
        base_addr = f"{letter}{byte_offset}.{bit_offset}"
    result["operation"] = "write" if func == 0x05 else "read"
    result["address"] = base_addr
    result["quantity"] = req_len
    result["area"] = letter
    result["db_number"] = db_number if letter == "DB" else None
    if func == 0x04:
        result["reads"] = [{"addr": base_addr, "count": req_len, "unit": "byte"}]
        return result
    # 写请求：Data 段 = [保留 0x00][传输类型][bit 长度 2B][数据字节...]
    if len(payload) < 4:
        raise FrameError("写请求缺少 Data 段")
    raw_values = list(payload[4:4 + req_len])
    if not raw_values:
        raise FrameError("写请求数据为空")
    result["transport_size"] = payload[1]
    result["writes"] = [{"addr": base_addr, "value": raw_values[0]}]
    return result


def parse_s7_request_legacy(data: bytes) -> dict[str, Any]:
    """兼容旧调用名。"""
    return parse_s7_request(data)


def build_s7_request(area: str, db_number: int, byte_offset: int, bit_offset: int,
                     size: int = 1, values: bytes | None = None,
                     pdu_ref: int = 1) -> bytes:
    """构造 S7comm JOB 读/写请求帧（用于自动生成测试报文）。"""
    if area not in _S7_CODE_BY_AREA:
        raise FrameError(f"area 必须是 I/Q/M/DB 之一，实际 {area!r}")
    letter = area
    code = _S7_CODE_BY_AREA[letter]
    if not 0 <= bit_offset <= 7 or byte_offset < 0 or size <= 0:
        raise FrameError("S7 地址参数非法")
    writing = values is not None
    func = 0x05 if writing else 0x04
    start_bits = byte_offset * 8 + bit_offset
    any_ptr = (b"\x10" + struct.pack(">H", size) + b"\x01"
               + struct.pack(">H", db_number if letter == "DB" else 0)
               + bytes([code]) + start_bits.to_bytes(3, "big"))
    param = bytes([func, 0x01, 0x12, 0x0A]) + any_ptr
    data_payload = b""
    if writing:
        bits = len(values) * 8
        data_payload = b"\x00\x04" + struct.pack(">H", bits) + bytes(values)
    header = (b"\x32\x01\x00\x00" + struct.pack(">H", pdu_ref)
              + struct.pack(">H", len(param)) + struct.pack(">H", len(data_payload)))
    s7 = header + param + data_payload
    cotp = b"\x02\xf0\x80"
    packet = cotp + s7
    return b"\x03\x00" + struct.pack(">H", len(packet) + 4) + packet


# ---------- 统一入口 ----------

def _s7_any_length(raw: bytes) -> int:
    """ANY 指针长度字段自适应：snap7 写小端(02 00)，标准 S7 写大端(00 02)。

    两者都不会出现高位与低位同时非 0 的小长度值，按“取非零字节”兼容。
    """
    hi, lo = raw[0], raw[1]
    if hi == 0:
        return lo
    if lo == 0:
        return hi
    return struct.unpack(">H", raw)[0]


def parse_frame(text: str) -> dict[str, Any]:
    """自动识别协议并解析 Hex 报文。

    识别规则：TPKT 首字节 0x03 且内含 S7 标识 0x32 -> S7comm；
    否则按 Modbus TCP ADU 解析（MBAP 协议标识必须为 0）。
    """
    data = hex_to_bytes(text)
    if len(data) >= 10 and data[0] == 0x03 and 0x32 in data[4:]:
        return parse_s7_request(data)
    return parse_modbus_request(data)


def apply_parsed_writes(engine, parsed: dict[str, Any]) -> dict[str, Any]:
    """把解析出的写操作批量回灌到引擎，返回每条结果。

    仅写入当前信号表中已存在的地址（防止误操作未注册区域），
    跳过只读区（DI/IR）。
    """
    writes = parsed.get("writes") or []
    if not writes:
        return {"applied": 0, "skipped": 0, "items": [], "reason": "报文中无写操作"}
    known = {s.addr for s in engine.config.signals}
    read_value = getattr(engine.driver, "read_value", engine.driver.read)
    items: list[dict[str, Any]] = []
    applied = 0
    for entry in writes:
        addr = str(entry.get("addr", ""))
        value = int(entry.get("value", 0))
        try:
            parse_address(addr)
        except Exception as exc:
            items.append({"addr": addr, "ok": False, "error": str(exc)})
            continue
        if addr not in known:
            items.append({"addr": addr, "ok": False, "error": "地址不在当前信号表中"})
            continue
        upper = addr.upper()
        if upper.startswith(("DI", "IR")):
            items.append({"addr": addr, "ok": False, "error": "只读区不可写入"})
            continue
        try:
            engine.driver.write(addr, value)
            engine.bus.publish("signal", addr=addr, value=value)
            current = int(read_value(addr))
            items.append({"addr": addr, "ok": True, "value": value, "current": current})
            applied += 1
        except Exception as exc:
            items.append({"addr": addr, "ok": False, "error": str(exc)})
    engine.log(f"[frame] 报文回写 {applied}/{len(writes)} 成功")
    return {"applied": applied, "skipped": len(writes) - applied,
            "items": items}
