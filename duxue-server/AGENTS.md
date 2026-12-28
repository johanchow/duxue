# 读学 Server — Agent 导航

仓库根 [AGENTS.md](../AGENTS.md) 的铁律在这里继续有效。本文件只写服务端特有的归属和验收，不复述设计。

## 改动先对上唯一设计

| 要改的东西 | 先读 |
|---|---|
| 主循环、Git Skill、`@tool` 定义、2 个专业流程、Prompt、模型参数、显式审核与预算控制 | [Agent 运行时与配置设计](../docs/technical/design-agent.md) |
| 草稿、校验、发布、回滚、模型与分档策略管理 | [配置管理台设计](../docs/technical/design-admin.md) |
| 本机怎么加载配置、单点独立调试、离线评测冻结哪一版、单测夹具怎么更新 | [配置入口](agent_specs/README.md) |
| 专业流程运行图长什么样 | [Agent 设计 §三](../docs/technical/design-agent.md#三两个代码定义的专业流程)（`problem.solve_and_verify` 与 `courseware.create_or_revise`） |
| 分层、表、API、队列、测试目录 | [服务端设计](../docs/technical/design-server.md)；Context 清单以 [DDD 概览](../docs/technical/ddd-overview.md) 为准 |
| 某个 Context 的业务不变量 | 下表对应的 `domain-*.md` |
| 答疑质量、数据集、发布阈值 | [离线评测设计](../docs/technical/eval-offline.md) |
| Memory 质量保证、虚拟学生与评测门禁 | [Memory 质量保证设计](../docs/technical/eval-memory.md) |
| 启动、迁移、联调库 | [服务端 README](README.md) |

| Context | 设计 |
|---|---|
| Companion 入口、Thread / Run | [domain-companion.md](../docs/technical/domain-companion.md) |
| 主动专注挑战（Sprint） | [domain-study.md](../docs/technical/domain-study.md) |
| Study | [domain-study.md](../docs/technical/domain-study.md) |
| Tutoring 教学事实与答案保护 | [domain-tutoring.md](../docs/technical/domain-tutoring.md) |
| 解题与辅导分链路 | [domain-problem-solving.md](../docs/technical/domain-problem-solving.md) |
| 回答形状与配图 | [domain-tutoring-presentation.md](../docs/technical/domain-tutoring-presentation.md) |
| Evaluation | [domain-evaluation.md](../docs/technical/domain-evaluation.md) |
| Curriculum（公共课标图谱） | [domain-curriculum.md](../docs/technical/domain-curriculum.md) |
| Memory | [domain-memory.md](../docs/technical/domain-memory.md) |
| 行为观察 | [domain-behavior.md](../docs/technical/domain-behavior.md) |

动手前先读 [.agent/notes/00-index.md](../.agent/notes/00-index.md) 里对应笔记。平台、配置加载和模型环境的决策记在 [platform.md](../.agent/notes/platform.md)，领域决策记在该领域笔记。

## 配置和代码各管什么

流程和可编辑配置的修改以 [design-agent.md](../docs/technical/design-agent.md) 为准，尤其是文首[配置铁律](../docs/technical/design-agent.md#配置铁律)。Admin 数据库是可编辑策略的唯一入口。解题和互动课件拓扑由 [professional.py](app/agent_specs/professional.py) 导出，Admin 只读。改本地 JSON、仓库夹具或运行缓存，都不能当作配置已交付。

代码继续持有这些，不能放进可编辑配置：

- `agent_specs/contracts.json`、`schemas/` 和 Python 契约校验器
- 已注册的处理器、条件函数、Context Builder
- 必经门禁、失败安全、执行次数和工具授权的上限
- 领域不变量、事务和写入权。Workflow 编排用例，不代替用例

模型输出只是候选。答案保护、越权和已确认业务事实仍由代码强制。Prompt 写通用规则；不为单道评测题或线上单题追加具体题目、字词或特例。开放语义交给模型或独立 Judge，不用关键词或正则裁决。

`AI_MODEL_OVERRIDES` 已停用。模型名在 Admin 发布包里改；端点、密钥和总开关留在环境变量。

## 代码放哪

生产代码只在 `app/`：`api` 接入，`agent_runtime` 提供纯 Agent 运行引擎，`application` 做业务编排与用例，`contexts/*/domain` 放纯领域不变量，`infrastructure` 放数据库、模型和外部适配，`workers` 只调用 application。完整分层与单向依赖铁律见 [design-agent.md §2.1](../docs/technical/design-agent.md#21-运行架构引擎--图纸--业务积木) 与 [design-server.md §1](../docs/technical/design-server.md#一系统分层架构与目录结构)。

各核心目录硬边界（新增与重构代码必须对号入座，不得混放）：

- `app/agent_runtime/`：纯 Agent 运行时内核（零业务逻辑，严禁 import `contexts/*` 或 `application/tools/*`），统一持有 `primitives.py`（`AgentResult` / `ToolResult` + `ToolErrorCode` / `GateVerdict` + `GatePolicy`）、`loop.py`、`graph.py`、`gates.py`、`registry.py`、`trace.py` 与 `config_plane/`（Admin 快照加载、Schema 校验与调试沙箱；不是第二份可编辑流程）
- `app/application/agent_entry/`：对话总控台（`Coordinator`）与代码锁定的 `RolePolicy`（鉴权、FocusGuard、角色白名单裁剪、装配并驱动 `agent_runtime/loop.py`）
- `app/application/tools/`：注册表和可调用入口。原子工具在 `atomic/`，专业流程在 `workflows/`。业务审核在 `application/gates/`，其余应用服务在 `application/services/`。详见 [Agent 设计](../docs/technical/design-agent.md)。
- `app/application/commands/`：单次短事务状态写入用例（含事务、幂等与乐观锁），不写多步模型编排
- `app/application/queries/`：只读视图组装与列表查询，严禁产生写入副作用
- `app/application/ports/`：应用层对基础设施/外部能力的抽象接口（Protocol/DTO），零实现逻辑
- `app/contexts/<domain>/domain/`：纯业务聚合根与领域值对象（如 `ArtifactWorkspace` 的 `DeliveryGrade` / `ReviewWarningCode` / `ProductionFailureReason`），零 AI/框架依赖

现有 `tutor_loop.py` 和 `tutoring_workflow.py` 只做既有行为维护与职责拆分。新增教学场景的归属与验收见[同步答疑的维护入口](../docs/technical/design-agent.md#同步答疑的维护入口)。

Skill 指引维护在 `application/skills/<name>/SKILL.md`。工具参数与 `@tool` 放在处理函数所在文件，Schema 从类型生成。新增工具须在 `application/tools/registry.py` 的 `handlers()` 注册，专业流程的拓扑从代码导出。模型可见权限仍由角色和 Skill 共同约束。

一个 path 只注册一次。共享 HTTP 辅助放 `app/api/v1/common.py`，应用装配只在 `bootstrap`。标注了 `LEGACY / DO NOT EXTEND` 的路由模块仅维持存量客户端兼容，严禁在其中新增字段、端点或新业务能力。

## 怎样算改完

行为变更带测试，用 `duxue-server/.venv` 里的 Python 和 pytest 跑相关用例。持久化结构还要按 [数据库与联调验收](README.md#数据库与联调验收) 核对 `.env` 指向的 PostgreSQL；SQLite 或一次性测试库通过，不能当作联调库已迁移。

单项调试见[独立调试与慢请求定位](../docs/technical/design-agent.md#独立调试与慢请求定位)。Agent 配置变更的验收是 Admin 回读，加上实例加载回执里的 draft 或 release ID、revision 和 digest。需要新夹具时，先在 Admin 保存并校验，再按该版本导出到 `tests/fixtures/`。部署前跑 `python -m app.agent_specs preflight`。

凡涉及 Admin 配置驱动的新架构（新契约、新路由、新 Prompt），**单测全绿不算完成**：验收必须核对当前测试环境 Active Release 零 `contract_drift`（`detect_contract_drift` 返回空），并在真实入口跑通 1 条样本，确认 Trace 属性（如 `courseware.template_hit`、`courseware.used_shell_kit` 与生效契约版本）真实命中新路径。
