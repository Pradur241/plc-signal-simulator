# PLC Signal Simulator

**版本 0.2.0** · Python 3.10+ · MIT License · 支持 Windows / macOS / Linux

跨平台的工业信号模拟器。它把自身伪装成一台 PLC（S7 Server + Modbus TCP 从站），持续向上位系统输出可控信号，用于协议联调、自动化测试与现场问题复现；同时内置客户端调试能力，可对真实 PLC 做点对点读写。既能作为开箱即用的桌面工具，也能作为 Python 库嵌入测试框架。

## 界面预览

**全部信号** —— 全局启停与状态总览，信号矩阵支持置位、脉冲、AUTO 自动变化：

![全部信号页](docs/screenshots/01-overview.png)

**S7 服务端** —— 独立配置端口、绑定 IP、区域大小，可单独启停：

![S7 页](docs/screenshots/02-s7.png)

**Modbus TCP 从站** —— 独立配置端口与单元号：

![Modbus 页](docs/screenshots/03-modbus.png)

**客户端调试** —— 连接真实 PLC 读写信号，显示收发报文与多会话记录：

![客户端调试页](docs/screenshots/04-client.png)

- **零外部运行依赖**：S7/Modbus 协议栈均为纯 Python 实现并随源码附带，无需安装系统级协议库。
- **双协议一体**：既是虚拟 PLC 服务端，也是真实 PLC 客户端。
- **无业务耦合**：只处理标准工业协议与信号，不绑定任何上层业务系统。

## 目录

- [界面预览](#界面预览)
- [特性](#特性)
- [快速开始](#快速开始)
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
- [许可证](#许可证)

## 特性

| 能力 | 说明 |
|---|---|
| 双协议服务端 | S7（I/Q/M/DB 区）与 Modbus TCP（线圈 / 离散输入 / 保持寄存器 / 输入寄存器）可同时运行，也可在界面各自独立启停 |
| 信号操作 | 置位（set）、脉冲（pulse，可配次数/宽度/间隔）、配置导入导出、事件日志 |
| 自动变化 | 方波翻转（toggle）、递增计数（counter）、范围随机（random），按周期持续更新信号；计数与随机仅用于寄存器 |
| 批量读写 | 一次注入或读回多个地址，支持原子校验模式；入参兼容 `[{addr,value}]` 数组与 `{addr:value}` 映射 |
| 报文解析 | 粘贴 Modbus TCP / S7comm 的 Hex 请求帧自动识别协议并解析，可把写操作批量回灌到模拟器；也能反向构造测试帧 |
| 客户端调试 | 主动连接真实 PLC 做读写（S7 用 rack/slot，Modbus 用 unit id），支持多会话与收发报文记录 |
| Web 界面 | 单文件 HTML/CSS/JS，无外部 CDN 依赖；四个页签，底部固定可折叠日志 |
| 可扩展 | 驱动 / 动作 / HTTP 路由统一注册表，支持 entry point 插件 |
| 多平台分发 | Electron 壳 + PyInstaller 后端，提供 Windows NSIS 安装版与免安装版；macOS / Linux 构建脚本齐备 |

## 快速开始

### 方式一：桌面安装包

从发布页下载对应平台的安装包即可，无需 Python 环境。Windows 提供安装版（NSIS）与免安装版（portable）两种。

### 方式二：源码运行

需要 Python 3.10+：

```bash
# 克隆后在项目根目录执行
python -m s7sim --config bin/signals.gui.json

# Windows 也可直接运行批处理
bin\run_gui.bat
```

默认会启动 S7 服务端（端口 `102`）、Modbus TCP 从站（端口 `5020`）和 HTTP 控制面（端口 `8080`），并自动打开浏览器界面。加 `--no-browser` 可禁止自动打开。

> **源码运行注意**：`vendor/` 目录内含就地依赖（纯 Python 协议栈），需连同项目根目录一起加入 `PYTHONPATH`，否则 `import s7` 会失败：
>
> ```bash
> # POSIX
> PYTHONPATH=".;./vendor" python -m s7sim --config bin/signals.gui.json
> # Windows PowerShell
> $env:PYTHONPATH = ".;./vendor"; python -m s7sim --config bin/signals.gui.json
> ```
>
> 安装包不受此限制——打包时依赖已被收进后端。

> **特权端口提示**：S7 默认端口 `102` 小于 1024，在 Linux/macOS 上以普通用户启动需要 `sudo` 或能力授权；Windows 无此限制。如需避免，可用 `--s7-port` 或配置改为 1024 以上的端口。

### 命令行参数

```
--config PATH        配置 JSON 路径；不传则用内置默认信号
--s7-port, --port N  S7 监听端口（覆盖配置）
--bind IP            S7 / Modbus 绑定 IP（覆盖配置）
--area-size N        S7 区域字节数（覆盖配置）
--modbus-port N      Modbus TCP 监听端口（覆盖配置）
--modbus-unit-id N   Modbus 单元号，1~247（覆盖配置）
--web-port N         界面 HTTP 端口，0 = 随机端口（覆盖配置）
--web-host HOST      界面监听地址（覆盖配置）
--driver NAME        信号驱动：snap7 / modbus / both（默认取配置）
--no-browser         不自动打开浏览器
--verbose            打印 HTTP 访问日志
--selftest           S7 + Modbus TCP 自检后退出
--list               列出已注册的驱动 / 动作 / 路由后退出
```

## 界面导览

界面顶部有四个页签，参数与控件按页隔离：

| 页签 | 内容 |
|---|---|
| **全部信号** | 全局总览、两协议运行状态与统一启停；不放单协议参数 |
| **S7 · 西门子** | S7 服务端端口、绑定 IP、区域大小与独立启停；S7-1200/1500 的 rack/slot 参考 |
| **Modbus TCP** | Modbus 从站端口、单元号与独立启停 |
| **客户端调试** | 连接真实 PLC，读写信号并查看收发报文；支持多会话 |

「信号矩阵」面板顶部提供折叠工具区：

- **批量读写 / 报文解析**：批量注入、批量读回、Hex 报文解析与构造。
- **AUTO 控制条**：为指定地址启停自动变化规则。

所有协议可同时运行，也可在各自页签独立启停；改动端口后需点「应用配置并重启」才会生效。

## 地址语法

| 协议 | 示例 | 说明 |
|---|---|---|
| S7 | `I0.1` / `Q2.3` / `M10.0` | 输入 / 输出 / 位存储区，格式为 `区域+字节.位` |
| S7 | `DB200.DBX1082.0` | 数据块位地址，格式为 `DB<号>.DBX<字节>.<位>` |
| Modbus | `COIL0` / `DI0` | 线圈 / 离散输入（位） |
| Modbus | `HR0` / `IR0` | 保持寄存器 / 输入寄存器（16 位整数，0~65535） |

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
    "modbus_unit_id": 1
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
| `driver` | `s7` / `modbus` / `both` |
| `server.port` | S7 服务端端口，默认 102 |
| `server.bind_ip` | S7 / Modbus 绑定地址，默认 `0.0.0.0` |
| `server.area_size` | S7 每区字节数，默认 4096 |
| `server.http_port` | 控制面端口，`0` 表示由系统分配随机端口 |
| `server.modbus_port` | Modbus TCP 端口，默认 5020 |
| `server.modbus_unit_id` | Modbus 单元号，1~247 |
| `pulse.*` | 脉冲默认宽度 / 间隔（毫秒）与次数 |
| `signals[]` | 信号表：`addr` 必填，`name` 可选，`value` 为初始 0/1 |

兼容旧版扁平写法：`signals` 也接受 `{ "I0.1": 0, "Q2.3": 1 }` 形式的地址到初始值映射；顶层直接写地址键值对亦可。

## HTTP 控制接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/` | Web 界面 |
| GET | `/api/status` | 运行状态、协议、自动任务、客户端会话、动作用量 |
| GET | `/api/config` | 当前配置 |
| GET | `/api/routes` | 运行时路由清单（含插件注册） |
| POST | `/api/start` | 启动全部协议 |
| POST | `/api/stop` | 停止全部协议 |
| POST | `/api/apply` | 应用配置并重启 |
| POST | `/api/config` | 更新配置 |
| POST | `/api/action/<name>` | 执行内置动作 |
| GET | `/pulse` | 触发脉冲（查询参数形式） |
| GET | `/show` | 查看信号当前值 |

- 所有 `/api/action/*` 的响应统一为 `{"ok": true, "result": {...}}`，业务字段在 `result` 内。
- 信号操作走 `POST /api/action/pulse` 与 `POST /api/action/set`；**没有** `/api/pulse`、`/api/set` 这类路径。
- 桌面壳启动时用 `--web-port 0` 获取随机端口，后端向 stdout 输出 `S7SIM_READY http://127.0.0.1:<port>/` 作为握手信号。

完整字段定义、错误码与对接示例见 `docs/对外接口契约.md`。

## 内置动作

通过 `POST /api/action/<name>` 调用，参数放在 JSON 请求体。

**信号与协议**

| 动作 | 主要参数 | 说明 |
|---|---|---|
| `pulse` | `addr`, `count?`, `width_ms?`, `gap_ms?` | 异步脉冲输出 |
| `set` | `addr`, `value` | 置位（0/1） |
| `protocol_start` / `protocol_stop` | `name` | 启停单个协议（s7 / modbus） |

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
  drivers.py           S7 / Modbus / 双协议驱动
  engine.py            引擎与生命周期
  actions.py           内置动作
  auto.py              自动变化规则
  frame.py             报文解析与构造
  probe.py             客户端调试（真实 PLC 读写）
  server.py            HTTP 控制面与静态界面
  registry.py          扩展注册表
  events.py            事件总线
  web/index.html       单文件 Web 界面
bin/                   默认配置与启动脚本
docs/                  对外契约与选型说明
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

产物输出到 `dist-electron/`，包含安装版与免安装版。

### Ubuntu 免安装版

Ubuntu 版**不冻结 Python 后端**，由 Electron 调用系统 `python3` 启动随包源码，因此目标机器需 Python 3.10+。在具备 Electron Linux 运行时（交叉构建解压产物或 Linux 上 `npm run dist`）后可手工组装：

```bash
python scripts/build_ubuntu_portable.py
```

产物：`dist-ubuntu-portable/S7-Signal-Simulator-0.2.0-ubuntu-x64.tar.gz`

Ubuntu 上运行：

```bash
tar -xzf S7-Signal-Simulator-0.2.0-ubuntu-x64.tar.gz
cd linux-unpacked && ./s7-signal-simulator
```

普通用户无法绑定特权端口 102，程序会自动降级到 1102；如需 102，用 `sudo setcap 'cap_net_bind_service=+ep' $(readlink -f $(which python3))` 授权。详细依赖与排错见包内 `README-UBUNTU.md`。

如需 AppImage / deb，在 Ubuntu 机器上用 Linux 专用配置构建：

```bash
cd electron && npm install
npx electron-builder --config builder.linux.json
```

### 降低 Gitee Release 附件体积

Gitee 单个附件上限 100 MB。未裁剪的 NSIS 安装包约 124 MB，其中 Electron 45 运行时本身占绝大部分（解包后约 379 MB，含 49 MB 语言包）。按以下步骤裁剪：

1. 在 `electron/package.json` 的 `build` 中加 `"electronLanguages": ["zh-CN", "en-US"]`，只保留中英文语言包。完整重新打包后，安装包约 116 MB、免安装版约 105 MB。
2. 如需把附件压到 100 MB 以内，先执行 `npm run pack` 生成 `dist-electron/win-unpacked`，再运行裁剪脚本：

   ```bash
   python scripts/trim_electron_runtime.py dist-electron/win-unpacked
   ```

   脚本会把多余语言包和非必需 Chromium 组件（DXC/D3D 编译器、SwiftShader/Vulkan、ffmpeg、Chromium 许可证页）移到备份目录，不直接删除。然后用裁剪后的目录重建安装包：

   ```bash
   cd electron
   npx electron-builder --prepackaged "<abs>/dist-electron/win-unpacked" --win
   ```

3. 实测裁剪后直接压缩 `win-unpacked` 得到的 7z 包为 97,882,509 字节（约 93 MiB），可稳定作为单个附件上传，用户解压后运行 `S7-Modbus Signal Simulator.exe`：

   ```bash
   electron/node_modules/electron-winstaller/vendor/7z.exe a -t7z -mx=9 -mfb=64 -md=64m release.7z dist-electron/win-unpacked/*
   ```

   portable 免安装版实测在 100–104 MB 之间波动，不宜作为 Gitee 附件；NSIS 安装版约 105–109 MB，仍超限。若必须提供安装包，建议拆分附件或改在其他渠道分发。

> 注意：移出的 Chromium 组件只影响 WebGPU/Vulkan 软渲染等边缘场景，Windows 10/11 常规桌面渲染不受影响。裁剪前请确认目标机器环境。

离线或网络受限时，可复用已有的 Electron 运行时，跳过下载阶段：

```bash
cp -rf dist/s7sim-backend/. dist-electron/win-unpacked/resources/backend/
npx electron-builder --prepackaged "<abs>/dist-electron/win-unpacked" --win
```

## 测试

```bash
PYTHONPATH=".;./vendor" python -m unittest discover -s tests -v
```

测试覆盖地址解析、协议读写、自动变化、批量操作、报文解析与客户端读写回环。也可用 `python -m s7sim --selftest` 做一次 S7 + Modbus 自检。

## 文档

- `docs/对外接口契约.md`：地址语法、配置 schema、HTTP API、动作定义、错误码与对接示例。对接方以此为准。

## 版本历史

| 版本 | 主要内容 |
|---|---|
| 0.2.0 | 双协议同时驱动与独立启停、自动变化规则、批量读写与报文解析、客户端调试；默认 S7 端口对齐到 102 |
| 0.1.0 | 初始版本：S7 虚拟服务端、Web 配置界面、脉冲与置位、事件日志 |

版本号同步定义在 `pyproject.toml` 与 `electron/package.json`，并作为 git tag（`v0.2.0`）标记发布点。

## 许可证

MIT License。详见 `LICENSE`。