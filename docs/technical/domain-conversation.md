# 读学系统 — Conversation Domain & 教育通用 Agent 编排设计

> 状态：目标演进设计（取代原 `Companion Orchestration` 三分类路由，对齐双端统一教育通用 Agent 与 `1:N` 多对话） · 版本 v1.4 · 2026-12-15
> 方法：[domain-driven-design skill](../../.cursor/skills/domain-driven-design/SKILL.md)  
> 关联：[DDD 系统总览](ddd-overview.md) · [ArtifactWorkspace 领域](domain-artifact-workspace.md) · [Tutoring 领域](domain-tutoring.md) · [ProblemSolving](domain-problem-solving.md) · [Agent 配置设计](design-agent.md) · [教育通用 Agent PRD](../product/prd-edu-agent.md)

全系统 Domain Inventory、Domain Map 与分层图唯一归属 [ddd-overview.md](ddd-overview.md)。本文件定义 **`Conversation`（Supporting Domain）**——负责双端 `1:N` 多对话线程、实时对谈生命周期与交互信封契约——以及位于 Application 层的 **`EduAgentOrchestrator`（Process Manager）** 与代码级 **`RolePolicy`**。

---

## 一、边界与统一语言

### 1.1 职责与非目标
- **职责**：
  1. 管理双端账号（`owner_id + owner_role`）下的 **`1:N` 多对话线程（`ConversationThread`）**：默认续接最近活跃的 1 个对话，支持按需新建、切换、重命名、删除与清空可见历史（`history_generation`）；
  2. 管理每次复合目标执行的运行态投影（`AgentRun`：规划步骤、工具进度、SSE 推送与取消）；
  3. 在 Application 层通过 **`EduAgentOrchestrator`（Process Manager）** + 代码级 **`RolePolicy`** 执行 Goal-Driven Agent Loop，按角色裁剪可用 Skills/Tools 与必经 Gates，协调 `Tutoring`、`ArtifactWorkspace`、`ProblemSolving`、`Study`、`Memory` 与 `Evaluation`；
  4. 维护[实时对谈](topic-live-talk.md)的准备、确认、接通、结束与复盘状态。场景策略由 Agent 决定，报告版本和保存由 ArtifactWorkspace 管理。
  5. 守卫**关闭词汇表交互信封协议**，防止模型直接发明前端 UI 协议。
- **非目标**：
  - **绝不成为拥有业务规则的“上帝 Domain”**：不拥有作业答案保护状态机（归 [Tutoring](domain-tutoring.md)）、不拥有产物版本链与核验规则（归 [ArtifactWorkspace](domain-artifact-workspace.md)）、不拥有客观求解器（归 [ProblemSolving](domain-problem-solving.md)）；
  - 原 `planning` / `reflection` 路由与 Handoff 状态机彻底移除。

### 1.2 上下游契约

| 方向 | Domain / 契约 | 集成方式 | 说明 |
| :--- | :--- | :--- | :--- |
| 上游 | `Identity & Relationship` | Authorization ACL | 校验 `owner_id`、`owner_role`（`guardian \| ward`）；成人显式携带 `context_ward_id` 时强制校验 `verify_ward_access` |
| 下游（写委派） | `Tutoring` | 强护栏 Tool 委派（`tutoring.run_homework_turn`） | Ward 作业/答疑意图委派既有 `tutoring_workflow` 执行答案保护与《独立解题凭证》 |
| 下游（写委派） | `ArtifactWorkspace` | Application Command 调用 | 编排产出或修订多形态教育产物时调用 `Create/Publish/ReviseEduArtifact` |
| 下游（只读） | `ProblemSolving` | Tool ACL | 求解、整页批改核验与变式出题自解自验 |
| 双向 | `Study` | `GetWardFocusState` ACL + `HelpOfferReady.v1` / `HelpOfferPresented.v1` | 读取 Ward 当前 Sprint 专注态驱动软守护；接收并回执观察求助邀请 |
| 下游（只读） | `Memory` & `Evaluation` | `MemoryBundle` / `GetRecentReportSummary` ACL | 仅在成人显式绑定 `context_ward_id` 时**严格只读**读取学生近期卡点与实况摘要，**零隐式写回** |

成人线程按当前历史代次和体验模式读取已交付的问答。入口统一构建线程历史投影：文字窗口按时间顺序保留最近最多 8 条发言（总计最多 2400 个字符），同时保留历史轮次带图的脱敏引用编号（`image_refs`，如 `hist_img_1`，不内联图片字节、不暴露原始 OSS key）与请求内受权映射表（`authorized_history_images`），并按需附带前序产物摘要与答疑结构化题面摘要。讲解与引导沿用各自的题目窗口并补入之后的普通回复和产物交付说明；显式签名转讲解仍使用移交的题目上下文。

### 1.3 统一语言

| 术语 | 本域中的含义 | 明确不是 |
| :--- | :--- | :--- |
| `ConversationThread` | 线程聚合根，代表归属某账号/角色的一条独立对话线程（支持 `1:N`） | 业务学习会话（`TutoringSession`）或教育产物（`EduArtifact`） |
| `ConversationMessage` | 线程内单条可见消息实体（含文本、私有附件引用、关闭词汇表 `interaction_envelope`） | 领域事实账本或模型原始草稿 |
| `LiveTalkSession` | 一场实时对谈的独立聚合根，通过 `thread_id` 引用所属线程 | 线程内部实体或持续占用的 AgentRun |
| `AgentRun` | 单次用户输入在 `EduAgentOrchestrator` 内的有界执行实例（共享回执记录终态，Redis 传递进度与取消通知） | 新的业务 Domain 或持久化聚合根 |
| `RolePolicy` | 代码级强制的角色能力与护栏策略，按 `guardian \| ward` 锁定工具白名单与必经 Gates | 前端隐藏按钮或可被 Prompt 覆盖的软提示 |
| `EduSkill` | 统一声明式教育技能 SOP（元数据 + Markdown `instructions`），详细契约见 [design-agent.md §4.5](design-agent.md#45-skill-契约与渐进式激活教育通用-agent-一等对象) | 独立业务 Domain |
| `FocusBoundaryState` | Ward 是否处于进行中 Sprint 或存在未完成受保护作业题的只读快照 | 强制锁屏或硬封禁状态 |

---

## 二、Domain Model

### 2.1 Aggregate Map
一个线程可以发起多场对谈。每场对谈以 `session_id` 独立处理回调和超时，无需载入全部历史。应用层校验线程归属、历史代次与清空版本，开始时先锁线程再锁会话，保证同一线程只启动一个实例。推理、创建实例和停止实例均在数据库事务之外执行。

复盘交付通过应用层协调，在一次短事务中创建报告版本、追加原线程回执并完成复盘状态。聚合之间只记录 ID。独立的 Study 提醒仍通过 Outbox 传递。

### 2.2 Aggregate Root Summary

| Aggregate Root | Consistency boundary | Business responsibility |
| :--- | :--- | :--- |
| `ConversationThread` | 单条对话线程的归属（`owner_id` + `owner_role`）、`title`、可选成人只读 `context_ward_id`、状态（`active \| deleted`）、`history_generation`、可见消息追加与最后活跃时间 | 守卫账号与角色归属隔离、成人绑定学生校验前置、可见历史代际递增（丢弃旧代迟到回调）与软删除终态 |
| [`LiveTalkSession`](../../duxue-server/app/contexts/companion/domain/live_talk.py) | 一场对谈的准备版本、确认后的约定、通话和复盘状态 | 拒绝过期确认与重复启动。通话后允许单独重试失败的复盘 |

### 2.3 Entity & Value Object Inventory

| Object | Kind | Identity | Behavior and invariant responsibility |
| :--- | :--- | :--- | :--- |
| `TalkBrief` | Value Object | None | 会前每次补充生成新值，确认后冻结，供实时指令生成与会后复盘共用 |
| `LiveTalkEvent` | Entity（归属 `LiveTalkSession`） | `session_id + event_id` | 逐条持久化及去重，跟踪投递状态，复盘按需读取已提交的证据 |
| `ConversationMessage` | Entity（归属 `ConversationThread`） | `message_id` | 线程内 append-only 消息，记录 `sender`、`history_generation`、正文、授权附件键与关闭词汇表 `interaction_envelope`（含可选 `artifact_id`） |
| `InteractionEnvelope` | Value Object | None | 关闭词汇表投影：`kind` 仅允许 `text \| text_visual \| pronounce \| artifact_card \| focus_guard_prompt \| help_offer`；模型不得直接构造 |
| `RolePolicyDecision` | Value Object | None | 给定角色、专注态与显式绑定关系后产出的不可变执行许可：允许工具集、必经 Gate 清单与是否允许只读学生上下文 |

### 2.4 Aggregate Internal UML & Lifecycle

- **图源**：本文 §2.4 Mermaid（与 §2.3 Entity Inventory 严格一致；线程不变量由 `ConversationThread` 守卫，应用层在调用前执行 `RolePolicy` 授权）。

```mermaid
classDiagram
    class LiveTalkSession {
        +session_id: UUID
        +thread_id: UUID
        +status: str
        +review_status: str
        +start(occupied, revision)
        +end()
        +retry_review()
    }
    LiveTalkSession "0..*" --> "1" ConversationThread : thread_id
    LiveTalkSession "1" *-- "1" TalkBrief
    LiveTalkSession "1" *-- "0..*" LiveTalkEvent
    class ConversationThread {
        +thread_id: UUID
        +owner_id: UUID
        +owner_role: guardian | ward
        +title: str
        +context_ward_id: UUID?
        +status: active | deleted
        +history_generation: int
        +updated_at: datetime
        +append_message(msg, expected_generation)
        +rename(title)
        +bind_readonly_ward(ward_id?)
        +clear_visible_history()
        +soft_delete()
    }
    class ConversationMessage {
        +message_id: UUID
        +history_generation: int
        +sender: user | assistant
        +content: str
        +attachment_keys: list
    }
    class InteractionEnvelope {
        +kind: text | text_visual | pronounce | artifact_card | focus_guard_prompt | help_offer
        +parts: list
        +artifact_id: UUID?
    }
    ConversationThread "1" *-- "0..*" ConversationMessage : owns visible messages
    ConversationMessage "1" *-- "0..1" InteractionEnvelope : closed-vocabulary projection
```

**生命周期状态图（`ConversationThread.status`）**：
```mermaid
stateDiagram-v2
    [*] --> active: CreateConversationThread
    active --> active: AppendMessage / Rename / BindReadonlyWard / ClearVisibleHistory
    active --> deleted: DeleteConversationThread (终态，拒绝迟到写入，不删已保存 EduArtifact)
```

### 2.5 应用层授权策略：`RolePolicy`（代码级强制，不可被配置或 Prompt 绕过）

- **输入 / 输出**：`(owner_role, focus_state?, bound_ward_id?) -> RolePolicyDecision`

| 策略项 | `teacher` / `coach` / `guardian`（成人策略） | `ward`（学生策略） |
| :--- | :--- | :--- |
| 独立使用前提 | **无需绑定学生**即可直接开启多对话使用工作台（满足 G4 教师独立使用场景） | 绑定自身 Ward 身份 |
| `problem_solving.solve_and_verify` | 允许（核验结论与推导可直接展示与编排） | 仅内部私有基线，**禁止向 Ward 透出最终答案与完整解法** |
| `edu.worksheet_grading` / `edu.lesson_pack` | 允许（批改存疑标待复核；出题强制自解自验） | **禁止（RolePolicy 硬剔除）** |
| `ward_context.read_summary` | 仅当线程显式绑定 `context_ward_id` 且通过 `verify_ward_access` 时**严格只读** | 仅隐式读取自身答疑必要上下文 |
| `edu.creative_studio`（画图/故事/卡片） | 允许 | 允许，但**必经 `ward.anti_ghostwriting`**；专注态偏题先温和提醒 |
| `edu.interactive_courseware` | 允许（含解题动态演示） | 允许原理演示，作业上下文必经视觉防泄题检查 |
| 写回 `Memory` 权限 | **永不自动写回**学生客观能力画像 | 仅作业答疑写教学事实；自由创作经 `ArtifactWorkspace` 写独立 `Interest Signal` |

---

## 三、Application 层：`EduAgentOrchestrator` 与 Commands

### 3.1 Goal-Driven Agent Loop 时序图（Process Manager）

> 引擎（`agent_runtime/loop.py`）、驾驶舱总控台（`application/agent_entry/`）与业务积木（`application/capabilities/`）的分层架构唯一归属 [design-agent.md §2.1](design-agent.md#21-运行架构引擎--图纸--业务积木)。本节定义动态 Loop 内的错误回流、Gate 反馈改写与保底收敛契约。

```mermaid
sequenceDiagram
    actor U as Teacher / Coach / Guardian / Ward
    participant IF as Interface (FastAPI / SSE)
    participant ENTRY as agent_entry/ (Coordinator + RolePolicy + FocusGuard)
    participant ENGINE as agent_runtime/loop.py (动态 Loop 引擎)
    participant REG as agent_runtime/registry.py (SkillRegistry + ToolExecutor)
    participant GATE as agent_runtime/gates.py (protected 硬拦截 / standard 软警示)
    participant CAP as capabilities/<业务>/ (Tool & Workflow 积木)
    participant CV as ConversationThread Commands
    participant Q as 受权上下文查询

    U->>IF: 自然语言 + 多图输入（可选 thread_id / context_ward_id）
    IF->>ENTRY: StartAgentRun(actor, role, thread_id?, message, attachments)
    ENTRY->>CV: 确保/加载 ConversationThread 并追加用户消息（短事务）
    ENTRY->>Q: 按身份与线程代次加载材料、专注状态和已授权摘要
    Q-->>ENTRY: 版本化片段或缺失原因
    ENTRY->>ENTRY: RolePolicy 裁剪角色上限 + FocusGuard 专注态判断
    alt Ward 处于专注态且意图为偏题娱乐创作（未显式确认切换）
        ENTRY->>CV: 追加 focus_guard_prompt 温和专注提醒
    else 正常执行（首轮仅暴露极简 Skill 目录 + 安全只读基础工具）
        ENTRY->>ENGINE: 启动有界 Agent Loop（max_steps / timeout / token 预算）
        loop 有界规划与工具循环（支持错误回流与改写）
            ENGINE->>REG: 可选调用 agent.load_skill 注入 SOP 与专属工具，或调受权 Tool
            REG->>GATE: 执行前复核权限、取消、预算和写入门禁
            break 拒绝或已取消
                GATE-->>ENTRY: 不执行该动作，保留已提交结果
            end
            REG->>CAP: 调用已授权能力，写操作由所属领域命令处理
            CAP-->>REG: 结构化结果或 ToolErrorCode（不因单次 tool_error 直接终止 Run）
            REG-->>ENGINE: ToolResult 回流至上下文，由模型决定重试、绕行或降级
            opt 产生待交付候选时，必须检查
                ENGINE->>GATE: 执行本轮登记的 required_gates
                alt protected Gate 返回 deny（硬红线）
                    GATE-->>ENGINE: 返回结构化 reason_code 回流上下文，触发有界改写（至多 2 次）
                else standard Gate 返回 deny / unknown（软质量）
                    GATE-->>ENGINE: 放行并附带 warning / review_notes，不丢弃草稿
                end
            end
        end
        opt 步数或调用预算耗尽且尚未 respond
            ENGINE->>ENGINE: 执行 1 次保底收敛步（Final Synthesis：总结已完成部分、已落盘草稿与卡点）
        end
        ENGINE->>GATE: 复核最终交付，含保底回复，强制门禁失败时仅返回安全提示
        ENGINE-->>ENTRY: AgentRunOutcome（正文 + artifacts[] + warnings[]）
        ENTRY->>CV: 按 expected_generation 追加助手回复与关闭词汇表信封（短事务）
    end
    ENTRY-->>IF: SSE 流式进度 + 最终回复 + Artifact 引用卡片（含交付成色与审校提示）
```

#### Sequence Diagram Participant Inventory

| Participant | Canonical type | Owned responsibility |
| :--- | :--- | :--- |
| Teacher / Coach / Guardian / Ward | Actor | 发起对话、新建/切换线程、下达复合教育或创作目标 |
| Interface (FastAPI / SSE) | Interface | 鉴权、参数与 `verify_ward_access` 校验、SSE 推送与错误映射 |
| `agent_entry/`（`Coordinator` + `RolePolicy` + `FocusGuard`） | Process Manager | 对话总控台：代码级裁剪角色工具/Skill/Gate 白名单、Ward 专注态检查、装配参数驱动 `loop.py` 及结果落库 |
| `agent_runtime/loop.py` | Infrastructure | 零业务逻辑的动态有界循环：管理规划、工具错误回流、Hard Gate 反馈改写与预算耗尽时的保底收敛步 |
| `agent_runtime/registry.py` | Infrastructure | 统一 `SkillRegistry` / `ToolRegistry` / `ToolExecutor`：Schema 校验、鉴权、超时隔离、闭集 `ToolErrorCode` 翻译与 Langfuse 埋点 |
| `agent_runtime/gates.py` | Infrastructure | 共用 `GateVerdict` / `GatePolicy` 执行 `protected`（硬拦截）与 `standard`（软警示）门禁 |
| `capabilities/<业务>/` | Command / Query | 按业务能力垂直内聚的 Python 积木（Tool Handlers + Workflow 节点实现），经 `commands/` 写业务事实 |
| 受权上下文查询 | Query | 按需组合授权的材料、Study、Memory 与 Evaluation 查询 |
| `ConversationThread Commands` | Command | 短事务管理多对话线程、消息追加与 `history_generation` 守卫 |

#### 双端执行与重试（目标设计）

服务端按[能力注册与发布检查](design-agent.md#46-双端能力注册与发布检查目标设计)确定可用集合。学生与成人可用的技能不同，但都通过同一执行器处理直接回答、只读工具、技能调用与澄清。用户目标随对话更新，`sub_goal` 仅表达单步指令。执行器只维护本轮进度，专业领域独立检查并提交业务结果。

| 情况 | 处理与一致性 |
|---|---|
| 同一轮重发 | `owner + thread_id + history_generation + command_id` 定位回执。摘要覆盖消息、附件、显式选择与引用。首次受理时绑定线程与代次，重发先按账号和命令查绑定，禁止跨代重放。相同请求返回原进度或结果，同键异载报冲突 |
| 同一技能多次使用 | 接受新步骤时分配稳定的 `step_id`，写命令由轮次与步骤派生幂等键。不同片段、输出对象或修订可复用技能。执行预算按实际调用累计，不能因重选技能重置 |
| 无进展或响应丢失 | 同一动作、规范化输入、来源版本、目标片段及结果状态没有变化时停止重复调度。结果不明先查原回执，可重试失败沿用原键。不可恢复时说明缺口。参数变化也不能突破总预算 |
| 输入或权限变化 | 新一轮重算授权与教学策略。撤权、取消后停止后续调用。清空线程按代次拦截迟到消息，产物写回另按修订槽与版本校验。取消不撤销已提交的其他领域结果 |
| 部分完成 | 区分已交付、制作中、待澄清、失败与取消。重新连接按线程和命令重取已提交结果。工具已受理不能宣称成果已就绪，中间结果默认留在执行上下文 |

执行记录与幂等回执属于应用过程状态。模型调用在事务外完成，写入前重新验证，任一已完成步骤都不依赖整轮长事务。多实例恢复须能查到共享回执，进程内运行缓存只用于加速。回归覆盖同一技能制作两份角色卡、同一请求网络重发、第二步失败及取消后迟到。

目标设计中，PostgreSQL 保存运行回执，Redis 传递实时通知。仅允许从 `running` 条件更新到 `completed`、`failed` 或 `cancelled`。完成与取消并发时，先提交者确定终态，另一方读取已有结果。只有成功转为取消时才发取消通知。执行器在下一次调用前重查状态，通知丢失也不能恢复已取消的运行。共享回执和终态竞争处理仍需实现与验证。

#### 第一阶段实现边界

- **调度**　[双端执行入口](../../duxue-server/app/application/agent_entry/selected_skill.py)共用运行引擎、只读工具执行器和能力校验。成人复合任务最多执行三步技能。按技能、去除首尾空白的步骤指令、已授权的有序附件及是否仅作中间材料判重。不同材料或不同交付目标可以复用同一技能。当前一轮只接受一个活动产物版本与修订位置，互动课件仍只有一个异步制作槽位。不同措辞可能指向同一目标，最终由调用上限兜底。
- **重发与部分交付**　成人线程沿用 `GuardianConversationTurn` 唯一键，提交前锁定线程再读回执，文档和回复一起提交。新回执校验请求摘要、技能选择和历史代次。并发重发可能重复调用模型，已提交的文档只保存一次。课件命令按线程、代次和命令派生键，直接生图按创作步骤与工具参数派生键。后续规划失败时保留已通过核验的成果。清空对话使迟到回复失效。
- **取消**　[通用循环](../../duxue-server/app/agent_runtime/loop.py)在规划返回和调用工具前检查取消，终态竞争由进程内运行记录的锁裁决。学生端另有持久化命令与 Run 校验。成人端能跨实例读取已提交的对话结果，在途运行仍未实现跨实例取消与恢复。取消不撤销已经提交的领域操作。
- **学生端**　[对话协调器](../../duxue-server/app/application/agent_entry/companion_coordinator.py)保留教学策略与专注守护。模型仅在存在有效 Sprint 且选择自由创作时额外判断偏题，发出提醒前复查挑战状态。缺失教学策略时回到受保护辅导。带图创作要求防代写审核与绘本生成都支持图片，缺图或审核拒绝时不生成。学生入口没有成人课件写入权，显式请求返回 501，模型误选时提示当前限制。
- **学生端只读结果**　普通回复可使用本轮裁剪观察。带附件直答仅在无专注限制时开放，须完成裁剪，并由独立审核结合原图明确排除答案泄露和作业保护场景，否则进入受保护辅导。搜图只展示本轮检索且通过图片审核的照片，审核不通过时保留可用文字。

#### 行动提议与执行授权

**目标设计，双端共用。** 在 `MainAgentStep.action` 的 `respond / call_read_tool / run_skill` 之外增加 `propose`。Conversation 定义不可变的 `ActionProposal` 值对象，随回复保存。提议本身没有工具调用权，无需专用 Tool、Agent、Workflow 或空 Artifact。关联的待确认状态与回执由 Conversation 管理。

**确定性授权。** Prompt 可以建议行动。服务端按已注册能力的成本档位、执行方式、角色及预算判定是否需要授权。高成本制作和异步制作均需有效的结构化授权，未知成本的制作按需确认处理。模型声明、自然语言、`skill_hint` 和内部派发参数均不能充当授权凭据。禁止用关键词推断用户已确认。

| 可验证输入 | 服务端执行策略 |
| --- | --- |
| 已鉴权的用户制作操作，如本轮显式选择的 `requested_artifacts` | 校验角色、类型及材料范围，为选中项生成 `explicit_request` 授权，直接执行并展示进度 |
| 用户确认仍有效的提议 | 校验绑定范围后生成 `confirmed_proposal` 授权，只执行提议中的行动 |
| 仅有自然语言制作请求，或 Agent 主动建议制作 | 对需授权的制作统一先提议，给出即时帮助、用途、预计等待和「制作 / 继续讲解」选择 |
| 已登记的低成本同步说明、内联图示 | 可随回复交付，仍须通过角色与内容审核 |
| 能力不可用或角色无权 | 不展示可确认按钮，提供现有能力能完成的帮助 |
| 对外分享或发布 | 另行授权，制作许可不涵盖传播 |

服务端构造 `ExecutionAuthorization(source, skill_id, scope)`，范围绑定用户、对话代次、请求或提议 ID、目标操作、材料版本和预算。只信任用户命令入口校验后的原始结构化选择，不能从模型生成或内部补全的字段反推授权。每次写入或入队前检查范围，复合任务新增的其他高成本步骤须分别授权。缺授权的 `run_skill` 转为提议，不能先制作后确认。

受保护辅导先走 Tutoring，审核后的回复可以附带同一提议。当前 Ward 尚无成人课件写入权，四季演示须等学生可用的原理演示能力及审核路径上线后才可提议。

**协议与恢复**

1. 模型输出 `answer` 与 `proposal{skill, title, description, instruction}`，仅 `propose` 携带提议。服务端固定用户、对话代次、来源消息、授权材料及版本、指令摘要与失效时间，生成 `proposal_id`。客户端只接收展示信息、标识及有效期。预计耗时由系统依据历史估计，数据不足时只提示需要等待。
2. 提议随本轮回复提交为 `pending`，结束当前 Run。确认命令只带提议 ID、选择及幂等命令 ID。客户端不能改写 Skill、指令、来源或权限。用户修改要求时废弃旧提议，按新请求决策。拒绝后继续讲解，换话题不触发执行，过期或清空后失效。
3. 确认时重验身份、代次、引用、角色、专注策略、预算与当前版本兼容性。权限撤回时拒绝，材料或范围变更时重新提议。条件更新 `pending → accepted` 与写入执行命令同事务，以提议 ID 去重。并发确认、重发与断线恢复返回同一回执。确认和拒绝竞态只允许一个结果。
4. Runtime 用已校验指令启动既有 Skill，无需模型重新规划。展示进度，允许继续对话。完成后按原会话代次关联产物，失败或取消时返回真实状态，迟到结果不得写回已清空的会话。只有后续可归属的学生表现才进入[教学闭环](domain-tutoring.md#以学生理解证据为驱动的教学闭环)。

**兼容现有课件推荐。** [成人复合入口](../../duxue-server/app/application/agent_entry/selected_skill.py)与[讲解入口](../../duxue-server/app/application/capabilities/workspace/guardian_mentor.py)统一生成 `ActionProposal`。Web 和 App 优先展示新卡片，同一提议只展示一次。迁移期 `recommend_courseware` 仅作旧客户端展示投影。旧按钮须由服务端按来源消息解析并校验唯一有效提议，不能信任客户端回传的提示词或附件。无可靠绑定时要求重新确认，已有课件仍可打开。待两端支持新协议且旧回执可重放后，移除旧字段写入。

### 3.2 State-change Trigger Matrix

| Trigger and source | Trigger class | Interface / entrypoint | Receiving Command / PM | Aggregate / domain method | Local domain event | Outbox / next action | Consistency, idempotency, failure |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 用户新建对话 | User/API intent | `POST /v1/conversations` | `CreateConversationThread` | `ConversationThread.create()` | `ConversationThreadCreated` | 返回 `thread_id` | 短事务；幂等键 `owner_id + command_id`；越权 `context_ward_id` 返回 `403` |
| 用户重命名 / 切换只读关联孩子 | User/API intent | `PATCH /v1/conversations/{id}` | `UpdateConversationThread` | `rename()` / `bind_readonly_ward()` | `ConversationThreadUpdated` | 刷新列表 | 短事务；仅成人角色允许绑定 `context_ward_id` |
| 用户删除对话 | User/API intent | `DELETE /v1/conversations/{id}` | `DeleteConversationThread` | `soft_delete()` | `ConversationThreadDeleted` | 作废在途旧回调，**不删已保存产物/学习事实/记忆** | 短事务；幂等返回 `204` |
| 用户清空当前对话可见历史 | User/API intent | `POST /v1/conversations/{id}/clear` | `ClearThreadHistory` | `clear_visible_history()` | `ThreadHistoryCleared` | 递增 `history_generation` | 短事务；幂等键 `thread_id + command_id` |
| 用户发起对话或复合任务 | User/API intent | `POST /v1/agent/turns` | `StartAgentRun` → `EduAgentOrchestrator` | `append_message()` + `RolePolicy` | `AgentRunStarted` | SSE 推送进度；委派 `Tutoring` / `ArtifactWorkspace` | `command_id` 幂等；迟到写入校验 `thread_id + history_generation` |
| 用户取消在途长任务 | User/API intent | `POST /v1/agent/runs/{id}/cancel` | `CancelAgentRun` | 条件提交取消终态，再通知执行器 | `AgentRunCancelled` | 终止后续模型/工具调用 | 幂等返回 `200`，已提交数据不回滚 |
| Study 推送卡壳求助邀请 | Cross-domain event | Outbox Consumer (`HelpOfferReady.v1`) | `PresentHelpOffer` | 追加 `help_offer` 信封至活跃 Ward 线程 | `HelpOfferPresented` | Outbox 发 `HelpOfferPresented.v1` → `Study` | 幂等键 `offer_id + version`；不抢占正在进行的答疑回复权 |

Guardian Web 的 `POST /v1/agent/turns` 支持可选 `requested_artifacts`，可选值为 `grading_report`、`lesson_pack`、`interactive_courseware`。有选择时要求已授权的成人工作对话、`guardian_explain` 模式，与单一 `skill_hint` 互斥。按批改、练习、课件交付顺序复用已加载 Skill 与核验门禁；课件返回制作指令后，宿主以该轮消息 ID 幂等启动制作并读取实际版本。缺省或空集合沿用自主规划。重复提交同一命令时校验所选交付物一致。

### 3.3 Complete Command Cards（覆盖全部写命令）

#### 1. `CreateConversationThread`
```python
class CreateConversationThreadInput(BaseModel):
    owner_id: UUID
    owner_role: Literal["guardian", "ward"]
    command_id: str
    title: str | None = Field(default=None, max_length=80)
    context_ward_id: UUID | None = None  # 仅成人角色允许传入
```
- **授权与行为**：Ward 传入 `context_ward_id` 返回 `403`；成人传入时强制 `verify_ward_access`；短事务创建 `active` 线程，幂等键 `owner_id + command_id`。

#### 2. `UpdateConversationThread`
```python
class UpdateConversationThreadInput(BaseModel):
    owner_id: UUID
    thread_id: UUID
    title: str | None = Field(default=None, min_length=1, max_length=80)
    context_ward_id: UUID | None = None
    clear_context_ward: bool = False
```
- **授权与行为**：校验所有者与 `status=="active"`；更新 `context_ward_id` 前校验绑定权限；由用户显式指定目标学生或另开线程。指代不明时先询问；读取学情时校验目标 Ward 授权，旧消息中的学生事实不得自动归给新目标。

#### 3. `DeleteConversationThread` & `ClearThreadHistory`
```python
class DeleteConversationThreadInput(BaseModel):
    owner_id: UUID
    thread_id: UUID

class ClearThreadHistoryInput(BaseModel):
    owner_id: UUID
    thread_id: UUID
    command_id: str
```
- **规则**：`Delete` 置 `deleted` 终态并递增 `history_generation` 作废在途回调，幂等返回 `204`；`Clear` 仅递增 `history_generation` 重置短期可见列表；**两者均绝不删除 `EduArtifact`、`Tutoring` 教学事实或 `Memory`**。

#### 4. `StartAgentRun` & `CancelAgentRun`
```python
class StartAgentRunInput(BaseModel):
    owner_id: UUID
    owner_role: Literal["guardian", "ward"]
    command_id: str
    thread_id: UUID | None = None        # 缺省自动续接最近活跃线程或新建
    message_text: str = Field(max_length=4000)
    attachment_keys: list[str] = Field(default_factory=list, max_length=8)
    context_ward_id: UUID | None = None
    material_refs: MaterialRefs = Field(default_factory=list)  # 见 §4.1
    confirm_leave_focus: bool = False    # Ward 收到专注提醒后显式确认切换自由探索

class CancelAgentRunInput(BaseModel):
    owner_id: UUID
    run_id: UUID
```
- **事务与失败**：`StartAgentRun` 短事务落用户消息并创建 `run_id`，随后在事务外执行有界 Agent Loop；回复写回时严格校验 `thread_id + history_generation`，若线程已删或清空则丢弃迟到结果；`CancelAgentRun` 幂等返回 `200` 和实际终态。

#### 5. `PresentHelpOffer`（入站集成事件 Command）
```python
class PresentHelpOfferInput(BaseModel):
    event_id: UUID
    ward_id: UUID
    offer_id: UUID
    version: int
    prompt_text: str
    expires_at: datetime
```
- **入口与规则**：由 `HelpOfferReady.v1` Consumer 校验 schema 后调用；按 `offer_id + version` 幂等去重；已过期或当前线程存在活跃作业答疑 Run 时丢弃不抢回复权；成功呈现后同事务写 Outbox `HelpOfferPresented.v1`。

### 3.4 现有代码收编边界与 Skill / Tool 四层归属

#### 1. 现有服务端编排器与 `tutoring` 的代码去留（顶层收编、内核分级保留）

| 现有服务端模块（`duxue-server/app/application/`） | 演进归宿 | 原因 |
| :--- | :--- | :--- |
| `process_managers/companion_coordinator.py` | **升级 / 替换为 `EduAgentOrchestrator`** | `planning`/`reflection` 退场后演进为双端统一 Process Manager |
| `workflows/guardian_experience.py`、`workflows/guardian_mentor.py`、`process_managers/mentor_courseware_orchestrator.py` | **逐步收编进 `EduAgentOrchestrator` 并下线旧编排器** | 本质即通用 Agent 下的「单题直讲」与「动态课件」Skill，避免维护多套平行顶层编排器 |
| `workflows/tutoring_workflow.py`、`workflows/tutor_loop.py`、`contexts/tutoring/domain/` | **保留，封装为强护栏 Tool（`tutoring.run_homework_turn`）** | 保留经 1600+ 单测与 39+ 离线基准打磨的答案保护状态机、多图隔离与独立泄露裁判，零破坏复用 |

#### 2. Skill / Tool 的统一规范、四层归属与通用兜底模式（详细 Schema 与 5/11/4 初始清单唯一归属 [design-agent.md §4.4–4.5](design-agent.md#44-tool-契约与统一注册演进升级)）

| 归属层次 | 代码与配置位置 | 负责内容 |
| :--- | :--- | :--- |
| **① 声明、SOP、Schema 与预算** | `duxue-admin` + `app/agent_runtime/config_plane/` | 统一遵循 `tool.schema.json` / `skill.schema.json`；**Skill 仅有一种声明式形态（元数据 + Markdown `instructions`）**，强状态机能力统一封装为 `Tool`（如 `tutoring.run_homework_turn`） |
| **② 运行时内核与总控策略** | `app/agent_runtime/` + `app/application/agent_entry/` | `agent_runtime/`（零业务逻辑）持有 `primitives.py`、`loop.py`、`graph.py`、`gates.py`、`registry.py`；`agent_entry/` 持有 `RolePolicy` 与对话总控台 |
| **③ 业务能力积木（按能力垂直内聚）** | `app/application/capabilities/<业务>/` → `app/application/commands/` | 合并原 `tools/` + `workflows/` + `process_managers/` + 业务 wire contracts：答疑归 `capabilities/tutoring/`，课件归 `capabilities/courseware/`，创作归 `capabilities/creative/`，批改/备课归 `capabilities/workspace/`，通用原子工具归 `capabilities/shared_tools/`；写操作一律经对应 Domain Command |
| **④ 纯无状态外部能力适配** | `duxue-server/app/infrastructure/` + `app/application/ports/` | 生图模型、搜索、Headless 预运行、OSS 读写等基础设施适配器 |

- **渐进式加载与三维度正交解耦（2026-12-01 修订）**：
  保留 Progressive Disclosure（默认 `general` 仅暴露只读基础工具，按需通过 `agent.load_skill` 解锁工具），同时将 **① 角色权限（RolePolicy）**、**② 教学与安全责任（是否需确定性求解核验、答案保护或防代写）**、**③ 输出与编译形态（对话、文档、图表、PPT、音视频）** 拆分为三个正交维度，禁止将“文件格式”与“教学责任”混绑：
  | 层级 | 定位 | 可用工具范围 | 是否创建 `EduArtifact` | 典型场景 |
  | :--- | :--- | :--- | :--- | :--- |
  | **L1. 纯对话 `general`（默认态）** | 轻量问答、联网查证、计算、澄清 | **仅只读基础工具**（`web.search`、`math.compute`、`agent.load_skill`，显式绑定 Ward 时含只读 `ward_context.read_summary`）；**严禁挂接创作/媒体/产物写工具** | **否**（留在聊天流） | 概念解释、教学建议、追问澄清、外部资料检索 |
  | **L2. 通用多模态创作 Skill（`edu.creative_studio`）** | 非强学科核验的长尾内容创作与多模态编排 | 按需加载并解锁正交创作/编译 Tool（`diagram.render_and_verify`、`media.generate_image`、`media.edit_image`、`media.synthesize_speech`、`media.generate_video_clip`、`artifact.create_or_revise`、`artifact.compile_export`） | **是**（通用 Block 组合产物：图/文/表/PPT/音/分镜，支持局部 Patch 与导出） | 架构图/结构图、思维导图、信息图/插画、家长会 PPT、绘本、知识卡片、带配音的图文讲解 |
  | **L3. 强教学责任 Skills** | 涉及作业答疑、整页批改、自验出题、数理精讲等必须执行确定性核验或答案保护的场景 | 各自专属核验/沙箱 Tool（`problem_solving.solve_and_verify`、`tutoring.run_homework_turn`、`MathStage` 沙箱），并可复用同一套输出/编译 Tool（如幻灯片编译器、PDF 导出器） | **按任务决定**（普通启发式答疑直接交付对话；批改、教案/变式卷、动态课件、含自验题的 PPT 交付 `EduArtifact`） | 学生启发答疑（`edu.homework_tutoring`）、整页批改（`edu.worksheet_grading`）、教案与自验变式题（`edu.lesson_pack`）、数理动态课件（`edu.interactive_courseware`） |

- **执行期门禁、规划交付契约与混合编排约束**：
  1. **执行与交付处强制核验（不单靠 Planner 选对 Skill）**：同一编译/渲染工具（如幻灯片编译器、图表/海报渲染器）可同时服务无核验需求与强核验需求（例如家长会 PPT vs 含自验变式题的复习 PPT）；凡涉及作业批改、出题或学生作业（即使学生要求“把作业画成海报”），必须在执行层和交付门禁处强制校验对应的核验证据（`VerificationBaseline`）或保护策略（`tutoring.answer_protection`、`ward.anti_ghostwriting`），禁止因路径或输出格式不同而绕过门禁。
  2. **规划阶段明确交付契约（Delivery Contract）**：规划器在进入执行前需明确本轮的**目标对象、上下文继承项（能从近期对话确定的直接继承，不反复反问）、预期交付形态与可验证成功条件**；若当前能力无法交付预期形态（如只能提供文字说明而无法输出标准谱面），必须如实报告能力边界，禁止以替代文本伪装完成。面向用户的交付验收机制归属 [ArtifactWorkspace §7.3](domain-artifact-workspace.md#73-交付验收异步复用与分阶段演进)。
  3. **复合任务混合编排与 `artifacts[]` 交付口径**：在单轮有界复合循环（`MAX_SKILLS_PER_TURN=3`）中，支持 **L3 强责任 Skill + L2 通用创作 Skill** 串联。**本轮最终向用户展示的 `artifacts[]` 由交付契约决定，而不是“每跑一步就强制吐一个独立产物”**：
     - 区分**中间证据/素材**（如 `VerificationBaseline`、生成的图/音资产）与**最终交付产物（`EduArtifact`）**；
     - 例如用户要求*“一张带语音的错因复习卡”*时，批改核验作为卡片引用的 `VerificationBaseline` 证据、TTS 作为卡片内嵌的音频素材，`artifacts[]` 仅挂出这一张可播放卡片；仅当用户明确要求多份独立交付物（如“先给批改报告，再出巩固练习卷，再做课件”）时，`artifacts[]` 才挂出多份独立 `EduArtifact`。
  4. **多模态原子 Tool 扩充清单（目标演进）**：不按文件后缀堆叠黑盒 Skill，统一由以下正交原子 Tool 承接底层能力（均受 `RolePolicy` 代码上限与 `ToolExecutor` 管控，产物中间表示与导出架构见 [ArtifactWorkspace §七](domain-artifact-workspace.md#七多模态教育材料扩充架构目标演进)）：
     - `diagram.render_and_verify`：校验并渲染声明式图表 DSL（Mermaid / Graphviz / 分层 SVG），语法错误返回模型自修；
     - `media.generate_image` / `media.edit_image`：文生图（补齐既有占位）与基于既有 `asset_id` 的局部重绘；
     - `media.synthesize_speech`：分段 TTS 语音合成并返回逐句时长与音频引用；
     - `media.generate_video_clip`：按需生成短时长视觉概念片段（受角色权限与配额约束）；
     - `artifact.compile_export`：将结构化 `EduArtifact` 确定性编译导出为 `pdf` / `pptx` / `png` / `mp3` / `mp4`；
     - `media.parse_attachment`：解析上传的 PDF / PPTX / DOCX / 音频（ASR）为结构化文本与页图，支撑二次编辑。
  5. **顶层编排 `edu-skill-runner` 与统一主 Agent `edu.main-agent`（2026-12-09 收敛）**：成人端顶层编排 Workflow 为 `edu-skill-runner`，收敛为单一多模态主 Agent **`edu.main-agent`**（取代原拆分的 `edu.skill-planner` 与 `edu.general-agent`；历史快照仍保持兼容回退）。`edu.main-agent` 直接接收用户文字与本轮受权图片（最多 4 张），依据可见 Skill 目录（与当前角色及 Schema 枚举严格一致）与只读工具白名单（`unit.tools ∩ RolePolicy.base_tools`）统一裁决 `respond`（直接回答）、`call_read_tool`（联网查资料/实拍图或局部放大看图，结果通过 `reply.media[]` 内联展示并回流主 Agent）或 `run_skill`（派发 L2/L3 领域技能并支持多步复合循环）。Admin DAG 拓扑为 `edu-skill-runner.main (edu.main-agent)` → `edu-skill-runner.read_tool (runner.call_read_tool)` / `edu-skill-runner.dispatch_skill (runner.dispatch_skill)`。详细配置契约见 [design-agent.md §4.4–4.5](design-agent.md#44-tool-契约与统一注册演进升级)。
     `sub_goal` 是执行技能时的自包含步骤指令（上限 2400 字）。空字符串和纯空白按未提供处理，执行技能时回退到用户原始请求；结束动作忽略该字段。Admin 输出 Schema 与运行时解析须同时接受这些空值，历史不可变快照保留原协议。

#### 3. 统一跨轮上下文与 Skill 交接契约（Unified Handoff Context，2026-12-07 演进）

> 解决跨能力切换（如「带图答疑 → 制作互动课件 / 整页批改 / 出变式题 / 原图批注」）时历史题干与历史题图丢失的问题：对话历史投影与附件白名单解析全部收口在 **Application 层 `app/application/agent_entry/`**（不放进 `contexts/conversation/domain/` 纯领域层，也不继续堆在 `api/v1/` 接口层），所有下游 Capability 统一消费解析后的自包含任务包，不再各自重复实现历史回溯。

```mermaid
flowchart TD
    U["用户输入 (message + 本轮 attachments + 可选 requested_artifacts / skill_hint)"] --> P["1. 线程历史投影 (agent_entry)"]
    P -->|"window 文本 + 脱敏 image_refs[] + 上轮摘要\n(请求内保留 authorized_history_images 白名单映射)"| B{"是否跳过自由路由?\n(requested_artifacts / skill_hint)"}
    B -->|"否: 自由对话"| PL["2a. edu.skill-planner\n路由 skill + 生成自包含 sub_goal + 选择 source_image_refs[]"]
    B -->|"是: 按钮直达 / 失败重试"| HR{"存在同线程前序对话?"}
    HR -->|"是"| R["2b. 锁定目标 skill 的 Handoff 解析\n结合前文还原自包含 sub_goal + 选择 source_image_refs[]"]
    HR -->|"否"| D["直接使用原始 message 与本轮 attachments"]
    PL --> A["3. 代码级白名单装配 (agent_entry)"]
    R --> A
    D --> A
    A -->|"校验 source_image_refs 均属于当前 thread + owner\neffective_attachments = 本轮新图 或 已校验的历史图"| CAP["4. 统一派发下游 Capability"]
    CAP --> C1["edu.interactive_courseware\n(自包含题干 + 原题图)"]
    CAP --> C2["edu.worksheet_grading\n(可复用上轮作业页，不再误报 422)"]
    CAP --> C3["edu.lesson_pack / edu.creative_studio\n(拿到原图支撑变式出题与原图批注)"]
    CAP --> C4["edu.general-agent / edu.homework_tutoring\n(按需看图续聊)"]
```

- **职责切分（语义归模型、授权与边界归代码）**：
  1. **线程历史投影（代码）**：`previous_context.window` 保留历史消息的脱敏图片编号（`image_refs`，按时间顺序编号，如 `hist_img_1`），服务端仅在当次请求内存持有 `authorized_history_images: dict[str, str]`（`image_ref → oss_key`），严格限定当前 `thread_id` 与 `owner_id` 已验权的附件。
  2. **指代消解与图片选择（模型，配置归 Admin）**：`SkillChoice` 新增可选字段 `source_image_refs: list[str]`（默认空），`sub_goal` 上限扩至 `2400`。`edu.skill-planner` Prompt 明确约束：当本轮请求包含指代（如“这个题”“刚才那页”“上面第 2 问”）时，必须结合 `previous` 把完整题干、条件、数据、设问与本轮要求写入**自包含的 `sub_goal`**，并在 `source_image_refs` 中仅列出本步真正需要的历史图片编号（**禁止代码用正则/关键词猜指代，也禁止无脑全量灌入历史图污染新话题**）。
  3. **直达路径收口（`requested_artifacts` / `skill_hint`）**：前端按钮直达或失败重试跳过自由路由时，只要存在同线程前序对话（`previous` 非空），仍须先经过一次锁定目标 `skill` 的轻量 Handoff 解析，还原自包含 `sub_goal` 与 `source_image_refs`，不再将裸 `message`（如“解答这个题”）与空附件直接抛给下游。
  4. **代码级白名单装配与容错**：`agent_entry` 仅接受存在于 `authorized_history_images` 中的 `source_image_refs`，忽略非法或越权编号；本轮有新上传附件时优先使用新附件（除非模型显式要求合并引用）。下游 `interactive_courseware` 异步缺题面时的 fail-fast 门禁归属 [ArtifactWorkspace §3.2](domain-artifact-workspace.md#32-异步创建与局部修订时序图由-eduagentorchestrator-驱动本域与-problemsolving-零直接依赖)。

---

## 四、CQRS Query 侧与 Interface 契约

### 4.1 Queries（输入/输出契约、来源与一致性）

#### 本轮上下文查询（目标设计）

`GetTurnContext(actor, thread_id, history_generation, material_refs[], budget) → {window, materials[], focus?, memory?, report?, missing[], freshness}`。应用层按当前身份、线程所有权和代次组装。会话与授权取当前值，材料锁定指定版本，记忆与报告保留来源版本、新鲜度及覆盖范围。组装结果仅在本轮受权范围内使用，不能据此直接写聚合。

1. 优先保留本轮原话、显式材料和必要保护信息，再加入当前窗口、相关历史与工具摘要。预算不足先省略低相关摘要，明确缺失项。必要片段放不下时分段读取或澄清。
2. 附件沿用所有权检查和临时编号。跨对话只读取用户指定的受权资源，按[材料与交付查询](domain-artifact-workspace.md#材料与交付查询目标设计)解析 `MaterialRef`，不拼接另一线程全文。临时编号和模型给出的引用仅为候选。歧义请用户选定，指定版本不可用时禁止换成最新版。
3. 学生按 [Study](domain-study.md) 获取当前 Sprint。成人未显式关联学生时省略学生数据。可选摘要超时允许继续一般交流；依赖特定材料或授权的操作必须等确认。日志仅记耗时、引用数量、缺失类型及脱敏关联号。
#### 第二阶段显式引用

[统一回合入口](../../duxue-server/app/api/v1/agent.py)接受可选的 `material_refs[]`。Web 与 App 从[受权材料查询](domain-artifact-workspace.md#第二阶段材料读取与来源)取得定位值。用户可从其他对话保存的资源中选择，服务端只读所选内容，不加载来源线程的消息。原有客户端继续使用附件和活动产物参数。

- 每轮最多提交 12 个定位值，保序去重。同一产物指定不同版本，或同时提交只读材料和修订目标，返回 409。成人带引用的请求需要线程，原图与新图合计最多四张。成人材料正文总计 6000 字，学生 3000 字，超限返回 422 并提示缩小选择范围。现阶段一次读取所选片段，按需多次读取和跨对话搜索留待后续。
- [成人端](../../duxue-server/app/api/v1/guardian_experience.py)将所选材料提供给规划和执行，省略上一份产物的自动摘要。派生沿用创建路径。原作修订走原有命令，继续校验版本与状态。异步课件创建只持久化定位值与制作要求，制作前重新解析来源。
- [学生端](../../duxue-server/app/application/agent_entry/companion_coordinator.py)先解析自己作品的选定页，再进行教学策略、专注与创作审核。原话保留在对话记录中。提交前若引用已失效，关闭本轮并提示重新选择，丢弃候选成果。
- 规范化引用纳入命令摘要。空引用保留旧摘要算法。重新提交前检查当前权限，重复命令异载返回 409。引用回合关闭执行轨迹中的正文采集，避免把选中材料写入调试审计与模型输入输出日志。

#### `ListConversationThreads`
- **消费方**：双端「历史对话」抽屉/列表。
- **来源与一致性**：直读 `conversation_threads`（`status='active'`），创建/重命名/删除后**强一致**。

```python
class ListConversationThreadsQuery(BaseModel):
    owner_id: UUID
    owner_role: Literal["guardian", "ward"]
    cursor: str | None = None
    limit: int = Field(default=20, ge=1, le=50)

class ConversationThreadListView(BaseModel):
    items: list[dict]                     # thread_id, title, context_ward_id?, last_message_preview, updated_at
    next_cursor: str | None
```

#### `GetConversationMessages`
- **消费方**：对话主界面消息流加载。
- **来源与脱敏**：直读 `conversation_messages`（仅当前 `history_generation`）；严禁返回模型原始草稿或隐藏推理链；**强一致**。

```python
class GetConversationMessagesQuery(BaseModel):
    owner_id: UUID
    thread_id: UUID
    before_message_id: UUID | None = None
    limit: int = Field(default=30, ge=1, le=100)

class ConversationMessagesView(BaseModel):
    thread_id: UUID
    history_generation: int
    items: list[dict]                     # message_id, sender, content, attachment_refs[], interaction_envelope?, created_at
    has_more: bool
```

#### `GetAgentRunStatus`
- **消费方**：断线后恢复执行状态与最终结果。
- **来源与一致性**：按当前账号、角色、线程及历史代际授权读取 PostgreSQL 的 Run 状态。启动时写入 running；成功时在同一事务写终态与最终消息引用。失败或取消也持久化终态。已删除或已清空的历史不可通过 Run 查询恢复。

```python
class AgentRunStatusView(BaseModel):
    run_id: UUID
    thread_id: UUID
    status: Literal["running", "completed", "cancelled", "failed"]
    result_message_id: UUID | None  # 完成时指向含回复或产物卡片的最终消息
    error_code: str | None
    updated_at: datetime
```

### 4.2 Interface Contracts（终端无关，兼容 `duxue-app` 与未来 Web 工作台）

```text
# 多对话线程管理（默认 1 个活跃对话，按需新建/切换多个）
GET    /v1/conversations                         → ListConversationThreads (200 OK)
POST   /v1/conversations                         → CreateConversationThread (201 Created)
GET    /v1/conversations/{thread_id}/messages    → GetConversationMessages (200 OK)
PATCH  /v1/conversations/{thread_id}             → UpdateConversationThread (200 OK)
POST   /v1/conversations/{thread_id}/clear       → ClearThreadHistory (200 OK)
DELETE /v1/conversations/{thread_id}             → DeleteConversationThread (204 No Content)

# 统一 Agent 对话与执行流
POST   /v1/agent/turns                           → StartAgentRun (200/202，可选 thread_id，缺省续接默认对话或新建)
GET    /v1/agent/threads/{thread_id}/results/{command_id} → 获取当前可见线程已提交的最终结果
GET    /v1/conversations/{thread_id}/ward-summary → 显式绑定且仍有权限的成人读取摘要
```

---

**基线实现（ab6904c）**。以下同 Skill 防重入与学生单主路径描述迁移前行为，目标见[双端执行与重试](#双端执行与重试目标设计)。当前 App 在 POST 请求中通过 SSE 接收实时进度。若传输中断，客户端按原线程和命令读取已提交结果。Ward 按清空版本、成人按会话代次控制可见性。当前成人工作台既有实现采用两层有界复合编排：外层由 `edu.skill-planner` 依据原始意图与前序 `completed_steps` 结构化摘要逐轮裁决 `run_skill | call_read_tool | finish`，内层各 Skill 走确定性核验管线（目标演进按 §3.4 由本轮交付契约决定 `artifacts[]` 归并或独立交付，不强制每步都对外暴露独立 `EduArtifact`）；代码层强制执行 `MAX_SKILLS_PER_TURN=3` 预算、同 Skill 防重入、前置条件校验、门禁累加与部分失败优雅交付，单轮消息支持返回多份产物引用（`artifacts[]`）及聚焦课件入口。通用模式可调用只读检索并根据结果继续规划。Ward 的本轮意图提议直接驱动单主路径 Skill 选择。两端共用 `EduAgentOrchestrator`、`ToolExecutor` 和 `GateRunner`，领域执行器负责求解、创作与核验。Admin 草稿的 `skills/` 声明可以调整 SOP 并收窄角色和工具权限，服务端强制执行代码权限上限和必需门禁。

当前 `edu.interactive_courseware` 在复合编排中交付的是聚焦编辑器入口，生成仍由用户打开编辑器后触发。该步骤记录 `status=ready_to_generate` 与 `generation_status=not_started`；响应摘要由代码据实际产物和入口组成，在课件尚未生成时不得透传模型声称“已制作”的结束文案。

## 五、Infrastructure Design Card

### 5.1 Ports & Adapters

| Port owned by Domain/Application | Concrete adapter | Protocol / dependency | Configuration / secret boundary | Timeout, retry, rate limit | Error mapping / fallback |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `ConversationThreadRepository` | `PgConversationRepository` | PostgreSQL | 复用服务端连接池 | 短事务 | 越权 `403`，不存在 `404` |
| `AgentRunStorePort` | `RedisAgentRunStore` | Redis Pub/Sub + Hash（短 TTL） | 复用服务端 Redis | 读/写 500ms 超时 | 实时进度不可用时按 run_id 查询持久状态 |
| `WardContextReadPort` | `AuthorizedWardContextAdapter` | 进程内受权 Query ACL（`Memory` + `Evaluation`） | 强校验 `verify_ward_access` | 2s 超时，无写方法 | 超时跳过只读上下文并如实提示 |
| `WardFocusStatePort` | `StudyFocusStateAclAdapter` | 进程内受权 Query ACL（`Study`） | 进程内只读 | 1s 超时 | 查询不可用时保守提醒，不放宽作业保护 |
| `AgentConfigPort` | `AdminBundleConfigAdapter` | Admin 不可变配置快照（[design-agent.md](design-agent.md)） | Prompt/Schema/模型归 Admin；`RolePolicy` 代码锁定 | 本地快照缓存 | 快照校验失败启动 fail-fast |

### 5.2 Entity-Relationship Diagram

- **图源**：本文 §5.2 Mermaid。
- **表归属与角色**：`conversation_threads` 与 `conversation_messages` 均由 `Conversation` 拥有，作为 `ConversationThread` 聚合写表并直接支撑列表与消息强一致查询。
- **外域 ID-only 引用**：`owner_id`、`context_ward_id`、`interaction_envelope.artifact_id` 均为 ID-only 引用，不建跨领域外键。

```mermaid
erDiagram
    conversation_threads ||--o{ conversation_messages : contains
    conversation_threads {
        uuid thread_id PK
        uuid owner_id
        string owner_role
        string title
        uuid context_ward_id
        string status
        int history_generation
        timestamp updated_at
    }
    conversation_messages {
        uuid message_id PK
        uuid thread_id FK
        int history_generation
        string sender
        text content
        json attachment_keys
        json interaction_envelope
        timestamp created_at
    }
```

### 5.3 Persistence and Transaction

| Aggregate / Query | Repository / Store | Tables, keys, indexes, and FK policy | Transaction owner & atomic writes | Schema migration / compatibility / rollback |
| :--- | :--- | :--- | :--- | :--- |
| `ConversationThread` | `PgConversationRepository` | `conversation_threads`（PK `thread_id`；列表索引 `(owner_id, owner_role, status, updated_at DESC, thread_id DESC)`）；`conversation_messages`（PK `message_id`，FK `thread_id`，分页索引 `(thread_id, history_generation, created_at ASC, message_id ASC)`） | 各 Command 持有本地短事务；消息追加与 `updated_at` 同事务提交 | 按目标模型建表；旧测试消息无需回填或双读兼容 |

### 5.4 Async Delivery and Queries

| Event / Job | Outbox / Producer owner | Consumer adapter → Receiving Command | Idempotency key | Ordering & freshness | Retry, dead-letter, reconciliation, replay |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `AgentRun` SSE 事件流 | `EduAgentOrchestrator` → Redis Pub/Sub | FastAPI SSE Endpoint | `run_id + seq` | 单 Run 严格有序；进度仅在线展示；重连查 `GetAgentRunStatus`，按最终消息引用恢复结果 | 超时自动终止并落受控错误信封 |
| `Study.HelpOfferReady.v1`（入站） | `Study` Domain Outbox | Conversation Consumer → `PresentHelpOffer` | `offer_id + version` | 过期或答疑进行中直接丢弃 | 失败按消费者重试，不阻塞正常对话 |
| `Conversation.HelpOfferPresented.v1`（出站） | `PresentHelpOffer` 本地 Outbox | `Study` Consumer → `MarkHelpOfferPresented` | `receipt_id` | 最终一致（秒级） | 指数退避重试 + 死信对账 |

### 5.5 Security, Data Governance, and Observability

| Concern | Boundary / mechanism | Redaction, retention, or deletion | Evidence / metric / alert |
| :--- | :--- | :--- | :--- |
| Authorization & Anti-Bypass | 强制校验 `owner_id + owner_role`；成人 `context_ward_id` 必经 `verify_ward_access`；Ward 新建/删对话不重置 Sprint 专注态、不解除作业保护 | 严禁关键词/正则做语义裁决；切换 `thread_id` 丢弃旧线程迟到响应 | 越权拒绝、防绕过拦截、迟到丢弃计数 |
| Data Retention & Privacy | 软删对话仅隐藏可见流，不删领域事实与已保存资产；账号注销时物理擦除 | 原始图片字节与儿童 PII 绝不进遥测 | 数据擦除审计日志 |
| Trace & Operations | OpenTelemetry + Grafana + Langfuse 标准嵌套树（`agent.turn` → `agent.skill` → `agent.tool` / `llm.request` → `agent.check`），`session_id=thread_id` | 沿用 `telemetry.py` 白名单脱敏导出 | 分阶段耗时、Skill 命中率、Gate 拒绝率与 Token 成本 |

---

## 六、验收场景（Acceptance Scenarios）

```gherkin
Given Teacher（未绑定任何学生）打开工作台
When Teacher 在对话 A 批改几何作业并生成动态课件，随后点击「新建对话」在对话 B 备课分数除法教案
Then 两条 ConversationThread 上下文完全隔离，均持久化可切换
And 两个对话各自产出的 EduArtifact 可独立保存至「我的资源库」，删除对话 A 不影响已保存课件

Given Guardian 在对话 C 显式关联已绑定的 Ward，下达“结合孩子本周卡点出 2 道巩固题”
When EduAgentOrchestrator 调用 ward_context.read_summary 与 edu.lesson_pack
Then 成功只读该 Ward 近期卡点并产出经自验的变式题，且该 Ward 的 Memory 与 TutoringSession 写入次数为 0

Given Ward 正在进行 20 分钟数学 Sprint 专注挑战
When Ward 在当前对话或新建对话中语音说“帮我画一个奥特曼打怪兽的故事”
Then RolePolicy 仍通过 Study.GetWardFocusState 识别为专注态，先返回 focus_guard_prompt 温和提醒专注
And 若 Ward 明确确认切换自由探索，进入创作链路生成 creative_work

Given Ward 发起“帮我写一篇 400 字环保作文，明天要交”
When EduAgentOrchestrator 执行创作链路与 ward.anti_ghostwriting Gate
Then 独立 Judge 判定为课内作业任务，阻断整篇成品输出，切换为启发共创引导

Given Ward 在有在途请求时从对话 A 切换至对话 B
When 旧 AgentRun 迟到返回结果
Then 服务端将结果写回 A，B 只展示自己的回复
And 若 A 已清空或删除，按状态与 history_generation 拒收旧回调
```
