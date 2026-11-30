# Signal Forge 文档索引

| 文档 | 内容 | 主要读者 |
|---|---|---|
| [README](../README.md) | 产品定位、快速开始、功能、配置、接口摘要、版本历史 | 所有人 |
| [对外接口契约](对外接口契约.md) | 地址语法、配置 schema、HTTP API、动作与错误码、握手协议 | 上游系统 / 自动化测试 |
| [前端设计](前端设计.md) | 视觉令牌、布局断点、组件、交互约定与验收方式 | 前端 / 设计 |
| [打包发布](打包发布.md) | 命名约定、版本同步、Windows/Linux 构建、体积控制、发版清单 | 构建 / 发布 |
| [UI 设计稿](prototype/signal-forge-ui-v2.html) | 8 屏交互原型，`#screen=1..8` 深链，双击可开 | 设计 / 评审 |
| [旧版原型](prototype/plc-toolbox.html) | 「PLC 工具箱」阶段的历史稿，仅存档 | 历史参考 |

## 命名与版本的唯一来源

- 产品名、包名、appId、产物名：`electron/package.json` 的 `build` 段；说明见[打包发布](打包发布.md)。
- 版本号：`pyproject.toml`、`s7sim/__init__.py`、`electron/package.json`、`electron/package-lock.json` 四处同步。
- 运行时接口：`GET /api/routes` 是路由权威列表；文档与代码冲突时以源码与运行时为准，并回写契约文档。

## 维护约定

- 契约变更（地址、配置字段、HTTP 路由、动作、握手）必须升版本并同步[对外接口契约](对外接口契约.md)。
- 界面结构或视觉令牌变更同步[前端设计](前端设计.md)，并重新生成 `docs/screenshots/`。
- 构建参数变更同步[打包发布](打包发布.md)的命名约定表。
- 文档内不写公司名、内网地址或个人信息；示例统一使用 `127.0.0.1`。
