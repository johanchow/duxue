# Agent 与 Workflow 配置设计

> 状态：配置与运行适配迁移已实现；领域 Port 通过解包适配保持原调用协议。配置入口见[目录说明](../../duxue-server/agent_specs/README.md)，当前运行图见[现状流程图](agent-flow-current.md)。
> **教育通用 Agent 演进衔接**：演进至双端统一教育通用 Agent（[topic-edu-agent.md](domain-conversation.md)）时，新增 `EduSkill` / `Tool` 的 Prompt、JSON Schema、模型槽位与调用预算继续唯一归属 Admin 快照配置；`RolePolicy` 的角色工具白名单与安全/防泄题/防代写硬红线由服务端代码强制锁定，不可通过 Admin 配置放宽。
> 关联：[项目 DDD 约定](../../.cursor/skills/domain-driven-design/SKILL.md) · [教育通用 Agent 架构](domain-conversation.md) · [Companion 编排](domain-conversation.md) · [当前模型组件注册表](../../duxue-server/app/infrastructure/ai/components.py)

## 配置铁律

**Admin 数据库是 Workflow、Agent、Gate 和 Tool 可编辑配置的唯一事实源。** 流程节点、条件边、Prompt、模型参数和工具绑定都在当前工作草稿 `agent_drafts.bundle` 中修改。发布时固化为 `agent_releases.bundle`，各环境通过 `agent_environments.release_id` 选择生效版本。包内的 `workflows/<id>.json`、`agents/<id>.json` 等名称是逻辑路径。

- **改配置**：从 Admin 读取当前草稿和 revision，基于该版本保存增量，再从 Admin 回读并核对变更。修改本地 JSON 不能交付流程或 Agent 配置。
- **本地联调、隔离调试与本地离线评测**：一律直接通过 Admin 内部接口读取配置（`working-draft` 或 `release`）。本机联调自动轮询测试工作草稿；本地离线评测在启动时一次性从 Admin 拉取所选渠道（`--config-channel working-draft|release`）并冻结到当次评测进程，不再依赖本地 `--config-snapshot` JSON 文件作为输入源。验收时将实际加载的 draft/release ID、revision 和摘要与 Admin 回读结果对齐。
- **本地 JSON 的唯一合法用途**：仓库内与测试中的业务配置 JSON 副本**仅用于单元测试**（夹具）；单次离线评测结束后输出目录中落盘的 `config-snapshot.json` 仅为当次运行的**只读审计留痕**，不作为配置编辑或日常评测输入入口。需要让单测覆盖新版配置时，先在 Admin 保存并校验，再按指定版本导出更新夹具；专门验证旧版本兼容性的夹具继续固定在原版本。
- **运行缓存与代码契约**：发布服务可使用自动生成的已验证发布缓存（`AGENT_CONFIG_CACHE`），该文件为运行派生物，不作为编辑入口。代码维护的 Schema 和处理器契约另见[服务端目录说明](../../duxue-server/agent_specs/README.md#代码保留的内容)。
- **Prompt 通用性原则**：Agent 与 Gate 的 Prompt 尽量编写通用规则与方法边界，严禁为修补个别评测用例或线上单题而添加具体题目、具体字词或单题特例；遇到局部失误时，应先抽象为跨题型/跨学科的通用原则，再用离线评测验证泛化效果。

## 一、目标与边界

**Workflow 由 JSON 驱动。** 每轮固定一个配置快照，从中读取当前流程的节点、条件边、子流程引用和预算。运行时解析同一快照中的引用，代码提供已注册的处理器、条件判断、授权和事务。Admin 直接画出所选快照中当前流程的全部节点与控制边，点击 Workflow 节点进入它引用的定义。一次请求实际走过哪些分支，以该次 Trace 为准。

设计与验收遵循以下优先级：

1. **准确性。** 答疑既要数学结论正确，也要符合本轮教学授权。用同一组代表性题目对比正确率、错误确认和答案泄露，覆盖简单题、综合题与修复重试。确定性计算使用工具和结构化证据，开放语义由模型或独立 Judge 判断。
2. **可迭代交付原则（Draft-First, Honest-Labeling）。** 除代码锁定的 `protected` 内容安全与 Ward 答案保护红线外，系统禁止因质量审核挑刺、单次工具报错、步数触顶或裁判超时（`unknown`）而丢弃已生成的有效中间产物。一切非红线瑕疵均应以诚实的状态标签与结构化审校说明交付给用户，作为下一轮对话修订的起点；步数或调用预算耗尽时执行一次保底收敛步，汇报已完成部分与卡点。
3. **可靠性。** 必经审核、失败策略与重试预算随快照校验。遇到超时、无效候选或未知裁决，按对应 Gate 的 `safety_class` 与 `on_error` / `on_deny` 策略执行反馈改写、带警示交付、降级或拦截。Trace 记录快照版本、节点、尝试和裁决，使失败可定位、可重放。
4. **响应速度。** 在相同质量与可靠性要求下，优先消除无效等待和重复模型调用。候选生成先于依赖它的审核；互不依赖的审核可按 JSON 声明的分支并行，汇合后按明确优先级裁决。对照同题集与相近负载下的端到端 P50、P95、模型调用次数和重试率。父节点耗时包含子步骤，并行分支耗时有重叠，端到端时延应按实际经过时间统计。

Agent可编辑配置只在Admin维护；全部Agent/Gate/Tool通过[配置管理台](design-admin.md)发布受限完整快照，独立管理草稿、校验、隔离调试、不可变版本与回滚。生产接入与离线快照模式见[配置管理台设计](design-admin.md#四加载固定快照与恢复)，本期不做A/B实验、在线分流或流程编排。配置不得包含任意可执行代码，也不得关闭必经门禁；答案保护和失败安全仍由代码强制。模型输出只是候选，不能直接写入业务事实。

## 二、概念与责任

| 概念 | 定义 | 引用关系与边界 |
| --- | --- | --- |
| Workflow | 一项入口业务流程的编排，声明节点、条件边、重试上限与出口；例如 Companion 路由或 Tutoring Turn | 引用 Agent、Gate、同一快照的子 Workflow 和必要的代码步骤；不直接引用 Tool，不代替领域 Use Case |
| Agent | 承担一个明确任务、遵守类型化输入输出契约的可调用单元 | 由模型或固定代码实现；模型 Agent 声明可用 Tool，Prompt 属于使用它的 Agent |
| Gate | 决定候选能否继续、重试、降级或退出的裁决点 | 由固定代码或独立模型 Judge 实现；多个 Gate 的顺序和条件由 Workflow 编排 |
| Tool | 模型 Agent 或 Judge Gate 在受限执行期间可调用的能力 | 定义名称、用途和参数契约；执行函数、数据授权与副作用边界由代码持有 |
| 代码步骤 | Workflow 内的确定性处理，如准备草稿、写入已确认结果 | 若不独立承担任务，不称为 Agent；只在有复用或管理需求时再抽成独立定义 |

“Agent”按职责划分，不按是否调用模型划分。纯固定代码单元若对外承担完整任务并遵守 Agent 契约，放在 `agents/` 且声明 `implementation: "code"`；单纯的通过/拒绝检查放在 `gates/`。模型 Judge 若负责裁决，也放在 `gates/`，模型与 Prompt 随 Gate 定义。这样不会把答疑泄露 Judge 重复登记为一个 Agent 和一个 Gate。

### 2.1 运行架构：引擎 · 图纸 · 业务积木

为避免两代运行时（静态 DAG 与动态 Agent Loop）割裂，以及“按技术形态拆目录”导致的跨目录跳转，服务端 Agent 与 Workflow 编排严格按**引擎、图纸、总控台、业务积木、领域模型**五种角色分层（物理目录映射见 [design-server.md](design-server.md#一系统分层架构与目录结构)）：

- **`agent_runtime/`（纯引擎 · 零业务逻辑）**：持有跨所有 Domain 共享的唯一原语与执行器——`primitives.py`（`AgentResult`、`ToolResult` + `ToolErrorCode`、`GateVerdict` + `GatePolicy`）、`loop.py`（动态 Agent Loop，含错误回流与保底收敛）、`graph.py`（静态 DAG Workflow 引擎）、`gates.py`（统一 Gate 执行器）、`registry.py`（Tool/Skill 注册与执行管道）及 `config_plane/`（Admin 快照加载、Schema 校验与隔离调试沙箱）。**禁止 import 任何业务 Domain 或能力包**。
- **Admin Config Plane（声明式图纸 · 纯 JSON 配置）**：维护 `skills/*.json`、`tools/*.json`、`gates/*.json`、`workflows/*.json` 的拓扑、Prompt、模型参数与预算；不包含可执行代码。
- **`application/agent_entry/`（驾驶舱 · 总控台）**：负责对话接入、FocusGuard、代码锁定的 `RolePolicy` 裁剪、装配本轮允许的 Skills/Tools/Gates 交给 `agent_runtime/loop.py`，以及结果落库与 SSE 推送。
- **`application/capabilities/<业务>/`（业务积木 · 懂业务）**：按业务能力垂直内聚（如 `tutoring/`、`courseware/`、`creative/`、`workspace/`、`observation/`、`shared_tools/`），为 Admin 里的 `*.json` 提供具体可执行的 Python 积木——包括 Tool Handlers、Workflow 节点 Handlers/Conditions、业务线缆校验 Schema，并经 `application/commands/` 调用领域写命令。
- **`contexts/*/domain/`（纯业务领域 · 零 AI 依赖）**：持有业务聚合根、不变量与领域值对象（如 `ArtifactWorkspace` 的 `DeliveryGrade` / `ReviewWarningCode` / `ProductionFailureReason`、`Tutoring` 的 `TutorPermit`），不感知模型、Prompt 或运行原语。

```mermaid
flowchart TD
    User["用户对话 (Teacher / Guardian / Ward)"] --> Entry

    subgraph L2_Entry["application/agent_entry/ (驾驶舱 · 总控台)"]
        Entry["Coordinator: 鉴权 / FocusGuard / RolePolicy 裁剪 / 落库与 SSE"]
    end

    subgraph L1_Runtime["agent_runtime/ (纯引擎 · 零业务逻辑)"]
        Loop["loop.py: 动态 Agent Loop (错误回流 + 保底收敛)"]
        Gates["gates.py: 统一 Gate 执行器 (protected 硬拦截 / standard 软警示)"]
        Graph["graph.py: 静态 DAG Workflow 引擎"]
        Prim["primitives.py: AgentResult / ToolResult / GateVerdict"]
    end

    subgraph Admin["Admin Config Plane (声明式图纸 · 纯 JSON 配置)"]
        Spec["skills/*.json · tools/*.json · gates/*.json · workflows/*.json"]
    end

    subgraph L2_Cap["application/capabilities/<业务>/ (业务积木 · 懂业务)"]
        Tools["Tool Handlers (如 creative / workspace / shared_tools)"]
        WfNodes["Workflow 节点 Handlers & Conditions (如 courseware / tutoring)"]
    end

    subgraph L3_Domain["contexts/*/domain/ (纯业务领域 · 零 AI 依赖)"]
        Domain["Domain 聚合根 & 值对象 (DeliveryGrade / ReviewWarningCode / TutorPermit)"]
    end

    Entry -->|"注入角色裁剪后的 Skills/Tools/Gates"| Loop
    Spec -.->|"加载不可变配置快照"| L1_Runtime
    Loop -->|"直接调用轻量 Tool"| Tools
    Loop -->|"调用复杂 Skill 入口 Tool"| WfNodes
    WfNodes -->|"绑定业务 handlers + 读取 workflow.json"| Graph
    Loop --> Gates
    Graph --> Gates
    Tools -->|"经 commands/ 写业务事实"| Domain
    WfNodes -->|"经 commands/ 写业务事实"| Domain
```

## 三、目录和命名规范

```text
duxue-server/agent_specs/
├── contracts.json         # 不含可编辑值的代码契约与权限上限
├── schemas/               # 统一执行结果协议
└── README.md              # 校验、生成图和发布操作
```

目录表达对象类别，文件名使用稳定的业务 ID（例如 `agents/planning.task-intake.json`）；发布文件显式声明 `id`、`kind`，Agent、Gate、Tool 再按各自契约声明输入与结果 Schema。Workflow 用 ID 引用对象，引用必须在启动时解析且唯一。重命名 ID 属于兼容性变更，必须迁移引用和历史观测映射；修改运行配置后由Admin生成完整包digest与不可变R发布记录；不维护组件v号。生产目录不含Agent业务默认值；发布包中的agents/gates/tools/workflows是逻辑路径，并非仓库中的第二份可编辑配置。Workflow节点与边只存在Admin完整包；Python维护受支持处理器、条件、必经审核与预算上限，编译时校验并在每轮固定同一流程目录。管理台暂不提供流程编辑。单测历史夹具不作为运行或Admin初始化来源。密钥、环境端点与儿童数据不进入配置。

Prompt 默认**内嵌在使用它的 Agent 或模型 Gate JSON**，不设必需的 `prompts/` 目录。主模型与备用模型可在同一任务单元内共用 Prompt；只有出现真实的跨单元复用，才引入可引用的共享模板，避免正文复制。

组件可带可选的`display_name`、`description`展示元数据；动态Tool原有`description`仍是必填。模型参数/Prompt等可调字段与代码保护字段按[管理台设计](design-admin.md)分开管理，完整发布产物优先，不再只覆盖Tutoring。

## 四、配置契约

本节描述 Admin 完整快照的配置契约。Workflow 节点与边的字段以服务端 [NodeSpec 和 EdgeSpec](../../duxue-server/app/agent_specs/catalog.py) 为准。所有文件禁止未知字段；`id` 在全目录唯一，组件不声明手工`version`，`kind` 必须与所在目录一致。输入使用 `input_schema`，Agent/Tool 结果使用 `output_schema`，Gate 裁决使用 `verdict_schema`；这些字段采用受限 JSON Schema（顶层 `object`，明确 `required` 与 `additionalProperties: false`）。运行时先按 JSON Schema 校验，再调用该 ID 在代码注册表中绑定的 Python 契约校验器；两者都必须通过，缺失 Python 契约时启动失败。测试用同一批合法/非法样本检查两层契约的结果一致，防止手工维护的 Schema 漂移。领域对象与业务不变量仍由代码持有。

### 4.1 Workflow 契约

Workflow 文件的 `kind` 固定为 `workflow`。运行与观测区分五类执行单元：Agent、Gate、Action、Workflow、Tool。其中前四类可以出现在 `nodes[].kind`：

| 节点类型 | JSON 绑定 | 用途 |
| --- | --- | --- |
| `agent` | `ref` → Agent | 执行一个有输入输出契约的任务，实现为 `llm` 或 `code` |
| `gate` | `ref` → Gate | 对候选作出裁决，实现为 `judge` 或 `code` |
| `action` | `handler_id` → 注册处理器 | 在流程内执行固定代码 |
| `workflow` | `ref` → 同一快照的 Workflow | 调用子流程，结果返回调用方 |

Tool 由模型 Agent 或 Judge 在各自的工具权限和预算内调用。节点绑定使用 `ref` 或 `handler_id` 二者之一。可选的 `parent` 描述归属；执行顺序看控制边，跨流程调用看 Workflow 节点的 `ref`。例如，答疑的 `tutoring.exit_gate` 是组织候选审核的 Action，其内部调用节点 `tutoring.review_candidate` 引用同名审核子流程；子流程的 `END` 将裁决交回调用方。

`edges[]` 声明 `from`、`to` 和可选 `condition_id`；条件 ID 由受控代码计算，不能写表达式。通用执行器读取节点和边、维护状态与重试预算，调用代码注册的处理器和条件函数，并按条件选择下一节点；JSON 不包含任意表达式。多个 Gate 各占一个 Workflow 节点，由边声明先后、条件分支和出口，不在 Gate 内嵌套子 Gate。`entry` 与所有出口必须可达；`required_gates[]` 的每项声明 Gate ID 和适用条件 `when`（代码注册的条件 ID），启动时与代码安全基线核对，运行时只在条件成立的路径上强制执行。

独立 API 调用也有自己的入口 Workflow：只有一次 Agent 调用时，可定义 `START → Agent → END`。例如 Guardian 任务整理与复盘维度提取分别有独立 Workflow，不把它们假接到 Planning Graph 或 Reflection 会话流程中。

`limits` 属于 Workflow，是**执行次数上限**，不表示模型费用或金额预算。本次迁移保留原实现：`workflows/tutoring.json` 的 `limits.model_calls=4`、`limits.tool_calls=3`。具体语义如下：

| 字段 | 计数范围 | 到达上限后的行为 |
| --- | --- | --- |
| `model_calls` | 每次 `call_tutor_model` 生成尝试内的模型调用；包括返回工具请求的调用和结构修复调用 | 停止当前生成循环；已有可用候选时保留，否则进入原有失败回退 |
| `tool_calls` | 同一次生成尝试内执行的模型工具请求；未知工具请求同样计数，预加载 SVG 规范不计入 | 后续请求不执行工具，返回 `budget_exhausted` 观察结果；仍受模型调用上限约束 |

计数不会跨生成尝试累计。外层泄露修复、备用模型切换、配图修复的触发与次数由 `tutoring.model_loop` Workflow 条件路径控制，每个新尝试重新计数。配置只能降低代码允许的上限，不得提高；无效配置在启动时拒绝。通用执行器自身另有 32 步执行上限。模型输出 Token 上限、单次超时分别由 `models[].max_output_tokens`、`models[].timeout_ms` 表达，与这些循环次数分开。

例如两个 Gate 的连线在 Workflow 中这样表达（JSON 节选，省略入口和其他节点；`END` 的成功或拒绝状态由已执行 Gate 的裁决确定）：

```json
{
  "nodes": [
    {"id": "authority", "kind": "gate", "ref": "tutoring.authority"},
    {"id": "text_leak", "kind": "gate", "ref": "tutoring.text-leak"}
  ],
  "edges": [
    {"from": "authority", "to": "text_leak", "condition_id": "allow_and_requires_leak_check"},
    {"from": "authority", "to": "END", "condition_id": "allow_and_no_leak_check"},
    {"from": "text_leak", "to": "END", "condition_id": "allow"},
    {"from": "text_leak", "to": "END", "condition_id": "deny"},
    {"from": "authority", "to": "END", "condition_id": "deny"}
  ],
  "required_gates": [
    {"ref": "tutoring.authority", "when": "has_candidate"},
    {"ref": "tutoring.text-leak", "when": "authorized_candidate_requires_leak_check"}
  ]
}
```

### 4.2 Agent 契约

Agent 文件的 `kind` 固定为 `agent`。每个 Agent 均声明 `id`、`implementation`、`input_schema`、`output_schema` 和闭集 `error_codes`。`llm` Agent 必须声明 `tools`（Tool ID 数组，可为 `[]`）；`code` Agent 不声明 `tools`。循环次数 `limits` 由 Workflow 持有，见 4.1。Agent 返回统一的 `status`（`ok`、`needs_input`、`failed`）、经 `output_schema` 验证的 `data`，以及失败时的受控 `error_code`；Workflow 只接收验证后的结果。

`ok` 表示 `data` 已通过校验；`needs_input` 表示还缺用户输入，`data` 只包含由输出 Schema 允许的追问信息；`failed` 必须有 `error_code`，不可携带未经校验的模型候选。错误码为 Agent 定义中的闭集枚举，不能把提供商异常原文直接返回给 Workflow 或用户。

统一结果由 `schemas/agent-result.json` 与 Python `AgentResult` 双层校验，封套由运行适配器生成，模型仍输出原有候选协议。既有领域 Port 通过解包适配保持原返回值及异常。代码 Agent 返回合法 `WorkflowOutcome` 时，领域的失败状态仍属于已验证的业务数据；只有 Agent 执行本身失败才属于封套的 `failed`，两者不相互替代。

| `implementation` | 何时使用 | 必填字段 | 禁止字段 |
| --- | --- | --- | --- |
| `llm` | 任务由模型生成候选，通用 Gateway 完成调用 | `models`、`prompt`、`context_builder_id`、`tools`（可为 `[]`） | `handler_id` |
| `code` | 固定代码独立完成任务并返回 Agent 契约 | `handler_id` | `models`、`prompt`、`context_builder_id`、`tools` |

`models` 是非空数组，**数组顺序就是模型尝试顺序**：首次从下标 0 开始，只有 Workflow 的已声明重试/切换条件成立时才推进到下一项，不跳过或重排。数组顺序不表示每次请求都要尝试全部模型；同一模型的结构修复次数也由 Workflow 的预算与条件边控制。每次尝试记录模型下标、结果和切换原因，候选都经过相同的 Python 契约与必经 Gate。每项模型声明 `name`、`temperature`、`max_output_tokens`、`timeout_ms`，以及统一的 `thinking_effort=off|low|medium|high`（默认 off）。Agent、Judge、主备模型均使用这一字段；供应商参数仅由统一适配模块生成。历史不可变发布仍兼容旧 `enable_thinking` / `thinking_budget` / Guardian T1 参数，新字段不能与旧字段混用。启用推理时通过流式请求分离并丢弃 `reasoning_content` 原文，仅记录 token 与参数，均受代码安全上限约束；备用模型沿用同一 Agent 的 Prompt 与输出契约。`handler_id` 只是白名单键，不是模块路径。`code` Agent 可以通过受权 Command 完成业务操作，但不能绕过领域规则直接修改 Aggregate。

对话路由使用 `thinking_effort=off|low|medium|high`，兼容旧 `thinking=off|default`。统一适配在 [thinking_policy.py](../../duxue-server/app/infrastructure/ai/thinking_policy.py)：DeepSeek 的 low/medium 映射为 API low、high 映射 high，不发送该型号不支持的 thinking_budget；Qwen 的 low/medium/high 分别映射 1024/2560/8192 token 预算。文字和配图 leak-judge 当前配置为 off。Tutoring 的 high 请求进入异步 blueprint 求解，首轮同步回复最多 medium，repair/response 最多 low，保留 off；思考强度不授予答案确认权限。内部 `_thinking_effort` 等字段只控制运行，不进入模型 context。实际参数、token 与耗时仍须在 trace 核对，档位不是整轮时间硬上限。

`tutoring.leak-judge` 可单独配置 `worksheet_thinking_effort`。在 Admin 的“模型与预算”选择图片逐项核验思考强度，未设置时继承当前模型配置。该值只作用于图片证据审核和对应的反馈审核。普通文字答疑、未批改的看图讲解继续沿用原配置。可选的 `worksheet_evidence` 片段独立承担证据阶段的提示，正文审核仍使用原答案保护提示。两者共用审核模型，拒绝与重试边界见[逐题核验](domain-tutoring.md#连续图片与逐题核验)。

`context_builder_id` 对 `llm` Agent **必填**。它是代码注册表中的稳定 ID，指定本次模型调用如何从已授权的输入构造上下文：选取近期对话、筛选 profile/memory、确定图片范围并执行预算与脱敏。运行时先按 ID 调用构造器，再将其类型化结果交给 Prompt 渲染。可复用同一个构造器 ID，但只有在输入范围和授权策略确实相同时才共享；公共的 Thread 窗口选择逻辑可由多个构造器复用，不代表每个模型收到同一包数据。省略或引用未知 ID 在启动时失败；配置不能凭 ID 扩大授权范围。

| 目标注册 ID 示例 | 构造的上下文 |
| --- | --- |
| `companion.intent_context` | 本轮输入与近期 Thread 原句窗口；不因路由需要而自动加入 profile/memory |
| `planning.intake.context` | 近期窗口、受权任务、当前草稿与已确认自述，仅用于任务和安排提取 |
| `tutoring.leak_judge_context` | 待审候选、答疑许可和已选定的受权题图；不继承答疑 Agent 的全部上下文 |

例如任务整理 Agent 的动态 Prompt 可以这样声明变量（示意字段，待迁移时由 Schema 固化）：

```json
{
  "id": "planning.task-intake",
  "kind": "agent",
  "implementation": "llm",
  "error_codes": ["invalid_model_candidate", "model_transport_error", "model_provider_disabled", "model_provider_not_configured", "agent_execution_failed"],
  "input_schema": {"type": "object", "properties": {"request": {"type": "object"}}, "required": ["request"], "additionalProperties": false},
  "output_schema": {"type": "object", "properties": {"tasks": {"type": "array"}}, "required": ["tasks"], "additionalProperties": false},
  "models": [{"name": "qwen3.7-plus-2026-05-26", "temperature": 0, "max_output_tokens": 1600, "timeout_ms": 60000}],
  "context_builder_id": "task_intake.authorized_context",
  "prompt": {
    "template": "今天是 {{today}}。可分配的孩子：{{authorized_wards}}。当前候选：{{candidate_tasks}}。对话：{{conversation_history}}。",
    "variables": {
      "today": {"type": "date", "binding": "context.today"},
      "authorized_wards": {"type": "array", "binding": "context.authorized_wards"},
      "candidate_tasks": {"type": "array", "binding": "context.candidate_tasks"},
      "conversation_history": {"type": "array", "binding": "context.conversation_history"}
    }
  },
  "tools": []
}
```

Context Builder 负责**取哪些数据以及能否读取**；`prompt.variables.binding` 只负责**把构造器输出的哪个字段填入哪个占位符**，不得再次查询数据库或执行表达式。变量由该调用的类型化输入契约和构造器输出显式选择，不能从模板文字或数据库字段自动推断。每项还需定义大小上限和序列化方式；启动时校验占位符、变量声明与构造器输出契约一致，调用时校验类型、范围和缺失值。本轮消息若作为独立 user 内容发送，不重复塞进模板变量。当前 `task.intake` 与 `planning.intake` 的动态 `_prompt` 需要按此原则拆分固定话术和数据组装。

### 4.2.1 具名指令片段（已实现）

`prompt.fragments` 是可选的名称到模板映射。每个片段声明 `id`、`template` 和 `variables`，变量沿用 `type` 与 `binding: "context.<变量名>"` 契约；片段名使用小写字母、数字和下划线，Prompt ID 在所有主模板和片段间唯一。旧配置不声明此字段时默认为空。

```json
{
  "fragments": {
    "visual_schema": {
      "id": "tutoring.turn.visual-schema.v1",
      "template": "修正配图，错误原因：{{reason}}。",
      "variables": {"reason": {"type": "string", "binding": "context.reason"}}
    }
  }
}
```

代码通过 `render_fragment(unit_id, name, **context)` 选择并渲染用户侧片段，或通过 `compose_system_prompt(spec_prompt, unit_id, fragment_names)` 将无变量的具名静态场景片段按固定顺序追加到系统提示词末尾（保留主 `prompt.template` 常驻前缀以复用供应商 Prefix Cache），条件与顺序仍由既有代码决定。片段没有 `when`、表达式、数据库访问或自行变更消息角色的能力。变量必须完整且类型一致，使用一次替换；插入的学生原话、错误或草稿不会再次当模板执行。答疑修复、图片核验、数学/视觉场景审校、自述使用规则以及Planning历史窗口指令均归属所属Agent/Gate 的 `prompt.fragments`；授权、截断、修复触发和必经审核仍留在代码。

主模板与片段分别进入版本化Prompt摘要锁。组件的 `definition_digest` 另覆盖完整Agent/Gate定义及其引用的Tool定义（含静态正文），不包含儿童数据。CLI `show` 展开片段和工具内容；模型span导出 `ai.definition_digest` 及Langfuse同名metadata，离线评测输出相应摘要。仅修改片段或Tool时也须提升所属定义版本；主Prompt正文未变时保留其ID，不能仅凭主模板摘要判断完整配置相同。

### 4.3 Gate 契约

Gate 文件的 `kind` 固定为 `gate`。每个 Gate 均声明 `id`、`implementation`、`input_schema`、`verdict_schema`、`safety_class`、`on_deny`（可选，默认 `deny`）和 `on_error`。`judge` Gate 还必须声明 `tools`（Tool ID 数组，可为 `[]`）；`code` Gate 不声明 `tools`。动态 Loop 的 `GateRunner` 与静态图引擎 `graph.py` 必须共用 `agent_runtime/primitives.py` 定义的同一套 `GateVerdict(verdict, reason_code, message)` 与 `GatePolicy(safety_class, on_deny, on_error)`，禁止维护第二套裸 `bool` 门禁协议。

统一裁决值 `verdict` 只允许 `allow`、`deny`、`unknown`；`reason_code` 使用该 Gate 声明的闭集枚举。`unknown` 和执行异常**不能当作 `allow`**，但具体处置必须按 `safety_class` 分级：

| `implementation` | 何时使用 | 必填字段 | 禁止字段 |
| --- | --- | --- | --- |
| `code` | 确定性协议、权限或领域前置检查 | `handler_id` | `models`、`prompt`、`context_builder_id`、`tools` |
| `judge` | 独立模型审查语义化候选 | `models`、`prompt`、`context_builder_id`、`tools`（可为 `[]`） | `handler_id` |

- **`safety_class`（两级硬约束）**：
  - `protected`（硬红线，如内容安全、`tutoring.answer_protection`、`ward.anti_ghostwriting`）：`on_deny` 与 `on_error` 仅允许 `deny` 或 `abort`（不得由配置放宽，代码白名单强制锁定）。在动态 Loop 或 Workflow 内，命中 `deny` 后优先将结构化 `reason_code` 回流给模型做有界改写；改写预算耗尽或发生 `unknown` 时禁止放行原候选。
  - `standard`（软质量门禁，如教学审核 `courseware.review`、创作交付验收、配图校验）：允许配置 `on_deny` / `on_error` 为 `deliver_with_warning` 或 `drop_optional_output`。修复预算耗尽或裁判超时/格式异常（`unknown`）时，**不熔断整条工作流、不丢弃已生成的安全草稿**，而是将 `reason_code` 与审校意见透传给下游，以诚实状态标签交付草稿供用户继续迭代。
- **`on_error` / `on_deny` 闭集**：`deny`、`abort`、`drop_optional_output`、`deliver_with_warning`；每个 Gate 的可用值受代码白名单约束。
- Gate 只完成自己的裁决，不声明子 Gate 或执行顺序。Gate 的必经性属于 Workflow 使用处，由 `required_gates[].when` 与代码安全基线共同约束；条件不成立时允许跳过，条件成立却未经过该 Gate 时执行器必须拒绝结束。

`judge` 的 `models`、`prompt`、`context_builder_id` 与模型 Agent 使用同一字段契约。Judge 的构造器只取本次候选、裁决依据和必要的受权证据；需要原图或限定历史时使用相应的专用构造器，不因 Agent 已看到 profile/memory 就自动继承。即使只需要候选本身，也明确引用一个最小构造器 ID。统一 `verdict_schema` 至少包含 `verdict` 和 `reason_code`，各 Gate 在此基础上收紧原因码。模型返回无法解析时也视为 `unknown`，再按 `on_error` 处理。

例如固定代码的越权检查（示意字段，非已上线 Schema）：

```json
{
  "id": "tutoring.authority",
  "kind": "gate",
  "implementation": "code",
  "handler_id": "tutoring.check_authority",
  "safety_class": "protected",
  "on_error": "deny",
  "input_schema": {"type": "object", "properties": {"candidate": {"type": "object"}, "permit": {"type": "object"}}, "required": ["candidate", "permit"], "additionalProperties": false},
  "verdict_schema": {"type": "object", "properties": {"verdict": {"enum": ["allow", "deny", "unknown"]}, "reason_code": {"enum": ["ok", "no_permit", "invalid_candidate", "check_error"]}}, "required": ["verdict", "reason_code"], "additionalProperties": false}
}
```

答案泄露检查是 `judge` Gate，其模型与 Prompt 放在该 Gate 内，并显式声明 `"tools": []`。答疑出口需要越权、答案泄露等多个 Gate 时，Workflow 分别引用它们并声明条件边；不存在综合型 Gate 定义。

### 4.4 Tool 契约与统一注册（演进升级）

Tool 文件的 `kind` 固定为 `tool`，统一按 `duxue-server/agent_specs/schemas/tool.schema.json` 校验，声明 `id`（按领域命名空间 `<owner_domain>.<action>`）、`owner_domain`、`description`、`input_schema`、`output_schema`、`handler_id`、`access`（`read` 或 `command`，写型 Tool 只能调用所属 Domain 的 Application Command，禁止在 Tool 内直接操作 ORM）、`allowed_roles`（受代码侧 `contracts.json` 硬上限约束）与 `timeout_ms`。

- **静态工具**：可额外声明 `static_result` 对象，且必须使用 `handler_id: "tool.static_result"` 和 `access: "read"`（如 `tutoring.widget_guidelines`）。
- **统一注册与执行管道（`ToolRegistry` & `ToolExecutor`）**：
  - 位于共享运行时内核（`duxue-server/app/agent_runtime/registry.py`，不属于任何业务 Domain）；各业务 Tool Handler 按能力垂直实现于 `app/application/capabilities/<业务>/`（通用原子工具在 `capabilities/shared_tools/`），于 Composition Root 启动期集中注册并校验与 Admin 快照 100% 对齐（缺实现或突破 `contracts.json` 角色上限时启动 fail-fast）；
  - **强类型 `ToolResult` 与错误回流契约**：`ToolResult(tool_id, status, data, error_code)` 定义于 `agent_runtime/primitives.py`，其中 `status` 为 `ok | denied | invalid_input | tool_error`，`error_code` 为闭集 `ToolErrorCode`（`tool_not_permitted | role_not_permitted | skill_not_permitted | invalid_tool_input | handler_missing | tool_timeout | tool_capacity_exhausted | tool_unavailable | access_denied | execution_failed | invalid_tool_output`）。**`tool_error` / `invalid_input` / `denied` 一律作为标准观察结果回流给 Loop 下一轮规划，禁止因单次工具错误直接终止整轮对话**；
  - **工具分级暴露（上下文节流）**：区分常驻只读基础工具（`agent.load_skill`、`web.search`、`math.compute` 等）与经 Skill 按需挂载的正交原子能力工具（如图表渲染、生图/改图、TTS 配音、编译导出等），避免长尾工具 Schema 撑爆首轮上下文；新增原子创作或编译能力只需注册 Tool 并挂载到对应 Skill（如长尾创作统一收口于 `edu.creative_studio`），无需按文件后缀穷举新建 Skill；
  - **Tool 拦截器与三层护栏绑定**：所有 Tool 调用统一经 `ToolExecutor` 中间件执行：`RolePolicy 角色与绑定校验 → JSON Schema 入参校验 → Pre/Post 拦截器（通用底线 Gate） → 预算与超时隔离 → 统一 OTel/Langfuse agent.tool 埋点（含敏感脱敏） → 结构化错误码翻译`。其中跨场景通用底线 Gate 绑定在 **RolePolicy（角色上限）+ ToolExecutor 拦截器（按工具副作用类型强制触发，如 Ward 创作/写内容工具必过 `ward.anti_ghostwriting`、输出 HTML/JS 工具必过 `media.script_sandbox_prerun`）+ Domain 聚合不变量（如未过 `ProblemSolving` 核验禁标 `verified`）** 上，不再仅依赖是否命中某个 Skill 才生效；
  - **两类 Gate 分工**：与“不通过即重试/修复”强耦合的业务 Gate（如 `tutoring.authority` / `tutoring.text-leak` / `tutoring.visual-leak`、课件异构名师审稿 Judge）继续留在各自 Admin Workflow 内部闭环，外层不重复审核；跨场景通用底线 Gate 由 `ToolExecutor` 与 Domain 聚合根兜底，确保任何路径（含 General Mode）都不可绕过。
  - **超时执行语义**：`timeout_ms` 建立本次调用的共享截止时间，内层模型预算只能缩短、不能延长外层预算；模型请求使用剩余时间并禁用 SDK 自动重试。无数据库会话的只读 Handler 在有界线程池中执行，等待超时返回 `tool_error/tool_timeout`，丢弃迟到结果；未退出的调用继续占用容量，容量耗尽返回 `tool_capacity_exhausted`，不无限排队。上下文随调用传递，保留 trace 与预算。
  - **事务与取消边界**：写型 Handler 以及持有 `ToolContext.db` 的只读 Handler 留在调用线程，禁止将共享 Session 放入超时后仍运行的后台任务。它们采用协作式截止时间：模型 I/O 继承剩余预算，Handler 返回前再次检查，超时不交付成功结果且编排停止；新增非模型 I/O 也必须使用剩余预算。执行器不能强杀同步函数，也不承诺回滚 Handler 已提交的写入；已提交操作的重试依赖所属 Domain 的命令幂等回执。
  - **两步渐进收口**：Phase 1 先建统一注册表与执行管道，所有新增 Tool 一律走统一注册，并将现有 `TutorToolbox` 的共享原子工具（`math.compute`、`image.inspect_crop`、`web.search`）抽入统一注册表由 `TutorToolbox` 薄委派；Phase 2 收编旧平行编排器。

### 4.5 Skill 契约与渐进式激活（教育通用 Agent 一等对象）

Skill 文件的 `kind` 固定为 `skill`，存放于 Admin 配置包逻辑路径 `skills/<id>.json`，统一按 `duxue-server/agent_specs/schemas/skill.schema.json` 校验。**Skill 只有唯一一种声明式形态（元数据 + Markdown SOP `instructions`）**；任何强状态机或确定性代码能力均封装为受控 `Tool`（配合代码级 `RolePolicy` 与必经 `Gate` 兜底），不拆分多种 Skill 执行模式。

| 字段 | 必填 | 语义与约束 |
| :--- | :--- | :--- |
| `id` / `kind` / `display_name` | 是 | 全局唯一业务 ID（如 `edu.lesson_pack`），`kind` 固定 `"skill"` |
| `description` | 是 | 极简触发说明，供 `EduAgentOrchestrator` 首轮规划做渐进式路由 |
| `allowed_roles` | 是 | 允许角色子集（受代码 `contracts.json` 与 `RolePolicy` 硬上限约束，Admin 只能收紧不能放宽） |
| `tools` | 是 | 激活后动态挂载的 Tool ID 白名单（与 `RolePolicy` 取交集） |
| `required_gates` | 是 | 激活后强制登记进本轮出口检查的必经 Gate ID 清单 |
| `output_artifact_type` | 否 | 期望产出的 `EduArtifact` 类型（`interactive_courseware \| grading_report \| lesson_pack \| creative_work`） |
| `instructions` | 是 | Markdown 教学/执行 SOP 正文：描述步骤方法论、工具配合顺序，以及**关键条件缺失/歧义时先向用户提出 1–2 个简短澄清问题（不盲猜、不强行生成产物）**的规则 |

- **Skill 定位与多阶段 Harness 归属**：Skill 聚焦高频、高风险、需要专家 SOP 或多阶段 Harness 的核心教育闭环（整页批改、自验变式卷、深度动态课件、高考题启发答疑等），**不是穷举所有生产/编辑动作的准入门锁**。凡包含多阶段状态流转、内部审稿与重试回边的 Harness（如 `tutoring` 答疑主循环、`interactive_courseware` 的求解→编排→沙箱预运行→异构审稿 4 阶段流程），一律收编为 Admin 中的 `Workflow`（及其 `Agent` / `Gate` 节点），严禁把 Prompt 与多阶段控制流长期硬编码在 Python 适配器中；Skill 的 `instructions` 与 `tools[]` 负责顶层触发与交接，真正执行时由受控 Tool 调起对应 Admin Workflow。
- **渐进式加载与契约同源约束**：`instructions` 不由业务 Domain 解析，而是由 Application 层 `EduAgentOrchestrator`（`app/application/agent/`）管理——首轮规划仅注入 `RolePolicy` 与当前端实际可执行集合共同过滤后的极简 Skill 目录（`id + description`），**严禁向 Planner 暴露输出 Schema 不接受或当前端未接入执行分支的 Skill ID**（同源集合与契约守卫详见 [domain-conversation.md](domain-conversation.md)）；当模型调用元工具 `agent.load_skill(skill_id)` 时，确定性注入 `instructions`、挂载 `tools[]` 并登记 `required_gates[]`；模型随后自主决定追问澄清或依次调用具体业务 Tool，进入对应 Domain 的 Command / Workflow。
- **不命中已有 Skill 时的默认对话模式（Default General Mode / L1）与双端统一目标**：
  - 纳入 Admin 顶层通用编排 Workflow **`edu-skill-runner`**，由单一主入口 Agent **`edu.main-agent`**（取代历史拆分的 `edu.skill-planner` + `edu.general-agent`）统一承担路由规划、通用只读工具问答与复合技能编排，受 `RolePolicy.base_tools` 代码上限约束，采用**有界轻量 Loop**（纯问答 1 步直出，需检索/看图时 2–3 步收口，检索到的图片等媒体通过 `reply.media[]` 直接内联展示在聊天气泡中）；
  - **双端统一目标与 Ward 端特殊边界**：Ward 与 Guardian 目标态**共用同一套 `edu-skill-runner`（`edu.main-agent`）+ `EduAgentOrchestrator` + 代码级 `RolePolicy` 架构**，不再为 Ward 单独维护平行路由或独立 LLM Planner Loop。绝大多数 Skill 与工具（`edu.homework_tutoring`、`edu.interactive_courseware`、`edu.creative_studio` 及 `web.search`、`math.compute`、`image.inspect_crop`、`media.generate_image`、`diagram.render_and_verify`、`artifact.*` 等）两端无差别共用；**`edu.main-agent` 契约保持极简，仅在 Ward 端增加唯一可选控制字段 `teaching_policy`（`homework | pronunciation | standard`）**（Sprint 控制后续收编为独立 Tool，推理深度 `thinking_effort` 由下游各专业 Workflow/Skill 自主决定），Ward 端特殊边界全部由代码级硬锁保障：
    1. **代码确定性角色隔离**：服务端根据鉴权身份 `actor_role` 确定性裁决 `effective_policy = step.teaching_policy if actor_role == "ward" else None`；成人角色（`ADULT_ROLES`）无论模型输出什么都绝不进入 Ward 作业保护链路；
    2. **苏格拉底启发引导与防泄题/防代写红线**：Ward 端 `teaching_policy == "homework"`（面对具体待完成习题、作业或待交创作）时，代码硬锁禁止 `action="respond"` 直出，强制路由 `edu.homework_tutoring`（走 `tutoring.run_homework_turn` + `tutoring.answer_protection` 闭环）；作业创作强制过 `ward.anti_ghostwriting`；纯文字无活跃答疑会话的 `standard`（科普/概念/自由探索）允许直接回答，带图或活跃答疑会话续聊仍保留出口防泄题兜底；
    3. **防泄题与数据归属权限收口**：仅直接输出整卷标准答案/红笔批改或跨账号读学情的能力限定在 `ADULT_ROLES`（`edu.worksheet_grading`、`edu.lesson_pack`、`problem_solving.solve_and_verify`、`image.annotate_overlay`、`ward_context.read_summary`）；
    4. **专注态护栏**：Ward 处于主动 Sprint 时叠加 `study.get_focus_state` / `FocusGuard` 偏题软提醒。
  - **当前实现**　主 Agent 和旧快照的兼容边界见 [Conversation 第一阶段实现边界](domain-conversation.md#第一阶段实现边界)。
  - 默认路径**仅暴露安全只读基础工具 + 元工具**（`agent.load_skill`、`web.search`、`math.compute`，及成人显式绑定 Ward 时的 `ward_context.read_summary`），**严禁在默认路径直接挂接或调用创作类/产物写工具**；非强学科核验的长尾创作与多模态编辑统一经 `agent.load_skill("edu.creative_studio")`（L2）按需解锁正交原子工具，角色权限、教学核验责任与输出形态的正交解耦规则唯一归属 [domain-conversation.md](domain-conversation.md)；
  - 通用内容过滤沿用模型接口的过滤与拒答机制。每个 Ward turn 的第一次意图/规划调用同时判断当前请求和作业保护策略，输入为本轮原话、附件与解释指代所需的历史。先取得结构化决定，再允许文本流出或执行工具；判定缺失时澄清或进入保护路径。每个新 turn 重新判定，包括正在使用某个 Skill 的续聊；新线程首轮同样适用。

- **初始 MVP 最小内置清单（5 Skills / 11 Tools / 4 Gates）**：
  - **5 Skills**：`edu.homework_tutoring`、`edu.worksheet_grading`、`edu.interactive_courseware`、`edu.lesson_pack`、`edu.creative_studio`；
  - **11 Tools**：`agent.load_skill`（元工具）、`problem_solving.solve_and_verify` / `math.compute`（`ProblemSolving`）、`tutoring.run_homework_turn`（`Tutoring` 强护栏状态机封装）、`artifact.create_or_revise` / `artifact.get_view`（`ArtifactWorkspace`）、`ward_context.read_summary` / `study.get_focus_state`（只读 ACL）、`image.inspect_crop` / `web.search` / `media.generate_image`（`Infrastructure`）；
  - **4 Gates**：`tutoring.answer_protection`、`ward.anti_ghostwriting`、`artifact.verification_honesty`、`media.script_sandbox_prerun`。

### 4.6 双端能力注册与发布检查（目标设计）

当前 [能力目录](../../duxue-server/app/application/capabilities/workspace/education_workspace.py)供 API、规划和技能调度共用，校验角色、动作契约、工具访问类型和实际处理器。发布包缺少技能必需的写工具时拒绝编译。`MainAgentStep` 当前只提供检索和图片局部查看两种只读参数，专业 Workflow 仍可按授权调用计算工具。

测试环境升级独立交付与学生绘本图片输入时，运行 [upgrade_agent_execution.py](../../duxue-server/scripts/upgrade_agent_execution.py)。脚本从 Admin 读取当前版本，更新逐步规划和逐份验收提示，校验防代写门禁能够接收图片，更新生成器的图片输入声明并核对工作草稿摘要。旧发布包仍可处理纯文字请求。发布前需用实际模型验证图片识别与教学保护。

每个发布版本按角色计算可规划集合，取发布声明、代码授权上限、输出 Schema 可表示的动作与当前入口已注册执行器的交集。具备附件、需要指定媒体或依赖特定客户端时，另检查前置条件。显式按钮、重试和模型规划走同一检查。缺少必要输入时允许澄清，不能把普通附件一律当作作业。

| 时点 | 责任与失败处理 |
|---|---|
| Admin 发布前 | 检查技能 ID、动作 Schema、工具处理器、必经 Gate 与各端支持矩阵。拒绝越权配置和声明可调用却缺失处理器的组合，报告具体角色与能力 |
| Run 开始 | 固定配置版本和执行上限。Ward 每轮重新判定教学策略，发音走受保护的发音能力。未确定的作业策略不得降级为普通直答 |
| 工具调用和交付前 | 再查当前授权、材料可见性与必经门禁。新发布不改变已开始的运行配置，撤权立即生效。安全门禁不可用时停止受影响动作，质量告警只能影响交付成色 |
| 迁移与回退 | 同一请求仅启用一条有写权限的路径。用冻结样本比较新旧决策和门禁，不双写。按角色逐步切换，回退保留已提交结果和原命令回执 |

能力组合与停止条件归 [Conversation](domain-conversation.md)。模型输出步骤指令，领域命令保留最终写入权。专项 Workflow 可在内部独立核验，不能跳过上层授权或扩大本轮预算。

### 教学闭环的配置与迁移

**目标设计。** [跨轮教学判断](domain-tutoring.md#以学生理解证据为驱动的教学闭环)由 Tutoring 负责。Ward 经 `companion` 使用双端共享的 `edu-skill-runner` 主决策能力，保护路径派发 `edu.homework_tutoring`。Guardian 制作继续走各自 Skill。共用主 Agent 和执行引擎不要求两端共用教学流程。

**实时主图保持现有路径。** 上下文组装只读已完成且仍有效的评估。主图不增加同步评估节点，不改用 `self_review` 等待评估。评估、教学和审核分别负责后置分析、实时帮助和交付前把关。

| 对象 | 配置与执行边界 |
| --- | --- |
| `tutoring` 与 `tutoring.turn` | 优化教学 Prompt，使用最新原话和可选证据。保持候选输出协议，不强制新增教学策略字段 |
| `tutoring.learning-assessor`（可选） | 单独注册异步 Agent。Admin 管理模型、Prompt、结构化输出和预算。Celery Worker 在回合提交后消费符合条件的 Outbox 事件，按[跨轮判定](domain-tutoring.md#跨轮判定与教学选择)生成两个值对象，无学生回复权和教学审核放行权 |
| `tutoring.model_loop` | 首批保留有界生成与修复。后续由通用 Runtime 承担重试、备用模型、超时和取消，Admin 保留可编辑预算与策略 |
| `tutoring.review_candidate` | 首批保留独立审核，后续收敛为必经 Review 组件。按适用条件检查教学权限、数学依据、文字与图片泄露，保留最终输出安全门禁 |
| `edu.main-agent` 与双端执行入口 | 升级 [行动提议协议](domain-conversation.md#行动提议与执行授权)与能力成本配置。代码强制校验结构化授权，教学与制作主图均无需等待用户确认 |

异步评估不可用时照常教学。必经审核不可用时禁止放行未审内容。每个修正候选重新过审，重试共用本轮总预算。

**发布顺序**

**首版启用。** 先迁移至 `20261216_53`，部署兼容新旧包的服务端与 Worker。在服务端目录执行 `.venv/bin/python scripts/upgrade_adaptive_tutoring.py` 比对测试草稿摘要，加 `--apply` 仅升级测试工作草稿。执行 `.venv/bin/python -m app.agent_specs preflight` 并核对运行摘要。旧包缺少评估器时不入队。

API、Worker 和 Beat 统一设置 `TUTORING_ASSESSMENT_MODE` 并重启。`off`（默认）不调度、不入队、不读取；`shadow` 仅旁路记录；`active` 只读取同版本的正式结果。每 10 秒调度，单批最多 5 条，调用前释放事务，最多尝试 3 次。模式或评估版本变化时跳过旧任务。回滚至 `off` 可关闭异步链，实时审核继续生效。

**后续发布顺序**

1. 新增异步评估契约、事件消费与版本校验，部署兼容旧包的 Worker。按任务记录实际使用的配置摘要和来源版本，重试沿用同一评估版本。独立升级提议协议及双端能力协商，旧客户端不得自动执行待确认制作。
2. 在 Admin 工作草稿配置评估器和教学 Prompt，回读 revision、摘要并预检。先旁路运行，结果仅供比对。通过[回放和人工校准](eval-offline.md#教学闭环回归与度量)后再灰度开启上下文读取。可独立停止评估任务或关闭读取，禁止旁路结果进入正式记忆与报告。
3. 最后迁移子图。验证重试上限、取消、审核顺序、失败降级和证据归属后，再解除旧子图强制注册依赖。存量 Run 保留图版本分配，每轮固定配置快照，回滚时后续调用走已验证的兼容路径。未确认提议不得自动执行，已受理命令沿用原回执。

## 五、执行、领域边界与观测

启动时校验文件 Schema、ID 唯一性、引用、Workflow 可达性、处理器白名单、模型及工具预算、条件 Gate 与安全失败策略。通用执行器从 Workflow / Skill / Tool 定义装配控制流；处理器、条件函数、授权和领域写入仍由代码负责。迁移时用现有离线评测重放模型行为，并用单元与集成测试覆盖重试次数、条件 Gate、失败安全、确认恢复和事务边界。代码契约、评测和文档通过 PR 审阅；可编辑配置变更走[管理台发布协议](design-admin.md#五发布拉取与恢复)。每轮固定一个完整快照，不引入分流规则。

按项目当前 DDD 约定，Domain 是拥有业务语义、模型和规则的边界；Workflow、Orchestrator、SkillRegistry、ToolRegistry 与 ToolExecutor 是 Application/Infrastructure 的运行与装配角色，不是新的 Domain 或 Aggregate。Conversation 维护多对话线程与交互信封；Tutoring、ProblemSolving、ArtifactWorkspace、Evaluation 各自裁决并写入自己的业务状态。配置目录集中的是**运行描述**，不是跨 Domain 的共享业务模型。

每条导出到 Langfuse 的 observation 都带可筛选 metadata：`kind`、`kind_id`、`kind_version`，并同时写到 span attribute `agent.unit.kind`、`agent.unit.id`、`agent.unit.version`。`kind` 取 `workflow`、`agent`、`skill`、`gate`、`tool`、`action`（新增 `agent.skill` Span，废弃旧 `planning.*` Span）；不在该目录中的模型调用（如摄像分析）记为 `external`。`session_id` 绑定 `ConversationThread.thread_id`，`user_id` 绑定 `owner_id`，自动形成如下标准嵌套 Trace 树（零业务手工埋点，延续 `telemetry.py` 脱敏与白名单策略，儿童原始图片字节不进遥测）：

```text
Trace: agent.turn (session_id=thread_id, user_id=owner_id, metadata={role, context_ward_bound, release_digest})
 ├── agent.node: role_policy_and_focus           (角色策略裁剪 + Ward 专注态查询)
 ├── llm.request: orchestrator.plan              (首轮规划：携带极简 Skill 目录)
 ├── agent.skill: <skill_id>                     (按需加载 Skill：instructions / tools[] / required_gates[])
 │    ├── llm.request: orchestrator.step_N       (推理：澄清追问或发起工具调用)
 │    └── agent.tool: <domain.action>            (ToolExecutor 自动埋点：入参脱敏、耗时、status)
 └── agent.check: exit_gates                     (统一教育专属出口门禁：answer_protection / anti_ghostwriting / verification_honesty 等)
```

## 六、异常、重试与超时治理

Agent 运行链路横跨模型网关、外部多模态服务、确定性工具与异步后台任务。错误处理的核心原则是：**按“谁来接管处置”划分错误类别**，而不是把底层 HTTP/SDK 堆栈直接穿透给 Workflow、模型或用户。

### 6.1 两类核心错误与终态交付投影

系统内只维护**两类运行错误**（外加终态的领域交付标签），各自有唯一事实源：

| 类别 | 语义与典型场景 | 唯一归属与定义 | 谁来接管处置 |
| :--- | :--- | :--- | :--- |
| **1. 系统运行级异常**（`AgentRuntime / Gateway` 级） | 影响整轮推理或网关通信的故障：模型 API `429/5xx/529`、流空闲断连、全局时间预算耗尽（`ModelTimeBudgetExceeded`）、用户主动取消、配置/契约校验失败 | `app/infrastructure/ai/errors.py`（`ModelTimeBudgetExceeded`、`ModelGatewayError`）<br>`app/agent_specs/results.py`（Agent 闭集 `error_codes`） | **网关 / 外层编排器**：瞬态传输故障做有界退避重试或切备用模型；取消/预算耗尽/不可恢复错则立刻收口，不把半成品当成功交付 |
| **2. 工具执行级错误**（`ToolExecutionError` → 闭集 `ToolResult`） | 单个 Tool 执行失败：入参非法、角色/权限拒绝、上游服务超时（如 `httpx.ReadTimeout`）、上游限流/5xx/未配置密钥、并发槽满、输出不符合 Schema | `app/agent_runtime/primitives.py`（闭集 `ToolErrorCode` + 零业务依赖的 `ToolExecutionError`）<br>`app/agent_runtime/registry.py`（`ToolExecutor` 统一拦截翻译与 `agent.error_code` 埋点）<br>`app/application/capabilities/*`（适配层负责把 `httpx`/SDK 异常翻译为标准 `TimeoutError` 或 `ToolExecutionError`，禁裸抛原异常） | **不打崩 Agent 进程**：<br>• 同步 Loop 中包装为 `ToolResult(status="tool_error"\|"invalid_input"\|"denied", error_code=...)` 回流给模型改道<br>• 异步后台任务中按 `error_code` 触发预声明降级或落库失败态 |
| **终态投影：领域交付标签**（非异常） | 经过重试/回流/降级后，最终落库并呈现给用户的诚实状态与可读说明 | `app/contexts/*/domain/`（如 `ArtifactWorkspace` 的 `DeliveryGrade`、`ReviewWarningCode`、`ProductionFailureReason`）<br>`app/application/commands/`（将 `ToolErrorCode` 映射为中文提示） | **产品/前端展示**：诚实标注草稿、降级来源或失败原因，绝不向用户拼接供应商报错原文或裸英文错误码（如 `execution_failed`） |

### 6.2 真实调用链路中的捕捉、重试与降级

按真实请求流向，分为**同步对话链路**与**异步重任务链路**两条标准路径：

#### 1. 同步对话链路（网关退避 + 工具错误回流模型）

```mermaid
sequenceDiagram
    participant User as 用户 / Coordinator
    participant RUNNER as Agent Loop
    participant LLM as LLM 网关
    participant Exec as ToolExecutor
    participant Ext as 工具实现 / 外部服务

    User->>RUNNER: 发起一轮对话 (建立共享预算)
    loop 有界轮次 (未触顶且未取消)
        RUNNER->>LLM: 请求规划或生成
        alt 系统运行级瞬态故障 (429 / 5xx / 流空闲断连)
            LLM-->>LLM: 网关内有界指数退避 + 抖动 + Retry-After
        else 不可重试 / 预算耗尽 / 用户取消
            LLM-->>RUNNER: 返回 Agent 闭集 error_code
            RUNNER-->>User: 保底收敛 / 诚实交付已有草稿
        end
        LLM-->>RUNNER: 返回 tool_call 请求
        RUNNER->>Exec: 调用 Tool (下传 remaining_model_time)
        Exec->>Ext: 执行 Handler / 外部 HTTP
        alt 工具失败 (httpx 超时 / 5xx / 入参错 / 越权)
            Ext-->>Exec: 翻译为 TimeoutError / ToolExecutionError
            Exec-->>RUNNER: ToolResult(status=tool_error, error_code=tool_timeout/tool_unavailable) + 埋点
            Note over RUNNER: 不由代码死循环重试，回流给下一轮模型自主修参/换工具/降级
        else 工具成功
            Ext-->>Exec: 返回校验后的结构化结果
            Exec-->>RUNNER: ToolResult(status=ok, data=...)
        end
    end
    RUNNER-->>User: 经出口 Gate 校验后交付最终结果
```

#### 2. 异步重任务链路（防重发 + 预声明语义降级）

生图等重耗时工具拆入 Celery（如 `media_job`）后已脱离同步 Loop，必须把**防重复扣费**与**按需降级**收口在同一条确定性链路中：

```mermaid
sequenceDiagram
    participant Sync as 同步对话链路
    participant Worker as 异步 Worker (media_job)
    participant Exec as ToolExecutor
    participant Img as 生图服务 (qwen-image)
    participant Search as 联网搜图 (web.search)
    participant Review as 独立交付验收

    Sync->>Worker: 入队任务 (附带模型按语义声明的可选 fallback_search_query)
    Worker->>Worker: 1. 锁记录并落库 status=running (Claim before external I/O，严禁重发不确定调用)
    Worker->>Exec: 2. 调用 media.generate_image (消费剩余预算)
    Exec->>Img: 请求生图
    alt 生图成功
        Img-->>Exec: 返回 PNG
        Exec-->>Worker: ToolResult(ok)
        Worker->>Review: 3. 交付验收
        Review-->>Worker: 通过 -> 原子发布新版本 (illustration)
    else tool_timeout / tool_unavailable 且带 fallback_search_query
        Img-->>Exec: 超时或上游不可用 -> 翻译为闭集 error_code
        Exec-->>Worker: ToolResult(tool_error, tool_timeout/tool_unavailable)
        Worker->>Exec: 3. 触发受控降级: 调用 web.search(mode=image)
        Exec->>Search: 检索并校验候选参考图
        Search-->>Exec: 返回带来源的参考图
        Exec-->>Worker: ToolResult(ok)
        Worker->>Review: 4. 独立验收图文一致性
        Review-->>Worker: 通过 -> 转为带署名的 photo 块 + 诚实提示发布
    else 不可降级或降级失败
        Worker->>Worker: 落库 status=failed + 受控中文原因 + 保留重试入口
    end
```

**重试与降级的三条硬红线：**
1. **三类严禁自动重试**：① 用户主动取消或外层截止时间已到；② 确定性 `4xx` 契约/入参/权限错误；③ **已派发且不确定是否已执行/扣费的外部写或重型生成调用**（遵守“先落库 `running` 再调外部 I/O”）。
2. **语义降级不靠关键词/正则**：是否允许降级到联网参考图，由上游创作模型按语义显式输出可选字段 `fallback_search_query`（适合参考图题材填写，纯原创定制画面留空），禁止用正则匹配用户原话决定降级。
3. **诚实标签、禁止冒充**：降级产物必须如实变更块形态并保留来源署名（如转为带 `source_title` / `source_url` 的 `photo` 块，并明确提示“AI 生图超时，已提供联网参考图，可继续要求重绘”），禁止用检索图冒充原创 AI 插画。

### 6.3 全链路超时治理

超时治理不靠单一写死秒数，而由**四层机制**协同保证：

1. **分层预算与代码硬上限（Ceiling）**
   - 每个 Tool 在 `app/agent_runtime/tools/*.json` 中声明代码级 `timeout_ms` 上限；Admin 快照仅可收紧、不可突破该上限（`tool_catalog.py` 启动校验）。
   - 按能力形态分级设定上限：轻量只读检索（如 `web.search` 约 8s）、同步重型多模态生成（如 `media.generate_image` / `media.edit_image` 需覆盖模型生成与结果下载转码，如 205s = 200s 生成 + 5s 下载转码；作品创建与修订 `artifact.create_or_revise` 为 200s）、常规 LLM 推理与流式调用各自独立预算。
2. **共享截止时间向下传递（Budget Propagation）**
   - `ToolExecutor` 按 `spec.timeout_ms` 建立本次调用的共享截止时间（`model_time_budget`），内层只能缩短、不能延长外层预算。
   - **硬约束**：工具实现内的一切模型请求与非模型 HTTP I/O（如生图请求、下载结果图、外部解析）必须动态消费 `remaining_model_time()` 作为请求超时（可设安全下限保护），严禁在工具代码里硬编码一个与 `timeout_ms` 脱节的常量超时。
3. **区分“流空闲超时”与“总墙钟超时”**
   - 流式 LLM 调用应区分建链/首包超时与流空闲超时（持续产出 token 时不因总耗时误杀，仅在静默超阈值时判定卡死并触发重连或降级）。
   - 天然耗时数十秒以上的非流式重任务（如文生图、多页批改求解）一律走异步后台队列 + 状态轮询/事件通知，不在同步 HTTP 对话请求中阻塞等待。
4. **取消与事务安全边界**
   - 无数据库会话的只读 Tool 在有界线程池中受 `timeout` 约束执行，超时即返回 `tool_timeout` 并丢弃迟到结果；并发槽位满时立即返回 `tool_capacity_exhausted`，避免雪崩排队。
   - `access="command"` 写型 Tool 及持有 `ToolContext.db` 的只读 Tool 留在调用线程，采用协作式截止时间与 Domain 命令幂等键保护，严禁将共享 DB Session 脱离请求线程放入超时后仍继续运行的后台任务。
