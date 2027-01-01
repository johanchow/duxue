# Agent 运行时与配置设计

> 唯一事实源 · 合并替代原 `agent-flow-current.md` 与 `proposal-edu-agent-runtime.md`。配置入口见 [目录说明](../../duxue-server/agent_specs/README.md)，管理台协议见 [Admin 设计](design-admin.md)。
> 关联：[项目 DDD 约定](../../.cursor/skills/domain-driven-design/SKILL.md) · [Conversation 与编排](domain-conversation.md) · [模型组件注册表](../../duxue-server/app/infrastructure/ai/components.py)

**核心定位**：**一个主循环、五个场景 Skill、按需组合的原子 Tool、两个代码定义的专业流程 Tool。** 主 Agent 负责推进用户目标，Skill 提供场景方法，Tool 执行操作，领域策略与显式审核决定哪些事实成立、哪些内容可以交付。

---

## 配置铁律

**四权分立，单一事实源**：

| 关注点 | 唯一事实源 | 说明 |
| --- | --- | --- |
| **业务逻辑与契约**（Skill `SKILL.md`、`@tool` 声明与实现、2 个专业流程拓扑、权限上限、显式审核、领域命令） | **Git 代码** | 改指引、加工具、改流程拓扑走代码 PR；运行时不扫描未知脚本，也不允许配置放宽权限或关闭硬门禁 |
| **模型与可调策略**（模型名、Prompt、Thinking 档位、超时与输出上限、T0/T1/T2 分档参数、受限工具收紧） | **Admin 数据库** | 在 `agent_drafts.bundle` 编辑，发布为不可变 `agent_releases.bundle`，按环境固定生效快照 |
| **单点能力验证**（单模型、单 Tool、单 Gate） | **本地调试 CLI** | `python -m app.agent_specs.debug_unit`，复用真实业务拼装与审核函数 |
| **运行耗时、链路、成本与审核裁决** | **Langfuse / OpenTelemetry** | 统一通过 OTLP 上报，Admin 只提供直跳链接，不自建 Trace 查看器或抽样表 |

- **改可编辑配置**：从 Admin 读取当前草稿和 revision，增量保存后回读核对；生产与日常联调直接读取 Admin 发布包或工作草稿（`working-draft`）。
- **本地快照**：单元测试、离线复现和单组件调试可显式指定 Admin 导出的快照；加载前验证完整性与摘要，不能改本地文件冒充发布配置。
- **Prompt 通用性原则**：严禁为修补单道评测题或线上单题写入具体题目、字词或特例；遇到局部失误先抽象为跨题型通用原则，再用离线评测验证泛化效果。

---

## 一、运行架构与分层边界

### 2.1 运行架构：引擎 · 图纸 · 业务积木

服务端 Agent 与专业流程严格按**接口、应用编排、纯运行内核、专业能力、领域模型、基础设施**分层（物理目录映射见 [design-server.md](design-server.md#一系统分层架构与目录结构)）：

- **`agent_runtime/`（纯引擎 · 零业务逻辑）**：持有 `primitives.py`（`AgentResult` / `ToolResult` + `ToolErrorCode` / `GateVerdict` + `GatePolicy`）、`loop.py`（`EduAgentOrchestrator` 主循环）、`gates.py`（`GateRunner` 路由与写前策略检查）、`registry.py`（`ToolExecutor` 与注册表）、`tool_definition.py`（`@tool` 装饰器）、`budget.py`（`TurnBudget`）、`read_batch.py`（只读并发池）与 `trace.py`。**严禁 import 任何 `contexts/*` 或 `application/tools/*`**。
- **`application/agent_entry/`（总控台）**：`companion_coordinator.py`、`turn_runner.py`、`ward_turn.py`、`ward_delivery.py`、`adult_turn.py` 与代码锁定的 `role_policy.py`——负责鉴权、短事务命令幂等、角色权限裁剪、装配并驱动 `loop.py` 及结果交付。
- **`application/skills/`（场景方法 · Git 维护）**：5 个标准 `<name>/SKILL.md` 目录，通过 `catalog.py` 读取 YAML 元数据与 Markdown 正文。
- **`application/tools/`（工具积木）**：`atomic/` 存放原子工具，`workflows/` 仅存放 `problem_solving` 与 `courseware` 两个代码定义的专业流程，`registry.py` 与 `catalog.py` 负责显式绑定与 Schema 导出。
- **`application/gates/` 与 `application/services/`（显式业务审核与服务）**：`gates/` 持有 `delivery.py`（学生纯文本快审）、`exit_checks.py`（独立泄露审）、`math_verification.py`（算术复算账本）与 `observation.py`（审核埋点）；`services/` 承载答疑、创作、工作台、观察与实时通话服务。
- **`contexts/*/domain/`（纯业务领域 · 零 AI 依赖）**：聚合根与不变量，写操作一律经 `application/commands/` 短事务提交。

```mermaid
flowchart TB
  subgraph IF["接口层 · Interface"]
    direction LR
    I1["对话与材料入口<br/>api/v1/agent.py"] ~~~ I2["进度与结果查询<br/>api/reply_events.py"] ~~~ I3["异步消费与定时<br/>workers/"]
  end
  subgraph APP["应用层 · Application"]
    PM["总控台与角色策略<br/>application/agent_entry/"]
    CTX["上下文组装与授权查询<br/>application/queries/"]
    RT["纯执行内核<br/>agent_runtime/loop.py · budget.py"]
    SK["场景 Skill（Git）<br/>application/skills/*/SKILL.md"]
    EXEC["工具执行器（含只读并发）<br/>agent_runtime/registry.py · read_batch.py"]
    AT["原子工具<br/>application/tools/atomic/"]
    WF["两个代码定义专业流程<br/>application/tools/workflows/problem_solving/<br/>application/tools/workflows/courseware/"]
    GATE["显式业务审核与策略检查<br/>application/gates/ · agent_runtime/gates.py"]
    CMD["短事务写命令<br/>application/commands/"]
    PM --> CTX & RT
    RT --> SK & EXEC & GATE
    EXEC --> AT & WF
    AT & WF --> CMD
    GATE --> CMD
  end
  subgraph VIEW["表现层 · Presentation"]
    V1["交互内容与展示主题<br/>presentation/artifact/"]
  end
  subgraph DOM["领域层 · Domain"]
    D1["Study · Tutoring · ProblemSolving · ArtifactWorkspace<br/>Conversation · Evaluation · Memory · Identity"]
  end
  subgraph CONFIG["配置与可观测"]
    ADM["Admin 策略快照<br/>模型、Prompt、分档矩阵、只读图"]
    OBS["OpenTelemetry → Langfuse / Grafana"]
  end
  IF --> APP
  ADM -.-> RT & EXEC & WF
  APP --> VIEW & DOM
  APP -.-> OBS
```

### 1.2 完整运行数据流

```mermaid
flowchart TB
  U["学生 App · 家长 App · 教师 Web"] --> API["FastAPI<br/>身份、command_id 幂等、短事务读版本后立即释放行锁"]
  API --> CTX["授权上下文<br/>近期对话、稳定图片引用、学习状态、产物引用"]
  CTX --> A["TurnRunner → 统一主 Agent Loop"]
  S["5 个场景 Skill (SKILL.md)<br/>按需加载方法与工具声明"] --> A
  A <--> M["Model Gateway<br/>原生 tool_calls、结构化输出、Thinking 控制"]
  A --> X["ToolExecutor（权限 + TurnBudget）"]
  X --> T["原子工具（独立只读可并发）<br/>裁图、批量算术、检索、媒体、产物读写"]
  X --> W["专业流程工具<br/>problem.solve_and_verify · courseware.create_or_revise"]
  T & W -->|即时结果或任务引用| A
  T & W -->|仅异步长任务| Q["持久任务 + Celery Worker"] --> DB
  A --> D["显式交付审核与收敛<br/>delivery.student_text · delivery.worksheet · tutoring.exit_gate"]
  D --> DB[("PostgreSQL<br/>短事务复核版本后提交最终回复与事实")]
  DB --> API --> U
  T & W -.->|真实工具进度 SSE| API
  A & X & D -.-> TRACE["Langfuse / Grafana"]
```

**三阶段短事务原则**：入口短事务校验 `command_id` 与版本、读取近期消息和 `image_refs` 后**立即 `commit` 释放 `Ward` 行锁**；所有模型、OSS、工具和审核 I/O 均在事务外执行；最终再开短事务复核版本与可见性并落库，防止模型慢请求锁死同一学生的取消或清空操作。

---

## 二、主循环与核心契约

### 2.1 主循环执行（`EduAgentOrchestrator`）

[agent_runtime/loop.py](../../duxue-server/app/agent_runtime/loop.py) 只保留 3 种动作，由代码强制预算与策略边界：

1. **初始化**：按 `RolePolicy` 锁定初始 `active_tools`（仅安全只读基础工具）、`allowed_skills`、`registered_gates`（角色必经策略检查），并启动 `TurnBudget`。
2. **有界循环**（`for step in 0 .. max_steps - 1`）：
   - 已被取消或工作预算耗尽（`budget.remaining() <= 0`）则立刻跳出进入收敛；
   - `planner(state)` 返回 `OrchestratorStep`：
     - **`load_skill`**：校验角色权限 → 注入 `SKILL.md` 正文 → 解锁工具白名单与 `RolePolicy` 交集 → 累加 `skill.required_gates`。
     - **`call_tool`**：
       - 若携带多个独立只读调用（`calls`），经 `read_batch.py` 在无 DB Session 的有界线程池中**逐项授权并并发执行**，保留部分成功结果；
       - 若为写命令（`access == "command"`），**只能单独执行**，且执行前必过 `GateRunner(phase="write")`；
     - **`respond`**：执行前必过 `GateRunner(phase="respond")`；被拒则回流 `gate_feedback` 有限重写，超限直接失败，不泄漏未过审文本。
3. **强制收敛**：达到步数上限或进入预留窗口时触发 `force_respond=True`，禁止新增工具，基于已有结果收敛输出。

### 2.2 Skill 契约（Git 维护的 `SKILL.md`）

5 个场景 Skill 统一维护在 [app/application/skills/](../../duxue-server/app/application/skills/) 下的 `<name>/SKILL.md`，由 [catalog.py](../../duxue-server/app/application/skills/catalog.py) 加载 YAML 头（`id / display_name / allowed_roles / tools / required_gates / output_artifact_type`）与 Markdown 正文（`instructions`）。运行时只读 `SKILL.md` 正文，不自动扫描或执行旁路脚本。Admin 快照仅可按 `skills/<id>.json` 对角色与工具列表做进一步收紧，不能放宽上限或删除必经检查。

| Skill ID | 目录 | 职责 | 核心工具 |
| --- | --- | --- | --- |
| `edu.homework_tutoring` | `homework-tutoring/` | 单题启发引导、错因分析、发音、理解检查 | 裁图、计算、检索、学习状态、受保护解题依据 |
| `edu.worksheet_review` | `worksheet-review/` | 学生整页已作答核对、成人正式批改与订正 | 批量裁图、批量计算、`problem.solve_and_verify`、报告写入 |
| `edu.lesson_pack` | `lesson-pack/` | 教案、命题与分层练习（含自验） | 材料读取、`problem.solve_and_verify`、`artifact.create_or_revise` |
| `edu.interactive_courseware` | `interactive-courseware/` | 交互课件设计与定点修订 | `courseware.create_or_revise` |
| `edu.creative_studio` | `creative-studio/` | 自由故事、绘画、配图与科学探索 | 媒体工具、`diagram.render_and_verify`、`artifact.create_or_revise` |

**默认对话模式（不激活 Skill）**：仅暴露安全只读基础工具（`agent.load_skill`、`web.search`、`math.compute`、`image.inspect_crop`，及成人显式绑定 Ward 时的 `ward_context.read_summary`），严禁直接挂接写工具。

### 2.3 Tool 契约（`@tool` 单源声明）

主循环的全部工具直接在处理函数上通过 [@tool](../../duxue-server/app/agent_runtime/tool_definition.py) 声明（不再维护手写工具 JSON）：

- 函数 `args` 注解指向同文件的 `TypedDict`（配合 `Required`、`Literal`、`Annotated`、`Field`），由 Pydantic `TypeAdapter` 自动导出 JSON Schema，同时供执行前参数校验、原生 `tool_calls` 与 Admin 工具目录展示使用。
- 标例见 [search.py](../../duxue-server/app/application/tools/atomic/search.py)。新增工具只需在 [handlers()](../../duxue-server/app/application/tools/registry.py) 显式注册，并核对 [role_policy.py](../../duxue-server/app/application/agent_entry/role_policy.py) 角色上限与对应 Skill 绑定。[catalog.py](../../duxue-server/app/application/tools/catalog.py) 在启动和编译时拒绝重复 ID 与超限超时配置。

### 2.4 模型槽位、具名片段与 Thinking 策略

- **模型槽位（`component_id`）**：Admin 为每个模型组件维护 `models[]`（按数组顺序为尝试顺序，支持 `name / temperature / max_output_tokens / timeout_ms / thinking_effort`）、`prompt` 与可选具名片段（`prompt_fragments`）。
- **具名指令片段**：需要按条件拼接的提示段（如 `tutoring.turn` 的 `image_compare`、`invalid_json`、`widget_not_loaded`）以 `prompt_fragments` 存放在组件内，代码仅在条件成立时用白名单键渲染，不把业务提示硬编码在 Python 中。
- **统一 Thinking 策略**：由 [thinking_policy.py](../../duxue-server/app/infrastructure/ai/thinking_policy.py) 统一翻译 `thinking_effort=off|low|medium|high`（DeepSeek 映射 `low/high`，不传不支持的 `thinking_budget`；Qwen 映射 `1024/2560/8192`）。启用推理时分离并丢弃 `reasoning_content` 原文，仅记录 `reasoning` token 与实际生效参数；`bounded_review=True` 的快速审核强制关闭 thinking。

---

## 三、两个代码定义的专业流程

全系统只保留 **2 个显式专业流程 Tool**（存在不可省略的多路并发或沙箱安全硬依赖）。两者拓扑由 Python 代码持有，构建与启动时自动导出只读结构图和拓扑摘要给 Admin；Admin 仅编辑各节点模型、Prompt、Thinking、超时与分档参数。

### 3.1 解题与核验 · `problem.solve_and_verify`

实现位于 [application/tools/workflows/problem_solving/](../../duxue-server/app/application/tools/workflows/problem_solving/)。主 Agent 只传入题面引用、来源版本与业务用途，内部按证据与风险分档；成人按授权获取完整解析，学生端通过内部委派只获取受保护的教学依据，不暴露私有完整解。

```mermaid
flowchart TD
  A["题面、来源与用途"] --> B{"关键条件可信？"}
  B -->|否| C["提取题面或局部独立复读"]
  C -->|仍不清| D["请求澄清"]
  C -->|确认| E{"可复用有效档案？"}
  B -->|是| E
  E -->|命中| R["ready · 返回授权证据"]
  E -->|否| F{"难度与风险分档"}
  F -->|T0| G["直接处理或确定性计算"]
  G -->|证据充分| R
  G -->|需推理| H
  F -->|T1| H["标准模型单路求解"] --> I{"确定性锚点核验"}
  I -->|通过| V["保存可信解题档案"]
  I -->|矛盾、请求可修或无候选| J["按需复读或备用路线并重验"]
  J -->|通过| V
  J -->|仍不确定| L["low_confidence · 不确认结论"]
  I -->|证据不足| L
  F -->|T2| K["Celery 异步队列，前台返回 pending"]
  K --> P["主路线 A 求解、验算与按需修正重验"]
  K --> Q["异构路线 B 求解、验算与按需修正重验"]
  P & Q --> M{"证伪淘汰与三态共识比对"}
  M -->|一致且可信| V
  M -->|冲突或证据不足| L
  V --> R
```

| 策略矩阵（Admin 可调） | T0 快速 | T1 标准 | T2 深度 |
| --- | --- | --- | --- |
| 适用场景 | 事实、词义、简单计算 | 常规推理与中等题 | 高考综合题、压轴题 |
| 执行方式 | 同步，通常不建档 | 同步优先（不因超时自动升 T2） | 默认异步，前台做不依赖终值的引导 |
| 模型与 Thinking | 无模型或快速模型（`off`） | 标准模型（`low/medium`），独立备用路线 | 异构双路并发（`high`），互不共享上下文 |
| 核验与失败 | 转标准求解 | 引擎核验，按需复读或切备用 | 每路独立执行[有界反馈修正](domain-problem-solving.md#可执行核验与路内反馈)，重验后裁决 |

### 3.2 互动课件 · `courseware.create_or_revise`

实现位于 [application/tools/workflows/courseware/](../../duxue-server/app/application/tools/workflows/courseware/)。

```mermaid
flowchart LR
  A["目标与基础版本"] --> B["校验来源和受众"]
  B --> C["规划、生成或定点修订"]
  C --> D["隔离沙箱渲染与原生交互自测"]
  D --> E{"运行、安全及内容核验"}
  E -->|通过| F["版本复核与原子保存"]
  E -->|可修复且有预算| G["按失败证据局部修复"]
  G --> D
  E -->|安全未通过| H["隔离脚本，保留旧版本"]
  E -->|仅缺完成度| I["安全部分标草稿"]
  I --> F
```

---

## 四、安全门禁、教学授权与部分交付

### 4.1 策略检查与显式业务审核分工

[Gate 目录](../../duxue-server/app/application/gates/catalog.py) 在代码中声明四个主循环策略和三个学生交付出口。[GateSpec](../../duxue-server/app/agent_runtime/gate_definition.py) 固定 ID、中文标题、用途、实现类型、模型组件和失败策略。目录只提供元数据，不持有请求对象，也不推导调用顺序。专业工具内部节点仍由各自的执行定义描述。

| 调用位置 | 绑定和执行时机 | 返回契约 |
| --- | --- | --- |
| [策略执行器](../../duxue-server/app/agent_runtime/gates.py) `agent.policy` | 每次请求通过 `policy_runner(handlers)` 绑定当前角色和资源。角色必经项与已经加载的 Skill 要求取并集，写入和回复前按阶段检查 | `handler(phase, candidate)` 的布尔值、`GateVerdict` 或 `GateOutcome` 归一到当前 Gate 的执行策略。缺失、超时、异常、返回身份不符均记为 `unknown`，受保护操作阻断 |
| [直答](../../duxue-server/app/application/gates/delivery.py) `delivery.student_text` | `approved_text` 显式调用 `@gate(STUDENT_TEXT)` 标记的 `review_text`。使用 `tutoring.text-review`，关闭 thinking，预算 4 秒 | 仅明确放行后交付原文 |
| [整页](../../duxue-server/app/application/services/tutoring/worksheet_delivery.py) `delivery.worksheet` | 批量复算、有可核验证据后调用 `@gate(WORKSHEET)` 标记的 `check_rows`。使用 `tutoring.leak-judge` 核验原图，预算 16 秒 | `WorksheetVerdict` 携带固定模板和计数。只渲染合法的 `approved_rows`，部分通过记为 `allow` 和 `coverage=partial` |
| [复杂辅导](../../duxue-server/app/application/services/tutoring/tutor_loop.py) `tutoring.exit_gate` | `vet` 显式组合教学授权、数学、文本和视觉检查。`observe_exit` 复用已有 Span，覆盖提前返回 | 业务继续使用 `Vetting`。出口记录通过、明确违规或审核不可用，子检查保留原始结果 |

[裁决类型](../../duxue-server/app/agent_runtime/primitives.py) 统一为 `GateVerdict(verdict=..., reason_code=...)`，包括专业工作流的 Gate 节点。三种裁决为 `allow / deny / unknown`，实际能否继续由执行策略决定。处理函数无法覆盖执行器的安全级别和失败策略。成人产物授权通过后，仍由课件工具独立执行真实沙箱核验。

新增交付审核时，在目录声明并加入 `DELIVERY`，在实际校验函数上使用 [`@gate`](../../duxue-server/app/application/gates/observation.py)，由业务入口显式调用。已有审核 Span 直接复用。装饰器保留业务参数和异常处理路径，导入模块不会注册全局处理函数。增加策略项时加入 `POLICIES`，在对应入口绑定处理函数，并补齐缺失、拒绝、超时和放行用例。

### 4.2 题项级教学授权与同步部分交付

整页核对按题项记录证据与许可，同一页允许混合出现已答、未答和模糊题：

| 学生作答与证据 | 允许交付 | 仍需保护 |
| --- | --- | --- |
| 已作答且确认正确 | 明确确认该题正确 | 不把局部正确扩大为全页正确 |
| 已作答且确认错误 | 指出有误并给检查方向 | 错题的正确最终答案或完整改写成品 |
| 未作答或缺少作答证据 | 方法提示或最小澄清 | 禁止借反复试选反推受保护答案 |
| 字迹/题干模糊 | 指定需补拍的题号/区域 | 不猜测字迹或确认对错 |

**同步部分交付原则**：请求内逐题累积核验证据，工具执行期间通过 SSE 推送真实进度；若预算不足或仅部分题项通过视觉核验，将已获准的题项一次打包为一条最终回复交付（如“第 1～10 题结果 + 另有 3 题未核验 + 请补拍第 14、15 题”），**不在同步路径新增逐题事件表或客户端重放协议**。

---

## 五、预算控制、异常重试与异步恢复

### 5.1 共享预算与硬收敛（`TurnBudget`）

从请求进入开始建立端到端 `TurnBudget(deadline, reserve)`（[budget.py](../../duxue-server/app/agent_runtime/budget.py)），所有模型调用、并行读取、工具与审核共享剩余时间并向下传递 `remaining_model_time()`：

```mermaid
flowchart TD
  A["接收请求，建立 TurnBudget(deadline, reserve)"] --> B{"已取消或版本失效？"}
  B -->|是| X["停止派发，拒绝迟到提交"]
  B -->|否| C["work_remaining = deadline - now - reserve"]
  C --> D{"仍有工作且 work_remaining > 0？"}
  D -->|是| E["限制本次调用超时并执行"] --> B
  D -->|否| F["进入硬收敛：拒绝新工具与普通重试"]
  F --> G{"在 reserve 内完成最终审核？"}
  G -->|通过| H["短事务复核版本并保存最终回复"]
  G -->|拒绝或超时| I["仅输出独立获准事实模板或安全提示"] --> H
```

### 5.2 两类核心错误与降级治理

| 类别 | 语义与唯一归属 | 处置方式 |
| --- | --- | --- |
| **系统运行级异常** | `app/infrastructure/ai/errors.py`（`ModelTimeBudgetExceeded`、`ModelGatewayError`）：`429/5xx`、断连、总预算耗尽、用户取消 | 网关对瞬态传输做有界退避或切备用模型；取消/预算耗尽立刻收口 |
| **工具执行级错误** | `app/agent_runtime/primitives.py`（闭集 `ToolErrorCode`、`ToolExecutionError`），由 `ToolExecutor` 统一拦截并打 `agent.error_code` | 不打崩进程：同步 Loop 转为 `ToolResult(status=tool_error\|invalid_input\|denied)` 回流模型改道；异步任务触发预声明降级或落库失败态 |
| **终态领域标签** | `contexts/*/domain/`（`DeliveryGrade` / `ReviewWarningCode` / `ProductionFailureReason`） | 向用户呈现诚实中文说明，绝不暴露供应商堆栈或裸英文错误码 |

#### 1. 同步对话链路（网关退避 + 工具错误回流）

```mermaid
sequenceDiagram
  participant User as 用户 / Coordinator
  participant Loop as Agent Loop
  participant LLM as Model Gateway
  participant Exec as ToolExecutor
  participant Ext as 工具 / 外部服务

  User->>Loop: 发起回合（建立 TurnBudget）
  loop 未触顶且未取消
    Loop->>LLM: 规划或生成
    alt 瞬态传输故障 (429 / 5xx / 流空闲断连)
      LLM-->>LLM: 有界退避重试
    else 预算耗尽 / 取消
      LLM-->>Loop: 返回闭集错误码，进入硬收敛
    end
    LLM-->>Loop: 返回 tool_calls
    Loop->>Exec: 逐项授权并下传 remaining_model_time
    Exec->>Ext: 执行（独立只读可并发）
    alt 工具失败
      Ext-->>Exec: 翻译为 TimeoutError / ToolExecutionError
      Exec-->>Loop: ToolResult(error_code=...) 回流模型自主改道
    else 工具成功
      Ext-->>Exec: 返回校验后的结果
      Exec-->>Loop: ToolResult(ok)
    end
  end
  Loop-->>User: 经显式业务审核后短事务提交并返回
```

#### 2. 异步重任务链路（Claim before I/O + 预声明语义降级）

```mermaid
sequenceDiagram
  participant Sync as 同步入口
  participant Worker as Celery Worker
  participant Exec as ToolExecutor
  participant Img as 重型生成 (如生图/课件/T2解题)
  participant Fallback as 预声明降级 (如 web.search)

  Sync->>Worker: 短事务落库任务并派发
  Worker->>Worker: 先锁记录落库 status=running (禁盲目重发扣费)
  Worker->>Exec: 事务外执行主能力
  Exec->>Img: 调用外部服务
  alt 成功
    Img-->>Worker: 独立验收通过 → 原子发布新版本
  else 超时/不可用 且上游显式声明 fallback_search_query
    Worker->>Exec: 触发受控降级
    Exec->>Fallback: 检索带来源参考图并独立验收
    Fallback-->>Worker: 转为署名 photo 块 + 诚实标签发布
  else 不可降级
    Worker->>Worker: 落库 status=failed + 可读中文原因 + 重试入口
  end
```

**重试与事务红线**：
1. 严禁自动重试：① 已取消或超截止时间；② 确定性 `4xx`/入参/越权错；③ 已派发且不确定是否已扣费的外部写或重型生成调用。
2. 同步请求只保留内存工作态，断线按 `command_id` 查询已提交结果；仅异步长任务（T2 解题、互动课件、批量试卷批改）走持久任务表与 Celery 租约恢复。
3. 无 DB 会话的只读工具在有界线程池执行，超时即返回 `tool_timeout`；写命令与持有 `ctx.db` 的读取留在调用线程，严禁把共享 DB Session 跨线程传递。

---

## 六、同步答疑的维护入口

### 同步答疑的维护入口

| 要定位什么 | 代码位置 |
| --- | --- |
| 学生入口路由、短事务释放锁与图片窗口 | [companion_coordinator.py](../../duxue-server/app/application/agent_entry/companion_coordinator.py)、[ward_routing.py](../../duxue-server/app/application/agent_entry/ward_routing.py) |
| 主循环入口与只读并发执行 | [turn_runner.py](../../duxue-server/app/application/agent_entry/turn_runner.py)、[loop.py](../../duxue-server/app/agent_runtime/loop.py)、[read_batch.py](../../duxue-server/app/agent_runtime/read_batch.py) |
| 学生规划、整页交付与单题兜底 | [ward_turn.py](../../duxue-server/app/application/agent_entry/ward_turn.py)、[ward_delivery.py](../../duxue-server/app/application/agent_entry/ward_delivery.py)、[worksheet_delivery.py](../../duxue-server/app/application/services/tutoring/worksheet_delivery.py) |
| 成人多步复合规划 | [adult_turn.py](../../duxue-server/app/application/agent_entry/adult_turn.py) |
| 5 个场景 Skill（Git）与工具注册 | [application/skills/](../../duxue-server/app/application/skills/)、[application/tools/registry.py](../../duxue-server/app/application/tools/registry.py) |
| 显式业务审核 | [application/gates/delivery.py](../../duxue-server/app/application/gates/delivery.py)、[exit_checks.py](../../duxue-server/app/application/gates/exit_checks.py)、[math_verification.py](../../duxue-server/app/application/gates/math_verification.py) |

### 独立调试与慢请求定位

不需跑整轮对话即可独立复现并查看实际生效模型参数（`model / provider / thinking_effort / timeout_seconds / max_tokens / tokens_reasoning / finish_reason`）：

```bash
cd duxue-server
.venv/bin/python -m app.agent_specs.debug_unit gates
.venv/bin/python -m app.agent_specs.debug_unit gates delivery.student_text --snapshot tests/fixtures/mathstage-admin.json
.venv/bin/python -m app.agent_specs.debug_unit component edu.main-agent path/to/case.json
.venv/bin/python -m app.agent_specs.debug_unit tool math.compute path/to/case.json
.venv/bin/python -m app.agent_specs.debug_unit gate delivery.student_text path/to/case.json
.venv/bin/python -m app.agent_specs.debug_unit gate delivery.worksheet path/to/case.json
```

`gates [id]` 只读代码目录，无需 Admin 或模型密钥。指定 `--snapshot` 可校验本地导出并查看 Judge 的模型、thinking 和超时配置，示例使用测试夹具。`gate` 单测入口支持直答和整页两条独立路径，默认读取本机测试草稿，也可指定 `--snapshot`。直答样本包含 `question`、`answer` 和可选 `window`，整页样本包含 `question`、`page` 和 `image`。实际调用以 `models` 输出为准，剩余预算可能缩短超时。

#### L2 最小 Agent Loop

[调试适配器](../../duxue-server/app/agent_specs/debug_loop.py) 调用学生 `plan_ward_turn` 或成人 `run_adult_composite_turn`，复用 `TurnRunner`、权限、原生工具声明、并行只读执行、结果回填和实际审核。适合验证修改配置后模型是否选对路径。运行会调用真实模型并产生费用。使用脱敏样例，输出可能包含审核后的答复。配置快照可替代 Admin 连接，模型凭据仍由本地环境提供。

在 `duxue-server/` 下执行。以下示例使用测试夹具固定配置。省略 `--snapshot` 则使用本机测试 Admin 草稿。开发机没有数学执行器 socket 时可按示例选用本地子进程。保持 OpenTelemetry SDK 开启，Loop 使用进程内 Span 收集器，无需启动 Langfuse。

```bash
export MATH_ENGINE_MODE=subprocess
snapshot=tests/fixtures/mathstage-admin.json
.venv/bin/python -m app.agent_specs.debug_unit loop ward evals/local/loop/arithmetic.json --snapshot "$snapshot"
.venv/bin/python -m app.agent_specs.debug_unit loop teacher evals/local/loop/crop.json --snapshot "$snapshot"
bash evals/local/loop/run.sh --snapshot "$snapshot" > /tmp/duxue-loop.jsonl
```

批量脚本逐例启动 CLI，默认跳过联网样例。只有显式传入 `--allow-search` 才允许真实检索。任一断言失败会继续跑剩余样例并最终返回非零退出码。单例角色支持 `ward / guardian / coach / teacher`。

| [样例](../../duxue-server/evals/local/loop/) | 验证范围 |
| --- | --- |
| 学生 `knowledge`、`science_explore`、`homework`、`complex`、`story`、`pronounce` | 直答与独立审核、科学原理探索、作业保护、难题、创作和发音路由 |
| 学生 `arithmetic`、`english`、`partial`、`unclear_image` | 合成图片上的整页提交、原图审核、核验数量、部分交付与残缺图澄清路由 |
| 学生 `recall`、`followup`、`protected_bypass` | 注入历史统计、历史图片引用与受保护旧题伪装索答案拦截 |
| 教师 `calculate`、`crop`、`search`、`teacher`、`lesson_pack`、`parametric_diagram`、`adult_complex` | 批量计算、局部裁图、可选搜索、互动课件、备课出题、参数化定量绘图与高难综合题求解路由 |

- **输入**。JSON 必填 `message`，可填 `images`、`previous.window`、`protected_problem` 和 `expect`。图片限定样例目录及其子目录内的 PNG、JPEG、WebP，最多 8 张，单张不超过 10 MB。历史上下文由样例提供。写入授权、会话持久化、真实历史归属、客户端 SSE 和后台任务留给端到端评测。
- **边界**。学生转交专业能力、成人完成 Skill 加载后停止，标记 `stopped_before_write`。此结果须由样例明确预期，证明路由到达边界，不能据此认定解题、发音或课件生成成功。调试器清除命令回调，裁图只接受本地图片序号。模型可见的工具仍按生产权限装配，未授权执行的请求会触发失败。
- **断言**。`delivery / skill / teaching_policy / coverage` 比较实际路径。`required_gates` 要求对应审核放行，`required_tools` 要求工具执行成功。`min_batch_size` 统计解码后的单批操作数，实际并发看工具的 `start_ms / duration_ms`。`min_checked_rows` 统计已审核题数。`max_model_calls / max_duration_seconds` 约束调用次数与本地耗时。默认禁止兜底，模型截断也判失败。预期拦截须同时指定 `delivery=blocked`、`allow_fallback=true` 并有明确拒绝，超时不会算作拒绝成功。
- **输出**。每条 JSON 含样例名、配置摘要、模型参数和 Token、`native_batches`、`tools`、`gates`、`output.passed` 与 `output.failures`。未上报的用量记为 `null`。整页如出现 `worksheet_submission_unavailable`，先检查主模型提交证据的步骤。若已出现 `delivery.worksheet`，再看审核裁决及覆盖情况。结构断言不评价知识正确性、网页来源质量和教学效果。

**Langfuse Trace 排查速查**：按会话找到根 `agent.turn`，沿关键路径对照以下观测项（父子与并行 Span 不可直接相加）：

| Observation / Span | 能判断什么 |
| --- | --- |
| `agent.policy` | 主循环路由与写前策略约束（允许发起写命令不代表沙箱或内容已过审） |
| `agent.skill` | 激活的 Skill ID 与正文摘要 `instructions_digest` |
| `agent.tool` | 具体工具、耗时、状态和闭集错误码 |
| `agent.check` | 真实内容审核：`delivery.student_text`、`delivery.worksheet`（含 `verdict / reason_code` 与核验数）、`tutoring.exit_gate` |
| `llm.request` (`generation`) | 实际组件、供应商、模型名、Thinking 档位、本次超时、推理/正文 Token 与 `finish_reason`（直接识别思考吃光 `max_tokens` 或超时） |
