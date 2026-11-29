# PLC 信号模拟器独立立项评估

| 项 | 内容 |
|---|---|
| 文档类型 | 立项评估 + 技术选型 + 产品形态对标（非完整 PRD） |
| 版本 | v2.0（v1.0 的"参照物待确认"已作废，本版落实 HslCommunication 对标） |
| 日期 | 2026-11-29 |
| 项目 | `D:/Code_Project/RuoyiProjects/plc-signal-simulator`（独立 git，初始提交 `7a063b8`） |
| 形态参照 | **HslCommunicationDemo**（胡工 / dathlin，胡工科技） |
| 关联项目 | `plc-probe`（Java 单文件 S7 客户端诊断工具） |
| 状态 | P0 拆仓完成；P1 契约固化完成（`docs/对外接口契约.md` v1.3）；P2 已完成"模拟数据自动变化""批量读写+报文解析""客户端调试"三个方向，剩余补协议（三菱/欧姆龙）按需排期 |

---

## 一、一句话结论

**项目独立已完成，语言不必统一，形态对标 HslCommunicationDemo。**

v1.0 的"不做 Java 版"原本基于"Java 生态缺对等 S7 Server 库"的推测；本次核实 HslCommunication 后得到**硬证据**——它自己的 Java 版与 Python 版都是 .NET 版的阉割版，官方原文明确写着"removed all the server function code / removes all server function codes"，**只保留部分客户端功能**。也就是说：走 Java 对齐技术栈，拿到的恰恰是一个没有虚拟 PLC 能力的残版；要保住核心能力只能自研 S7 协议栈服务端，属于净投入。结论不变，依据升级。

---

## 二、现状盘点（已落地，非计划）

| 维度 | 现状 |
|---|---|
| 归属 | 已从 `xcmgtj-les/script/scripts/` 拆出，独立 git 仓库 `plc-signal-simulator`，初始提交 `7a063b8` |
| 定位 | 伪装成 PLC（S7 Server + Modbus TCP 从站），给上游系统喂信号 |
| 代码规模 | 自有业务代码 ~2100 行（10 个模块 + Web UI 686 行），含 vendor 约 2.5 万行 / 69 文件 |
| 协议底座 | vendor 纯 Python Snap7（含 Server，~19k 行）+ 自研 Modbus 从站（239 行） |
| 能力 | 双协议同时驱动、每页独立启停、脉冲/置位、事件日志、配置导入导出、插件扩展点 |
| 分发 | Electron 壳 + PyInstaller 后端，Windows NSIS/portable 安装包 ~120MB，跨平台脚本齐备 |
| 验证 | 15 项单测通过、冻结 exe 握手与全 API 实测通过、安装包重打包验证 |

**与 `plc-probe` 的关系**：`plc-probe` 是 Java 单文件命令行工具，做**无限轮询抓信号**（读 I/Q/M/DB、标记上升沿），适合现场快速确认「PLC 通不通、信号在哪个地址、按下去变不变」；本项目的客户端调试页签做**界面化点对点读写**（多会话、S7+Modbus、收发记录），不替代轮询场景，也不做上升沿统计。此外本项目核心仍是「扮成 PLC 让上游来读」的虚拟服务端——客户端调试只是 P2 补齐的第二能力。共用地址语法约定，各自独立仓库。

---

## 三、参照物核实：HslCommunication

### 3.1 它是什么

胡工（Richard.Hu / dathlin）的工业通信中间件，`github.com/dathlin/HslCommunication`，官网 `hslcommunication.cn` / `hsltechnology.cn`。核心是一套 .NET 通信库，**Demo 程序本身就是"多协议虚拟 PLC + 客户端调试"一体工具**——这正是用户所说"胡工那样的工具类"的具体形态。

- 协议覆盖：西门子、三菱、欧姆龙、罗克韦尔/AB、基恩士、台达、倍福、松下、汇川、富士、永宏、施耐德、Modbus，以及机器人、MQTT、WebSocket、Redis 等。
- 服务端能力：`SiemensS7Server`（官方说明为"模拟 1200 PLC"的虚拟服务器）、`ModbusTcpServer` 等，Demo 里叫 **S7 Virtual Server**。
- 调试能力：单数据读写、批量读取 + 报文解析 + 批量回写、变量表格监控、模拟数据自动变化。
- 三套 Demo：C# WinForms（功能最全）、Java Swing、Python PyQt。

### 3.2 三个决定性事实

| # | 事实 | 对本项目的影响 |
|---|---|---|
| F1 | **Java 版 / Python 版是阉割版**：官方 README 原文 "removed all the server function code" / "removes all server function codes"，仅保留部分客户端功能 | 直接否决"为对齐 Java 而重写"——Java 版没有虚拟 PLC 能力；这也解释了为什么我们自研的 Python 引擎反而具备 Server 能力 |
| F2 | **S7 Virtual Server 只在 C# 版**（`SiemensS7Server`，模拟 S7-1200） | 对标对象是 C# Demo 的形态，不是 Java 版；语言与核心能力强绑定 |
| F3 | **非免费开源**：源码商用需公对公签约采购，试用授权 8 小时限制 | 排除"直接拿 HslCommunication 当内置库"的捷径；自研路线的可控性反而是优势 |

### 3.3 产品形态对标

| 能力 | HslCommunicationDemo | 本项目 plc-signal-simulator | 判断 |
|---|---|---|---|
| 虚拟 PLC 服务端 | S7-1200 / Modbus / 三菱 / 欧姆龙等 10+ | S7 / Modbus TCP | 已有；协议数量是差距，按需扩 |
| 客户端调试（读写真实 PLC） | 有 | 有：S7 / Modbus 多会话点对点读写 + 收发记录 | 已补齐（P2）；命令行轮询场景仍由 `plc-probe` 承担 |
| 模拟数据自动变化 | 有 | 有：方波 / 递增 / 随机（P2） | 已补齐 |
| 批量读写 + 报文解析 | 有 | 有：批量注入/读回 + Modbus/S7comm 帧解析回灌（P2） | 已补齐 |
| 多品牌协议覆盖 | 全 | 2 | **不盲目追平**，按 LES 联调实际需要扩 |
| 源码可控 / 授权成本 | 商业授权 | 自研，无授权费 | 本项目优势 |
| 跨平台分发 | C# Demo 为主 | Windows 安装包 + macOS/Linux 脚本 | 相当 |

**产品判断**：HslCommunication 是多年积累的商业通用库，"协议全覆盖"不是我们的目标。本项目聚焦 LES 联调场景需要的协议与信号行为，保持小而可控；形态（多页签、每协议独立启停、可视化监控、日志）对标即可。

---

## 四、技术选型：要不要做 Java 版

### 4.1 方案对比（v2.0 依据更新）

| 方案 | 实现成本 | 技术栈对齐 | 核心能力（S7 Server） | 风险 | 综合评价 |
|---|---|---|---|---|---|
| A. 保留 Python 引擎，独立项目（**已执行**） | 低 | 通过协议/HTTP 接口对齐 | 完整保留 | 低 | 唯一合理选择 |
| B. Python 引擎 + Java 壳（Java 只做启动/管理） | 中 | 表面对齐 | 保留 | 中：多一层维护 | 仅当"必须有 Java 入口"时选 |
| C. 全 Java 重写 | 高 | 完全对齐 | **现成 Java 版无此能力，须自研协议栈** | 高 | **否决**：净投入且砍掉核心能力 |

### 4.2 推荐与理由

- 维持 A。技术栈对齐落在**接口契约层**（S7/Modbus 协议 + HTTP 控制 API），上游 Java/LES 通过标准协议对接，本就语言无关。
- F1/F2 是硬证据：连参照物 HslCommunication 的 Java 版都砍掉了 Server 能力，说明"Java 生态现成方案可平替"这条路径不存在。

### 4.3 重启评估的触发条件（满足任一再 spike）

- 明确要求模拟器作为 Maven 依赖 / 测试框架内嵌运行，无法走网络协议；
- 或 LES 侧需要直接调用模拟器的内存态 API；
- 或团队决定全面弃用 Python 工具链。

届时先做 2~3 天 S7 Server 可行性 spike（自研协议栈 or 带本地库的 snap7 绑定），验证后再投。

---

## 五、决策记录

| 问题 | 拍板结果 |
|---|---|
| "胡工那样的工具类"指什么 | **HslCommunicationDemo**：多协议虚拟 PLC + 客户端调试一体的带界面工具 |
| "对齐 Java 技术栈"真实诉求 | 顺口一提，非硬性要求；结论为不做 Java 版，接口层对齐即可 |
| 独立项目托管形态 | 先本地独立目录 + 独立 git，暂不推远端；LES 侧留跳板说明 |
| 最终产品形态 | 保留 Python 引擎，多协议扩展的桌面工具；形态对标 HslCommunicationDemo，不追求协议全覆盖 |

---

## 六、依赖就绪度

| 依赖项 | 所属 | 就绪状态 | 分级 | 影响/替代 |
|---|---|---|---|---|
| Python 3.10+ 运行环境 | 工具自身 | 已就绪 | 可绕过 | 已打包独立 exe |
| Electron/PyInstaller 打包链 | 工具自身 | 已就绪 | 可绕过 | 安装包已产出验证 |
| 形态参照（HslCommunicationDemo） | 外部 | **已就绪（v2.0 完成核实）** | — | 对标结论见第三节 |
| 直接采购 HslCommunication 商用授权 | 外部 | 未选 | 可绕过 | 非免费开源，自研路线不需要 |
| LES 侧对接方式 | LES | 未定义 | 并行 | 按标准协议对接，不阻塞 P1 |

---

## 七、风险与遗留

| 编号 | 风险 | 等级 | 应对 |
|---|---|---|---|
| RK-01 | ~~最终形态参照不明导致返工~~ | 已关闭 | HslCommunicationDemo 已核实，v2.0 落地 |
| RK-02 | Java 重写诉求被低估，中途反复 | 低 | F1/F2 硬证据 + 触发条件已明确 |
| RK-03 | 拆分后 LES 侧历史引用失联 | 低 | 跳板 README 已留；源残留待手动删除 |
| RK-04 | 打包体积大（~120MB）影响分发 | 低 | 非本期范围 |
| RK-05 | 盲目对标"协议全覆盖"导致范围失控 | 中 | 第三节产品判断：按 LES 实际需求扩协议 |

---

## 八、下一步

1. **P1 契约固化（已完成）**：`docs/对外接口契约.md` v1.0——地址语法、信号表 schema、10 个内置路由 + 4 个动作、错误码、`S7SIM_READY` 握手、对接流程示例，全部经真实后端实测。过程中修正 README 错误路由（原列 `/api/pulse`、`/api/set` 实际不存在），并明确 `value`（配置初始值）与 `current`（运行时值）的语义差异。
2. **P2 按需演进**：
   - **已完成：模拟数据自动变化**——`s7sim/auto.py` + 3 个动作（auto_start/auto_stop/auto_list）+ status.auto_tasks + Web 控制条。三种规则（toggle/counter/random），寄存器值域 0~65535，24 项测试全过并真实后端实测。过程中修复驱动读取缺陷：寄存器 `current` 原被布尔化，现返回真实整数。
   - **已完成：批量读写 + 报文解析**——`s7sim/frame.py` + 4 个动作（batch_set/batch_get/frame_parse/frame_build）。批量注入支持原子/非原子两种模式；报文解析支持 Modbus TCP 全功能码与 S7comm 读/写区域（ANY 指针位地址解码，兼容 snap7 小端与标准大端），可将解析出的写操作批量回灌。S7 报文样例经真实 snap7 客户端↔本项目 S7 Server TCP 代理实抓验证；39 项测试全过。契约升级 v1.2。
   - **已完成：客户端调试**——`s7sim/probe.py` + 6 个动作（probe_connect/disconnect/read/write/list/frames）+ 界面第 4 页签。S7 用 vendored snap7 Client、Modbus 用自研 TCP 主站，支持多会话、读写、报文/数据收发记录。与 `plc-probe` 边界明确：后者做命令行轮询抓信号（上升沿标记），本工具做界面化点对点读写调试，互不替代。会话独立于服务端生命周期（配置重建/全部停止不清理）。44 项测试全过并真实后端 HTTP 端到端实测（自连 S7=1102/Modbus=5020，写读回一致）。契约升级 v1.3。
   - **待排期**：补协议（三菱/欧姆龙）。按 LES 实际联调需求立项验证——LES 用 S7，实际相关性低。
3. **遗留清理**：手动删除 `xcmgtj-les/script/scripts/s7-signal-sim/` 残留构建产物（~121MB，`app.asar` 被锁定，自动清理失败）。

---

> 本方案为产品设计参考。HslCommunication 的授权与商用条款以胡工科技官方说明为准；本项目不集成其代码，仅参考产品形态。
