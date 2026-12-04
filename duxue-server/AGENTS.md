# 读学 Server — Agent 导航

仓库根 [AGENTS.md](../AGENTS.md) 的铁律在这里继续有效。本文件只写服务端特有的归属和验收，不复述设计。

## 改动先对上唯一设计

| 要改的东西 | 先读 |
|---|---|
| Workflow 节点与边、Agent / Gate / Tool 定义、Prompt、模型参数、工具绑定、执行次数上限 | [Agent 与 Workflow 配置设计](../docs/technical/design-agent.md) |
| 草稿、校验、发布、回滚、隔离调试 | [配置管理台设计](../docs/technical/design-admin.md) |
| 本机怎么加载配置、离线评测冻结哪一版、单测夹具怎么更新 | [配置入口](agent_specs/README.md) |
| 当前运行图长什么样 | [现状流程图](../docs/technical/agent-flow-current.md)。它是导出视图，不是配置来源 |
| 分层、表、API、队列、测试目录 | [服务端设计](../docs/technical/design-server.md)；Context 清单以 [DDD 概览](../docs/technical/ddd-overview.md) 为准 |
| 某个 Context 的业务不变量 | 下表对应的 `domain-*.md` |
| 答疑质量、数据集、发布阈值 | [离线评测设计](../docs/technical/eval-offline.md) |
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
| Memory | [domain-memory.md](../docs/technical/domain-memory.md) |
| 行为观察 | [domain-behavior.md](../docs/technical/domain-behavior.md) |

动手前先读 [.agent/notes/00-index.md](../.agent/notes/00-index.md) 里对应笔记。平台、配置加载和模型环境的决策记在 [platform.md](../.agent/notes/platform.md)，领域决策记在该领域笔记。

## 配置和代码各管什么

流程和可编辑配置的修改以 [design-agent.md](../docs/technical/design-agent.md) 为准，尤其是文首[配置铁律](../docs/technical/design-agent.md#配置铁律)。Admin 数据库是 Workflow、Agent、Gate、Tool 的唯一编辑入口。改本地 JSON、仓库夹具或运行缓存，都不能当作配置已交付。

代码继续持有这些，不能放进可编辑配置：

- `agent_specs/contracts.json`、`schemas/` 和 Python 契约校验器
- 已注册的处理器、条件函数、Context Builder
- 必经门禁、失败安全、执行次数和工具授权的上限
- 领域不变量、事务和写入权。Workflow 编排用例，不代替用例

模型输出只是候选。答案保护、越权和已确认业务事实仍由代码强制。Prompt 写通用规则；不为单道评测题或线上单题追加具体题目、字词或特例。开放语义交给模型或独立 Judge，不用关键词或正则裁决。

`AI_MODEL_OVERRIDES` 已停用。模型名在 Admin 发布包里改；端点、密钥和总开关留在环境变量。

## 代码放哪

生产代码只在 `app/`：`api` 接入，`application` 编排，`contexts/*/domain` 放不变量，`infrastructure` 放数据库、模型和外部适配，`workers` 只调用 application。`app/agent_specs/` 是运行时契约和加载，不是第二份可编辑流程。

`app/application/` 各子目录硬边界（新增代码必须对号入座，不得混放）：

- `commands/`：单次状态写入用例（含事务、幂等与乐观锁），不写多步模型编排
- `queries/`：只读视图组装与列表查询，严禁产生写入副作用
- `workflows/`：具体业务场景的多步模型/工具/门禁编排（如解题、答疑、批改、备课、创作、MathStage 生成），只产出经过校验的结果或草稿，不管跨事务持久状态机
- `process_managers/`：跨 Context、跨事务的持久状态机与总调度（管理 `Run`/Checkpoint/CAS 写回/派单，如 `companion_coordinator`、`mentor_courseware_orchestrator`），不写具体业务的 Prompt 或推理细节
- `tools/`：供模型调用的原子确定性工具或受控外部工具处理器（无业务流程编排）
- `agent/`：统一 Agent 编排底座（`EduAgentOrchestrator`、代码级 `RolePolicy`、Skill/Tool 注册目录与安全门禁），不放具体业务场景的写作实现
- `ports/`：应用层对基础设施/外部能力的抽象接口（Protocol/DTO），零实现逻辑

一个 path 只注册一次。共享 HTTP 辅助放 `app/api/v1/common.py`，应用装配只在 `bootstrap`。标注了 `LEGACY / DO NOT EXTEND` 的路由模块仅维持存量客户端兼容，严禁在其中新增字段、端点或新业务能力。

## 怎样算改完

行为变更带测试，用 `duxue-server/.venv` 里的 Python 和 pytest 跑相关用例。持久化结构还要按 [数据库与联调验收](README.md#数据库与联调验收) 核对 `.env` 指向的 PostgreSQL；SQLite 或一次性测试库通过，不能当作联调库已迁移。

Agent 配置变更的验收是 Admin 回读，加上实例加载回执里的 draft 或 release ID、revision 和 digest。需要新夹具时，先在 Admin 保存并校验，再按该版本导出到 `tests/fixtures/`。部署前跑 `python -m app.agent_specs preflight`。
