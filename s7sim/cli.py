"""跨平台命令行入口：python -m s7sim。"""

from __future__ import annotations

import argparse
import threading
import webbrowser

from .config import AppConfig
from .engine import S7Engine
from .plugins import load_plugins
from .registry import ACTION_REGISTRY, DRIVER_REGISTRY, ROUTE_REGISTRY
from .server import ApiServer


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="s7sim", description="S7 / Modbus 信号模拟器（跨平台、可扩展）"
    )
    parser.add_argument("--config", help="配置 JSON 路径；不传则用内置默认信号")
    parser.add_argument("--s7-port", "--port", dest="s7_port", type=int, help="S7 监听端口（覆盖配置）")
    parser.add_argument("--bind", dest="bind_ip", help="S7/Modbus 绑定 IP（覆盖配置）")
    parser.add_argument("--area-size", type=int, help="S7 区域字节数（覆盖配置）")
    parser.add_argument("--modbus-port", type=int, help="Modbus TCP 监听端口（覆盖配置）")
    parser.add_argument("--modbus-unit-id", type=int, help="Modbus 单元号 1~247（覆盖配置）")
    parser.add_argument("--web-port", type=int, help="界面 HTTP 端口，0=随机端口（覆盖配置）")
    parser.add_argument("--web-host", help="界面监听地址（覆盖配置）")
    parser.add_argument("--driver", default=None, help="信号驱动：snap7 / modbus / both（默认取配置）")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    parser.add_argument("--verbose", action="store_true", help="打印 HTTP 访问日志")
    parser.add_argument("--selftest", action="store_true", help="S7 + Modbus TCP 自检后退出")
    parser.add_argument("--list", action="store_true", help="列出已注册的驱动/动作/路由后退出")
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    load_plugins()

    if args.list:
        print("drivers :", ", ".join(DRIVER_REGISTRY.names()))
        print("actions :", ", ".join(ACTION_REGISTRY.names()))
        print("routes  :", ", ".join(ROUTE_REGISTRY.names()))
        return

    if args.selftest:
        from .selftest import run_selftest
        run_selftest(
            args.s7_port or 11022,
            args.bind_ip or "127.0.0.1",
            args.modbus_port or 5021,
        )
        return

    config = AppConfig.from_file(args.config) if args.config else AppConfig.default()
    if args.s7_port:
        config.server.port = args.s7_port
    if args.bind_ip:
        config.server.bind_ip = args.bind_ip
    if args.area_size:
        config.server.area_size = args.area_size
    if args.modbus_port is not None:
        config.server.modbus_port = args.modbus_port
    if args.modbus_unit_id is not None:
        config.server.modbus_unit_id = args.modbus_unit_id
    if args.web_port is not None:
        config.server.http_port = args.web_port
    if args.web_host:
        config.server.http_host = args.web_host

    engine = S7Engine(config, driver_name=args.driver)
    api = ApiServer(
        engine,
        host=config.server.http_host,
        port=config.server.http_port,
        verbose=args.verbose,
    )
    url = f"http://127.0.0.1:{config.server.http_port}/"
    if config.server.http_port:
        print(f"[s7sim] 界面地址: {url}")
    print(f"[s7sim] S7 端点: {config.server.bind_ip}:{config.server.port} (rack=0, slot=1)")
    if config.driver in ("modbus", "both"):
        print(
            f"[s7sim] Modbus 端点: {config.server.bind_ip}:{config.server.modbus_port} "
            f"unit={config.server.modbus_unit_id}"
        )
    if not args.no_browser and config.server.http_port:
        threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()
    api.serve_forever()
