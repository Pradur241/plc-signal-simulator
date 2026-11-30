# Signal Forge

**版本 0.3.0** · Python 3.10+ · MIT License · 支持 Windows / macOS / Linux

跨平台 PLC 信号模拟器。它把自身伪装成一台 PLC（S7 Server、Modbus TCP 从站，可选 OPC UA Server），持续向上位系统输出可控信号，用于协议联调、自动化测试与现场问题复现；内置客户端调试可对真实 PLC 点对点读写，内置 SQLite 事件归档可回溯每一次操作。既能作为开箱即用的桌面工具，也能作为 Python 库嵌入测试框架。

## 界面预览

**工作台** —— 全局运行状态、三协议卡片、最近事件、快捷操作与自动规则：

![工作台](docs/screenshots/01-overview.png)

**信号台** —— 常显的置位/脉冲/AUTO 操作，搜索、协议过滤与自动规则：

![信号台](docs/screenshots/02-signals.png)

**客户端调试** —— 一个页面完成连接、读写、持续读与收发报文：

![客户端](docs/screenshots/03-client.png)

**批量注入** —— JSON 批量写入，普通/原子两种模式：

![批量](docs/screenshots/04-batch.png)

**报文解析** —— Hex 帧解析、构造与回写：

![报文](docs/screenshots/05-parser.png)

**事件日志** —— SQLite 持久化、级别/分类/来源筛选、详情展开与分页：

![事件日志](docs/screenshots/06-logs.png)

**主题与响应式** —— 六个页面共用同一套设计令牌，窄屏下表格自动转卡片：

| 暗色主题 | 移动端 |
|---|---|
| ![暗色主题](docs/screenshots/07-overview-dark.png) | ![移动端](docs/screenshots/08-mobile-signals.png) |

- **三协议一体**：S7 与 Modbus TCP 协议栈为纯 Python 实现并随源码附带；OPC UA 为可选依赖，未安装时自动降级，不影响前两者。
- **双角色**：既是虚拟 PLC 服务端，也是连接真实 PLC 的客户端。
- **可回溯**：所有操作事件旁路写入 SQLite，跨重启保留，不改变原有内存日志契约。
- **无业务耦合**：只处理标准工业协议与信号，不绑定任何上层业务系统。

## 目录

- [界面预览](#界面预览)
- [特性](#特性)
- [快速开始](#快速开始)
- [命令行参数](#命令行参数)
- [界面导览](#界面导览)
- [地址语法](#地址语法)
- [配置](#配置)
- [HTTP 控制接口](#http-控制接口)
- [内置动作](#内置动作)
- [扩展与插件](#扩展与插件)
- [项目结构](#项目结构)
- [构建与打包](#构建与打包)
- [测试](#测试)
- [文档](#文档)
- [版本历史](#版本历史)
- [许可证](#许可证)

## 特性

| 能力 | 说明 |
|---|---|
| 三协议服务端 | S7（I/Q/M/DB 区）、Modbus TCP（线圈/离散输入/保持寄存器/输入寄存器）、OPC UA（可选）可同时运行，也可在界面各自独立启停 |
| 信号操作 | 置位（set）、脉冲（pulse）、配置导入导出、事件日志 |
| 自动变化 | 方波翻转（toggle）、递增计数（counter）、范围随机（random），按周期持续更新信号；计数与随机仅用于寄存器 |
| 批量读写 | 一次注入或读回多个地址，支持原子校验模式；入参兼容 `[{addr,value}]` 数组与 `{addr:value}` 映射 |
| 报文解析 | 粘贴 Modbus TCP / S7comm 的 Hex 请求帧自动识别协议并解析，可把写操作批量回灌到模拟器；也能反向构造测试帧 |
| 客户端调试 | 主动连接真实 PLC 做读写（S7 用 rack/slot，Modbus 用 unit id），支持多会话、持续读与收发报文记录 |
| 事件归档 | 操作事件写入 SQLite（默认 `~/SignalForge/events.db`），支持级别/分类/来源/日期/全文筛选与 CSV 导出；失败不阻断主流程 |
| Web 界面 | 单文件 HTML/CSS/JS，零外部 CDN；顶部标签导航的六页工作台（概览/信号台/客户端/批量/报文/日志）、明暗主题、响应式布局、键盘快捷键 |
| 可扩展 | 驱动 / 动作 / HTTP 路由统一注册表，支持 entry point 插件 |
| 多平台分发 | Electron 壳 + PyInstaller 后端，提供 Windows NSIS 安装版与免安装版；Linux 提供 AppImage/deb 构建配置与免安装组装脚本 |

## 快速开始

### 方式一：桌面安装包

从发布页下载对应平台的安装包即可，无需 Python 环境。Windows 提供安装版（NSIS）与免安装版（portable）两种，文件名形如 `SignalForge-0.3.0-x64-setup.exe`。

### 方式二：源码运行

需要 Python 3.10+：

```bash
# 克隆后在项目根目录执行
python -m s7sim --config bin/signals.gui.json

# Windows 也可直接运行批处理
bin\run_gui.bat
```

默认启动 S7 服务端（端口 `102`）、Modbus TCP 从站（端口 `5020`）、OPC UA（端口 `4840`，需安装可选依赖）和 HTTP 控制面（端口 `8080`），并自动打开浏览器界面。加 `--no-browser` 可禁止自动打开。

> **源码运行注意**：`vendor/` 目录内含就地依赖（纯 Python 协议栈），需连同项目根目录一起加入 `PYTHONPATH`，否则 `import s7` 会失败：
>
> ```bash
> # POSIX
> PYTHONPATH=".;./vendor" python -m s7sim --config bin/signals.gui.json
> # Windows PowerShell
> $env:PYTHONPATH = ".;./vendor"; python -m s7sim --config bin/signals.gui.json
> ```
>
> 安装版与冻结后端不受此限制——打包时依赖已被收进后端。

> **OPC UA 可选**：需要 `pip install asyncua`（或 `pip install -e .[opcua]`）。未安装时 `/api/status.protocols.opc.available=false`，S7 / Modbus 正常可用。

> **特权端口提示**：S7 默认端口 `102` 小于 1024，在 Linux/macOS 上以普通用户启动需要 `sudo` 或能力授权；Windows 无此限制。桌面版会自动降级到 `1102`，也可用 `--s7-port` 或配置改为 1024 以上的端口。

### 命令行参数

```
--config PATH        配置 JSON 路径；不传则用内置默认信号
--s7-port, --port N  S7 监听端口（覆盖配置）
--bind IP            S7 / Modbus / OPC UA 绑定 IP（覆盖配置）
--area-size N        S7 区域字节数（覆盖配置）
--modbus-port N      Modbus TCP 监听端口（覆盖配置）
--modbus-unit-id N   Modbus 单元号，1~247（覆盖配置）
--opc-port N         OPC UA 监听端口（覆盖配置）
--web-port N         界面 HTTP 端口，0 = 随机端口（覆盖配置）
--web-host HOST      界面监听地址（覆盖配置）
--driver NAME        信号驱动：snap7 / modbus / both / opcua（默认取配置）
--event-db PATH      事件归档 SQLite 路径；默认 ~/SignalForge/events.db，空串禁用
--no-browser         不自动打开浏览器
--verbose            打印 HTTP 访问日志
--selftest           S7 + Modbus TCP 自检后退出
--list               列出已注册的驱动 / 动作 / 路由后退出
```

## 界面导览

顶部标签导航提供六个页面，参数与控件按页面隔离：

| 页面 | 内容 |
|---|---|
| **概览** | 四个统计卡、三协议运行状态与独立启停、最近事件、快捷置位/脉冲、自动规则总览 |
| **信号台** | 信号表格支持搜索与协议过滤；脉冲、置 1、置 0、AUTO、删除按钮常显；自动规则支持 toggle/counter/random |
| **客户端** | 连接真实 PLC，读写信号、持续读、查看收发报文；支持多会话切换 |
| **批量** | JSON 批量注入或读回，普通写入与原子写入两种语义 |
| **报文** | Hex 报文解析、构造；可把解析出的写操作回灌模拟器 |
| **日志** | SQLite 事件归档：级别/分类/来源/日期/全文筛选、详情展开、分页、CSV 导出、存储规格 |

顶栏常驻全局状态与操作：运行 pill、S7 / Modbus / OPC UA 状态、全部启动/停止、明暗主题、设置抽屉。端口、绑定 IP、区域大小、Unit ID、OPC UA 命名空间与脉冲默认值统一收在设置抽屉里，点「应用配置」后按原运行状态重启协议。

快捷键：`L` 打开日志，`Esc` 关闭模态框或设置抽屉。界面在 ≤1080px 收为单栏、≤720px 表格转卡片、≤520px 标签与筛选项收紧。

## 地址语法

| 协议 | 示例 | 说明 |
|---|---|---|
| S7 | `I0.1` / `Q2.3` / `M10.0` | 输入 / 输出 / 位存储区，格式为 `区域+字节.位` |
| S7 | `DB200.DBX1082.0` | 数据块位地址，格式为 `DB<号>.DBX<字节>.<位>` |
| Modbus | `COIL0` / `DI0` | 线圈 / 离散输入（位） |
| Modbus | `HR0` / `IR0` | 保持寄存器 / 输入寄存器（16 位整数，0~65535） |
| OPC UA | `ns=2;s=I0.1` | 节点标识与信号地址一一对应，命名空间索引以运行时为准 |

位地址只接受 0/1；寄存器接受 0~65535。所有地址必须先在配置的信号表中声明，才能被写入类操作使用。

## 配置

配置为版本化 JSON，示例见 `bin/signals.gui.json`：

```json
{
  "version": 1,
  "driver": "both",
  "server": {
    "port": "102",
    "bind_ip": "0.0.0.0",
    "area_size": "4096",
    "http_enabled": true,
    "http_host": "127.0.0.1",
    "http_port": "8080",
    "modbus_port": "5020",
    "modbus_unit_id": 1,
    "opc_port": 4840,
    "opc_namespace": "http://signalforge.local/opcua"
  },
  "pulse": { "width_ms": "600", "gap_ms": "50", "count": "1" },
  "signals": [
    { "addr": "I0.1", "name": "input-1", "value": 0 },
    { "addr": "HR0", "name": "holding-register-0", "value": 0 }
  ]
}
```

| 字段 | 说明 |
|---|---|
| `driver` | `snap7` / `modbus` / `both` / `opcua` |
| `server.port` | S7 服务端端口，默认 102 |
| `server.bind_ip` | S7 / Modbus / OPC UA 绑定地址，默认 `0.0.0.0` |
| `server.area_size` | S7 每区字节数，默认 4096 |
| `server.http_port` | 控制面端口，`0` 表示由系统分配随机端口 |
| `server.modbus_port` | Modbus TCP 端口，默认 5020 |
| `server.modbus_unit_id` | Modbus 单元号，1~247 |
| `server.opc_port` | OPC UA 端口，默认 4840 |
| `server.opc_namespace` | OPC UA 命名空间 URI，默认 `http://signalforge.local/opcua` |
| `pulse.*` | 脉冲默认宽度 / 间隔（毫秒）与次数 |
| `signals[]` | 信号表：`addr` 必填，`name` 可选，`value` 为初始值 |

兼容旧版扁平写法：`signals` 也接受 `{ "I0.1": 0, "Q2.3": 1 }` 形式的地址到初始值映射；顶层直接写地址键值对亦可。

## HTTP 控制接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/` | Web 界面 |
| GET | `/api/status` | 运行状态、协议、自动任务、客户端会话、动作用量；可选 `since` 做日志增量 |
| GET | `/api/events` | 归档事件分页查询（`level`/`tag`/`source`/`from`/`to`/`q`/`page`/`page_size`） |
| GET | `/api/events/stats` | 归档统计、保留策略与存储规格 |
| GET | `/api/config` | 当前配置 |
| GET | `/api/routes` | 运行时路由清单（含插件注册） |
| POST | `/api/start` | 启动全部可用协议 |
| POST | `/api/stop` | 停止全部协议 |
| POST | `/api/apply` | 应用配置并重启 |
| POST | `/api/config` | 更新配置 |
| POST | `/api/action/<name>` | 执行内置动作 |
| GET | `/pulse` | 触发脉冲（查询参数形式） |
| GET | `/show` | 查看信号当前值 |

- 所有 `/api/action/*` 的响应统一为 `{"ok": true, "result": {...}}`，业务字段在 `result` 内。
- 信号操作走 `POST /api/action/pulse` 与 `POST /api/action/set`；**没有** `/api/pulse`、`/api/set` 这类路径。
- 桌面壳启动时用 `--web-port 0` 获取随机端口，后端向 stdout 输出 `SIGNALFORGE_READY http://127.0.0.1:<port>/` 作为握手信号（旧版 `S7SIM_READY` 仍被桌面壳识别）。

完整字段定义、错误码与对接示例见 [`docs/对外接口契约.md`](docs/对外接口契约.md)。

## 内置动作

通过 `POST /api/action/<name>` 调用，参数放在 JSON 请求体。

**信号与协议**

| 动作 | 主要参数 | 说明 |
|---|---|---|
| `pulse` | `addr`, `count?`, `width_ms?`, `gap_ms?` | 异步脉冲输出 |
| `set` | `addr`, `value` | 置位（0/1） |
| `protocol_start` / `protocol_stop` | `name` | 启停单个协议（`s7` / `modbus` / `opc`） |

**自动变化**

| 动作 | 主要参数 | 说明 |
|---|---|---|
| `auto_start` | `addr`, `rule`, `...params` | 启动规则：`toggle` / `counter` / `random` |
| `auto_stop` | `addr?` | 停止指定地址；不传则全部停止 |
| `auto_list` | — | 列出运行中的规则 |

- `toggle`：0↔1 方波翻转，所有地址可用。
- `counter`：`start`→`stop` 递增循环，仅寄存器（HR/IR）。
- `random`：`min`~`max` 范围随机整数，仅寄存器（HR/IR）。

**批量与报文**

| 动作 | 主要参数 | 说明 |
|---|---|---|
| `batch_set` | `items`, `atomic?` | 批量写；`atomic=true` 时先全量校验再写 |
| `batch_get` | `addrs?`, `protocol?` | 批量读；不传 `addrs` 读全部 |
| `frame_parse` | `hex`, `apply?` | 解析 Hex 请求帧；`apply=true` 回灌写操作 |
| `frame_build` | `protocol`, `func`, ... | 构造 Modbus / S7 测试帧 |

**客户端调试**

| 动作 | 主要参数 | 说明 |
|---|---|---|
| `probe_connect` | `protocol`, `host`, `port?`, `rack?`, `slot?`, `unit_id?` | 连接真实 PLC，返回会话 |
| `probe_read` / `probe_write` | `session_id`, `addr`, `value?` | 对真实 PLC 读写 |
| `probe_list` | — | 列出会话 |
| `probe_frames` | `session_id` | 查看最近 50 条收发记录 |
| `probe_disconnect` | `session_id?` | 断开指定会话；不传则全部断开 |

调用示例：

```bash
# 置位一个信号
curl -X POST http://127.0.0.1:8080/api/action/set \
  -H 'Content-Type: application/json' -d '{"addr":"I0.1","value":1}'

# 批量写入
curl -X POST http://127.0.0.1:8080/api/action/batch_set \
  -H 'Content-Type: application/json' \
  -d '{"items":[{"addr":"Q2.3","value":1},{"addr":"HR0","value":1234}]}'
```

## 扩展与插件

三类扩展点共用统一注册表，新增项只需一个装饰器：

```python
from s7sim.registry import ACTION_REGISTRY

@ACTION_REGISTRY.register("my_action")
def my_action(engine, value: int) -> dict:
    return {"value": value}
```

- `DRIVER_REGISTRY`：信号驱动。
- `ACTION_REGISTRY`：动作。
- `ROUTES`：HTTP 路由。

也可通过 Python entry point（`s7sim.plugins`）注册外部插件。`GET /api/routes` 会反映插件新增的路由。

## 项目结构

```
s7sim/                 核心包
  address.py           S7 / Modbus 地址解析
  config.py            配置模型与校验
  drivers.py           S7 / Modbus / OPC UA 驱动
  opcua.py             OPC UA 可选驱动
  engine.py            引擎与生命周期
  actions.py           内置动作
  auto.py              自动变化规则
  frame.py             报文解析与构造
  probe.py             客户端调试（真实 PLC 读写）
  events_store.py      SQLite 事件归档
  server.py            HTTP 控制面与静态界面
  registry.py          扩展注册表
  events.py            事件总线
  web/index.html       单文件 Web 界面
bin/                   默认配置与启动脚本
docs/                  契约、前端设计、打包发布与设计稿
electron/              Electron 桌面壳
scripts/               构建与打包脚本
tests/                 单元测试
vendor/                随源码附带的纯 Python 协议栈
```

## 构建与打包

```bash
# 1. 冻结 Python 后端
python scripts/build_backend.py

# 2. 打包 Electron 桌面应用
cd electron && npm install && npm run dist
```

产物输出到 `dist-electron/`：

- `SignalForge-0.3.0-x64-setup.exe`（NSIS 安装版）
- `SignalForge-0.3.0-x64-portable.exe`（免安装版）
- `win-unpacked/`（解包目录）

后端目录为 `dist/signal-forge-backend/`，可执行文件为 `signal-forge-backend.exe`。

Ubuntu 免安装版：

```bash
python scripts/build_ubuntu_portable.py
# 产物：dist-ubuntu-portable/SignalForge-0.3.0-ubuntu-x64.tar.gz
```

Linux 版不冻结后端，由 Electron 调用系统 `python3` 启动随包源码，目标机器需 Python 3.10+。

命名约定、版本同步、AppImage/deb 构建、Gitee 附件体积裁剪与发版清单见 [`docs/打包发布.md`](docs/打包发布.md)。

## 测试

```bash
PYTHONPATH=".;./vendor" python -m unittest discover -s tests -v
```

测试覆盖地址解析、协议读写、自动变化、批量操作、报文解析、客户端读写回环、SQLite 归档与 OPC UA 可选驱动。也可用 `python -m s7sim --selftest` 做一次 S7 + Modbus 自检。

## 文档

- [`docs/README.md`](docs/README.md)：文档索引与维护约定。
- [`docs/对外接口契约.md`](docs/对外接口契约.md)：地址语法、配置 schema、HTTP API、动作定义、错误码与对接示例。对接方以此为准。
- [`docs/前端设计.md`](docs/前端设计.md)：设计令牌、布局断点、组件与验收方式。
- [`docs/打包发布.md`](docs/打包发布.md)：命名约定、构建步骤与发版检查清单。
- [`docs/prototype/signal-forge-ui-v2.html`](docs/prototype/signal-forge-ui-v2.html)：交互设计稿。

## 版本历史

| 版本 | 主要内容 |
|---|---|
| 0.3.0 | 工程更名为 Signal Forge：统一产品名、包名、appId、产物名与文档；前端重制为「现代工作台」六页（概览/信号台/客户端/批量/报文/日志），常显信号操作、设置抽屉、明暗主题与移动端布局；新增 SQLite 事件归档与可选 OPC UA 数据面 |
| 0.2.0 | 双协议同时驱动与独立启停、自动变化规则、批量读写与报文解析、客户端调试；默认 S7 端口对齐到 102 |
| 0.1.0 | 初始版本：S7 虚拟服务端、Web 配置界面、脉冲与置位、事件日志 |

版本号同步定义在 `pyproject.toml`、`s7sim/__init__.py` 与 `electron/package.json`，并作为 git tag（`v0.3.0`）标记发布点。Python 模块名仍为 `s7sim`，命令 `signalforge` 与旧命令 `s7sim` 等价。

## 许可证

MIT License。详见 [LICENSE](LICENSE)。
