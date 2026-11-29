# PLC Signal Simulator

跨平台的工业信号模拟器，把自己伪装成 PLC（S7 Server + Modbus TCP 从站），给上游系统喂信号，用于联调、自动化测试与现场问题复现。独立项目，与任何业务系统解耦。

## 能力

- **双协议同时驱动**：S7（I/Q/M/DB 区）与 Modbus TCP（线圈 / 离散输入 / 保持 / 输入寄存器）可独立启停。
- **信号操作**：脉冲（pulse）、置位（set）、配置导入导出、事件日志。
- **自动变化**：方波翻转 / 递增计数 / 范围随机，按周期持续更新信号（计数与随机仅支持 HR/IR 寄存器）。
- **批量读写与报文解析**：批量注入/读回多地址；粘贴 Modbus TCP / S7comm Hex 请求帧自动解析，并可将写操作批量回灌到模拟器。界面"信号矩阵"面板顶部的「批量读写 / 报文解析」折叠区提供全部操作。
- **客户端调试**：主动连接**真实 PLC** 做点对点读写（S7 用 rack/slot，Modbus 用 unit_id），支持多会话、报文/数据收发记录。界面第 4 个页签「客户端调试」。与 Java 版 `plc-probe` 分工：那个做命令行轮询抓信号，这里做界面化读写调试；本工具既是虚拟 PLC 服务端，也是真实 PLC 客户端。
- **界面**：浏览器 UI（单文件 HTML，无外部 CDN），三页签（全部 / S7 / Modbus），底部固定可折叠日志。
- **扩展**：驱动 / 动作 / HTTP 路由统一注册表，支持 entry point 插件。
- **分发**：Electron 壳 + PyInstaller 后端，Windows NSIS / portable 安装包；macOS / Linux 脚本齐备。

## 快速开始

```bash
# 源码运行（需 Python 3.10+）
python -m s7sim --config bin/signals.gui.json

# 或 Windows 批处理
bin\run_gui.bat

# 单元测试（vendor 是就地依赖，需加入 PYTHONPATH）
PYTHONPATH=".;./vendor" python -m unittest discover -s tests -v
```

> 从源码运行时必须把项目根目录和 `vendor/` 一起加入 `PYTHONPATH`（Windows 下用分号分隔写成绝对路径也可），否则 `import s7` 会失败。安装包不受影响——PyInstaller 已把 vendor 打进后端。

源码运行会用默认端口启动 S7 Server（默认 102，1024 以下端口在 Linux/macOS 需 root/管理员权限，Windows 无需）与 HTTP 控制面。

## 分发包

`dist-electron/` 下的安装包是发布产物（已加入 `.gitignore`，不入库）：

- `S7-Modbus Signal Simulator Setup 0.2.0.exe` — NSIS 安装版
- `S7-Modbus Signal Simulator 0.2.0.exe` — 免安装 portable 版

重新构建：

```bash
python scripts/build_backend.py --clean     # 冻结后端
cd electron && npm install && npm run dist  # 生成安装包
```

离线/网络受限时，可先同步后端到已有 unpacked 目录，再走 `--prepackaged` 跳过 Electron 下载阶段：

```bash
cp -rf dist/s7sim-backend/. dist-electron/win-unpacked/resources/backend/
env -u ELECTRON_RUN_AS_NODE npx electron-builder --prepackaged "<abs>/dist-electron/win-unpacked" --win
```

## 地址语法

| 协议 | 示例 | 说明 |
|---|---|---|
| S7 | `I0.1` / `Q2.3` / `M10.0` | 输入 / 输出 / 位存储区 |
| S7 | `DB200.DBX1082.0` | 数据块位地址 |
| Modbus | `COIL0` / `DI0` / `HR0` / `IR0` | 线圈 / 离散输入 / 保持 / 输入寄存器 |

## HTTP 控制接口

`GET /` · `GET /api/status` · `GET /api/config` · `GET /api/routes` · `POST /api/start` · `POST /api/stop` · `POST /api/apply` · `POST /api/config` · `POST /api/action/<name>` · `GET /pulse` · `GET /show`

信号操作统一走 `POST /api/action/pulse` 与 `POST /api/action/set`（**没有** `/api/pulse`、`/api/set`）。Electron 启动用随机端口（`--web-port 0`），后端向 stdout 输出 `S7SIM_READY http://127.0.0.1:<port>/` 作为握手信号。

**完整对外契约（地址语法 / 配置 schema / API / 错误码 / 对接示例）见 `docs/对外接口契约.md`。**

## 相关项目与形态参照

- `plc-probe`（Java 单文件 S7 客户端诊断工具）：命令行轮询抓真实 PLC 信号、标记上升沿；本项目除「扮成 PLC 让上游来读」外，也有自己的客户端调试页签做界面化点对点读写。二者定位不同（现场诊断 vs 联调调试）、各自独立，共用地址语法约定。
- **HslCommunicationDemo**（胡工科技）：产品形态参照——多协议虚拟 PLC + 客户端调试一体的桌面工具。注意其 Java/Python 版均为阉割版（官方明确移除了全部 Server 功能），S7 Virtual Server 只在 C# 版；源码非免费开源，本项目不集成其代码，仅参考形态。

## 文档索引

- **对外接口契约**：`docs/对外接口契约.md` v1.4 —— 地址语法、配置 schema、HTTP API、自动变化规则、批量读写与报文解析、客户端调试（主动连真实 PLC）、错误码、对接示例。LES / 测试侧对接以此为准。
- **立项与技术选型**：`docs/立项评估-PLC信号模拟器独立项目.md` v2.0 —— 结论：项目独立、语言不必统一，**不做 Java 版**（连参照物 HslCommunication 的 Java 版都没有虚拟 PLC 服务端能力，走 Java 等于砍掉核心能力）；技术栈对齐落在 S7/Modbus 协议与 HTTP API 契约层。
