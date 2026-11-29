"""S7 / Modbus 地址解析。I/Q/M 与 DB 分开匹配，避免 M10.0 被误拆。"""

from __future__ import annotations

import re
from enum import IntEnum
from typing import Tuple, Union

from s7.type import SrvArea


class ModbusArea(IntEnum):
    """Modbus 数据区，值对齐常用功能码编号。"""

    COIL = 1      # 线圈，可读写，FC01/05/0F
    DI = 2        # 离散输入，只读，FC02
    HR = 3        # 保持寄存器，可读写，FC03/06/10
    IR = 4        # 输入寄存器，只读，FC04


ADDR_RE = re.compile(
    r"^(?:"
    r"(?P<io>I|Q|M)(?P<io_byte>\d+)\.(?P<io_bit>[0-7])"
    r"|DB(?P<db>\d+)\.(?:DBX)?(?P<db_byte>\d+)\.(?P<db_bit>[0-7])"
    r"|(?P<mb>COIL|DI|HR|IR)(?P<mb_index>\d+)"
    r")$",
    re.IGNORECASE,
)

AREA_MAP = {"I": SrvArea.PE, "Q": SrvArea.PA, "M": SrvArea.MK}
MODBUS_MAP = {
    "COIL": ModbusArea.COIL,
    "DI": ModbusArea.DI,
    "HR": ModbusArea.HR,
    "IR": ModbusArea.IR,
}

AddressKey = Tuple[Union[SrvArea, ModbusArea], int]


class AddressError(ValueError):
    """地址非法或未注册。"""


def parse_address(text: str) -> tuple[AddressKey, int, int]:
    """返回 ((区域, 索引), 字节偏移, 位号)。Modbus 地址的偏移/位号固定为 0。"""
    match = ADDR_RE.match(str(text).strip())
    if not match:
        raise AddressError(
            f"非法地址 {text!r}，支持 I0.1 / Q2.3 / M10.0 / DB200.DBX1082.0 / "
            "COIL0 / DI0 / HR0 / IR0"
        )
    if match.group("mb") is not None:
        area = MODBUS_MAP[match.group("mb").upper()]
        return (area, int(match.group("mb_index"))), 0, 0
    if match.group("db") is not None:
        return (
            (SrvArea.DB, int(match.group("db"))),
            int(match.group("db_byte")),
            int(match.group("db_bit")),
        )
    area = match.group("io").upper()
    return (AREA_MAP[area], 0), int(match.group("io_byte")), int(match.group("io_bit"))


def is_modbus_key(key: AddressKey) -> bool:
    """判断解析后的地址是否属于 Modbus 区。"""
    return isinstance(key[0], ModbusArea)


def area_name(key: AddressKey) -> str:
    area, index = key
    if isinstance(area, ModbusArea):
        return f"{area.name}{index}"
    if area == SrvArea.DB:
        return f"DB{index}"
    return {SrvArea.PE: "I", SrvArea.PA: "Q", SrvArea.MK: "M"}.get(area, str(area))
