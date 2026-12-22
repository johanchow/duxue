# 读学系统 — ArtifactWorkspace Domain Design（教育产物工作区）

当前 PostgreSQL 写模型使用 `edu_artifacts`、`edu_artifact_versions` 与 `edu_artifact_commands`。四类产物共用根、不可变版本和命令回执。交互课件保留异步制作与沙箱核验流程，批改单与教案逐题调用 ProblemSolving，修订后重新核验。来源对话只存 ID。

逐题核验接收 `ProblemSolving` 的求解结果，并统一遵循 `ProblemProfile` 与 `VerificationRoutingPolicy`（见 [ProblemSolving §4.2.1](domain-problem-solving.md#421-统一题目分类模型problemprofile与核验路由策略verificationroutingpolicy)）：开放活动/说理类（`open_rubric`）跳过重型数值求解并标记为 `not_applicable`；客观题中 `ready` 且高置信（`high`）直接采信；若双路独立求解均存活且答案一致（`route_count >= 2`、`comparison == "consistent"`，含确定性引擎无法判定时由全学科语义一致性裁判确认等价）、无题干争议、无小问缺失且无锚点矛盾（`anchor_verification != "contradicted"`），同样形成参考基准（不改变 `Tutoring` 学生答疑的 `high`-only 门禁）。未达上述条件但存在单一候选答案且题干无争议时，仍可由隔离算术引擎对规范化后的纯算式题干（`×/x/÷` 归一为 `*/`）做精确等值证明。备课由 `edu-lesson-pack` workflow 驱动；跨轮次对话自动透传上一轮产物的结构化摘要（含待复核题题干）；`lesson_pack` 局部修订保留未修改变式题并直接复用其既有核验结果。批改判定支持四态（`correct` / `partial` / `incorrect` / `needs_manual_review`）与可选分值（`score_earned` / `score_possible`），原图红笔批注工具（`image.annotate_overlay`）同步支持红勾（`check`）、红半勾（`partial` / `half_check`）与红叉（`cross`）。


> 状态：目标演进设计（既有 `MentorCourseware` P0-1 与主动保存已合入 `main` 基线，本设计将其平滑泛化为双端多形态核心 Domain） · 版本 v1.4 · 2026-12-15
> 方法：[domain-driven-design skill](../../.cursor/skills/domain-driven-design/SKILL.md)  
> 关联：[DDD 系统总览](ddd-overview.md) · [Conversation 与通用 Agent 编排](domain-conversation.md) · [ProblemSolving](domain-problem-solving.md) · [Tutoring](domain-tutoring.md) · [MathStage 全学科交互引擎与协议专题](topic-mathstage-interactive.md) · [教育通用 Agent PRD](../product/prd-edu-agent.md)

全系统 Domain Inventory、Domain Map 与分层架构图唯一归属 [ddd-overview.md](ddd-overview.md)。本 Domain 是 **Core Domain**，负责双端所有多形态、可版本化、可对话局部修订的教育产物（`EduArtifact`）的生命周期、核验诚实与资产沉淀。

当前实现覆盖成人课件、学生图文绘本和[学生互动作品](topic-mathstage-interactive.md#23-统一绘本与互动作品的生命周期)。课件继续使用既有版本库，绘本通过 [作品命令](../../duxue-server/app/application/commands/creative_works.py) 保存不可变页快照。两者用来源对话关联，分别从成人「我的资源库」和学生「我的作品」重开。绘本保存和已保存作品的修改会写入创作足迹 Outbox；下文跨对话材料引用、按受众交付的统一查询均为目标设计，不能由既有产物类型推断已支持这些能力。

双端资源库从 `GET /v1/artifacts` 读取当前账号的已保存产物，支持 `artifact_type` 和 `cursor`。当前支持读取成人课件、学生绘本与学生互动作品。晚间报告按作品保存或已保存版本修订事件的发生日期取证，同日同一作品取最近一次；已发布报告版本保留原题名和版本。

---

## 一、边界与统一语言

### 1.1 职责与非目标
- **职责**：
  1. 统一承载双端四类核心教育产物：交互动态课件（`interactive_courseware`，直接承接既有 `MentorCourseware`）、作业/试卷批改诊断单（`grading_report`）、备课教案与自验变式卷（`lesson_pack`）、Ward 自由创作作品（`creative_work`：绘本故事、画作、知识卡片）；
  2. 守卫不可变版本链（`ArtifactVersion`）、按 `block_id` 寻址的对话式局部修订（`ArtifactPatch`）、零模型调用的毫秒级 **Undo / Redo** 与基于 `state_revision` 的并发 CAS；
  3. 守卫**核验诚实红线（诚实标注 ≠ 禁止交付草稿）**：批改低置信显式标「待人工复核」、出题未通过自验禁标 `verified`、纠错与确定性核验矛盾须二次确认标 `unverified_custom`；**产物本身只要通过内容安全红线，即便教学审核或交付验收存在瑕疵，仍允许以 `draft_needs_review` / `fallback_only` + 结构化 `review_warnings` 落盘为可迭代草稿，绝不将未过审产物伪装成 `verified`，也绝不因软质量挑刺丢弃已生成草稿**；
  4. 管理产物的独立保留生命周期（`temporary | saved | deleted | expired`），支撑成人「我的资源库」与 Ward「我的作品」；
  5. 维护交互式数理演示的端侧离线 Web 渲染与安全隔离契约（`Duxue MathStage Runtime`）。
- **非目标**：
  - 不负责多轮聊天上下文、通用 Agent 规划循环或角色路由（归 [Conversation](domain-conversation.md)）；
  - **不直接调用求解器或确定性数学/理化引擎**（客观求解、整页批改核验与出题自验由 `EduAgentOrchestrator` 调度 [ProblemSolving](domain-problem-solving.md) Tool 完成后，将只读 `VerificationBaseline` 值对象经本域 Command 传入）；
  - 不承担 Ward 作业答疑的答案保护状态机与《独立解题凭证》（归 [Tutoring](domain-tutoring.md)）；
  - 成人产物绝不写入学生 `Memory` 或 `TutoringSession`。

### 1.2 上下游契约

| 方向 | Domain / 契约 | 集成方式 | 说明 |
| :--- | :--- | :--- | :--- |
| 上游 | `Identity & Relationship` | Authorization ACL | 校验 `owner_id`、`owner_role` 与私有附件所有权 |
| 上游 | `Conversation`（`EduAgentOrchestrator`） | Application Command 调用 | 唯一上游编排方：负责按需调用 `ProblemSolving` Tool 取得 `VerificationBaseline` 并生成候选块或局部 Patch，再经本域 Command 校验提交；对话与产物仅通过 `source_thread_id` 松耦合 |
| 下游 | `Evaluation` & `Memory` | Integration Event（Outbox：`CreationFootprintRecorded.v1`） | 仅当 `owner_role == "ward"` 且为自由创作产物保存/更新时发布，向晚间报告投影「好奇心与创作足迹」并向 `Memory` 写入独立 `Interest Signal`（**绝不混入作业专注时长与学业掌握度**） |

### 1.3 统一语言

| 术语 | 本域中的含义 | 明确不是 |
| :--- | :--- | :--- |
| `EduArtifact` | 本域唯一聚合根，代表一份归属特定角色的可版本化教育产物（`MentorCourseware` 的超集泛化） | 单条聊天消息、对话线程或一次性静态文件 |
| `ArtifactType` | 产物形态枚举：当前基线 `interactive_courseware`、`grading_report`、`lesson_pack`、`creative_work`；目标演进扩展 `slide_deck` 及 `creative_work` 通用多模态 Block 组合（见 [§七](#七多模态教育材料扩充架构目标演进)） | 无类型任意 HTML/JSON 或一次性二进制文件 |
| `ArtifactVersion` | 不可变的产物完整版本快照（`v1, v2, ...`），绑定该版 `baseline_hash` 与 `verification_status` | 原地覆写的草稿 |
| `ArtifactBlock` | 产物内带稳定 `block_id` 与 `content_hash` 的最小可寻址内容单元（课件步骤、逐题批改项、教案段落、变式题、故事页/插画/知识卡） | 固定模板章节 |
| `ArtifactPatch` | 对话式局部修订指令（`insert \| update \| delete \| split \| replace`），未改动块按哈希 100% 复用 | 全篇重生成纯文本 |
| `VerificationBaseline` | 来自 `ProblemSolving` 的只读客观核验快照；各版本固定绑定自己的 `baseline_hash` | 可由教学模型自由改写的草稿 |
| `VisualSpec` | 交互图形/演示判别联合：`component_scene`、`math_stage_script`、`layered_svg`、`illustration_image` | 无审核的任意外链页面 |

---

## 二、Domain Model

### 2.1 Aggregate Map
- **图示说明**：本域仅拥有 **1 个写聚合根**（`EduArtifact`），按 DDD 规范无需绘制域内多聚合图。
- **跨聚合引用与一致性**：`EduArtifact` 仅通过只读 ID 引用外部聚合（`source_thread_id` → `ConversationThread`，`dossier_ref` → `ProblemDossier`），严禁共享事务或直接对象引用；聚合内部通过单库本地事务强一致，向外发布 `CreationFootprintRecorded.v1` 通过 Outbox 实现最终一致。

### 2.2 Aggregate Root Summary

本域拥有 **1 个 Aggregate Root**：

| Aggregate Root | Consistency boundary | Business responsibility |
| :--- | :--- | :--- |
| `EduArtifact` | 单份教育产物的归属（`owner_id` + 显式非空 `owner_role`）、显式非空 **`container_kind`**（`block_doc` \| `interactive_stage`）、过渡语义标签 `artifact_type`、制作状态（`status`）、保留状态（`retention_status`）、不可变基线集、不可变版本链（`versions`）、当前激活指针（`cursor`）、单调 `state_revision` 与至多 1 个活跃修订槽位；不包含异步渲染日志、模型原始草稿或聊天记录 | 守卫角色与双容器合法性、版本不可变、Undo/Redo 指针合法性、CAS 并发防迟到覆盖、核验诚实红线与资产保存/删除终态（四层极简正交：身份生命周期 → 版本契约与核验 → 内容本体与引用 → 受众交付投影） |

### 2.3 Entity & Value Object Inventory

> **双容器与对称双外壳**：`container_kind` 收敛为 **`block_doc`**（结构化积木文档，配套 `DocShell` 三种浏览范式 `scroll` 流式 / `paged` 翻页投屏 / `print` 打印分页 + 5 种块级原子交互 `reveal` / `interact` / `cross_link` / `target_revise` / `fallback`；学生绘本 `pages[]` 与 `live_talk_report` 经 `as_block_doc` 统一投影）与 **`interactive_stage`**（隔离沙箱动态舞台，配套 `StageShell` 见 [MathStage 专题](topic-mathstage-interactive.md#42-一套-stageshell-的两种默认体验)）。

| Object | Kind | Identity | Behavior and invariant responsibility |
| :--- | :--- | :--- | :--- |
| `ArtifactVersion` | Value Object | `version_no`（聚合内单调递增） | 不可变快照：持有 `parent_version_no`、可选 `baseline_hash`、`task_contract`、`change_summary`、`verification_status`（客观答案核验：`verified \| partial_needs_review \| unverified_custom \| creative`）、`delivery_grade`（交付成色）、`review_warnings[]`、`review_notes[]`、`repair_actions[]` 与有序 `blocks[]`；发布后永不原地修改 |
| `TaskContract` & `DocRepairAction` | Value Object | 无 | 冻结本版受众、目标、题量、必含/禁含项、是否需互动与禁直答约束；`validate_blocks_against_contract()` 严格区分**硬红线阻断**与**完备性软缺口**，`plan_doc_repairs()` 将每类缺口路由到最窄修复动作（`strip_protected_fields \| append_missing_questions \| attach_stage_ref \| replace_block \| regenerate_doc`） |
| `ContentRef` & `StageRef` | Value Object | `(content_id, version)` / `(artifact_id, version)` | `block_doc` 内按版本精确引用独立核验内容事实（`edu_contents`）或内嵌互动舞台（`interactive_stage`），渲染水合时强制校验归属与版本不可变性 |
| `IssueRecord` | Entity（只读发卷快照） | `issue_id` | 教师发卷时冻结的不可变记录（`edu_issue_records`），锁定 `artifact_id`、`version_no`、题序、分值、完整原始 `reference_answers`（原样深拷贝 `dict`/`list`）及待复核标记，确保批改严禁漂移到后续修订草稿 |
| `MaterialRef`（目标） | Value Object | 无 | 版本持有的来源定位值，按来源种类、受控 ID、不可变版本与可选片段比较。只表示出处，不携带访问授权或源聚合 |

| `ArtifactBlock` | Value Object | `block_id`（聚合内稳定寻址键） | 承载类型化 `block_kind`（`courseware_step \| grading_item \| lesson_section \| variant_question \| story_page \| illustration \| knowledge_card`）、`content_hash`、结构化 `payload` 与可选 `visual_spec` |
| `VisualSpec` | Value Object | None | 判别联合：`component_scene`、`math_stage_script`、`layered_svg`、`illustration_image`；携带对象引用、内容哈希、兼容 `runtime_version` 与已审核静态降级引用 |
| `VerificationBaseline` | Value Object | `baseline_hash` | 冻结来自 `ProblemSolving` 的题面/批改基准/出题自验结论与 `confidence`；换法或纠错生成新基线而不覆盖旧版；`creative_work` 允许为空 |
| `ArtifactPatch` | Value Object | `patch_id` | 局部修订指令：`op`（`insert \| update \| delete \| split \| replace`）、`target_block_id`、`requires_reverify` 与候选块载荷；作为 `ArtifactInvariantPolicy` 的输入值对象参与局部重算与差异审计 |
| `DeliveryGrade` | Value Object | None | 产物版本交付成色闭集（与 `VerificationStatus` 正交，仅 `status == "ready"` 生效）：`verified`（沙箱与质量审核全通过）\| `draft_needs_review`（安全通过、主形态可渲染，存在软校验提示或裁判未就绪）\| `fallback_only`（动态主形态渲染失败，已自动降级为可阅读/可继续修复的静态结构版） |
| `ReviewWarningCode` | Value Object | None | 非阻断审校提示闭集（配合 `review_notes[]` 透传端侧，支撑一键按提示续修）：`html_sandbox_failed \| pedagogical_review_failed \| delivery_review_warning \| partial_media_dropped \| review_unavailable \| budget_reached_with_draft` |
| `ProductionFailureReason` | Value Object | None | 终态失败闭集（仅在触碰内容安全硬红线、缺少必要题面输入或无任何可渲染草稿时落 `status == "failed"`）：`output_safety_blocked \| problem_context_missing \| output_length_truncated \| model_timeout \| model_output_invalid \| production_failed`；决定端侧人话提示与恢复动作，禁止将已有可用草稿的软审校瑕疵归入终态失败，亦禁止在题面缺失时硬造课件并标 `verified` |

### 2.4 Aggregate Internal UML

- **图源**：本文 §2.4 Mermaid（与 §2.3 Entity Inventory 严格一致；不变量由 `EduArtifact` 聚合根与 `ArtifactInvariantPolicy` / `ArtifactVersionPolicy` 共同守卫）。

```mermaid
classDiagram
    class EduArtifact {
        +artifact_id: UUID
        +owner_id: UUID
        +owner_role: guardian | ward
        +artifact_type: interactive_courseware | grading_report | lesson_pack | creative_work
        +source_thread_id: UUID?
        +title: str
        +status: drafting | ready | failed
        +retention_status: temporary | saved | deleted | expired
        +cursor: int
        +state_revision: int
        +active_revision_id: UUID?
        +attach_baseline(baseline)
        +publish_version(version, revision_id?)
        +begin_revision(revision_id, base_version_no, expected_state_revision)
        +undo()
        +redo()
        +save()
        +rename(title)
        +delete()
        +expire(now)
    }
    class VerificationBaseline {
        +baseline_hash: str
        +dossier_ref: UUID?
        +confidence: high | medium | low
        +items: list
    }
    class ArtifactVersion {
        +version_no: int
        +parent_version_no: int?
        +baseline_hash: str?
        +change_summary: str
        +verification_status: verified | partial_needs_review | unverified_custom | creative
    }
    class MaterialRef {
        +ref_type: attachment_or_artifact
        +ref_id: str
        +version: str
        +anchor_id: str?
    }
    class ArtifactBlock {
        +block_id: str
        +block_kind: str
        +content_hash: str
        +payload: dict
    }
    class VisualSpec {
        +spec_kind: component_scene | math_stage_script | layered_svg | illustration_image
        +content_hash: str
        +runtime_version: str?
        +static_fallback_ref: str
    }
    class ArtifactPatch {
        +patch_id: str
        +op: insert | update | delete | split | replace
        +target_block_id: str?
        +requires_reverify: bool
    }
    EduArtifact "1" *-- "0..*" VerificationBaseline : owns immutable baselines
    EduArtifact "1" *-- "0..*" ArtifactVersion : owns version chain
    ArtifactVersion "1" --> "0..1" VerificationBaseline : binds baseline_hash
    ArtifactVersion "1" *-- "0..*" MaterialRef : source_refs
    ArtifactVersion "1" *-- "1..*" ArtifactBlock : ordered blocks
    ArtifactBlock "1" *-- "0..1" VisualSpec : optional visual
    ArtifactPatch ..> ArtifactBlock : targets block_id
```

### 2.5 Lifecycle State Diagrams（两个独立正交状态维度）

> **设计说明**：`EduArtifact` 拥有**制作状态（`status`）**与**保留状态（`retention_status`）**两个正交状态维度，互不覆盖（例如 `ready` 态下既可处于 `temporary`，也可转为 `saved` 后继续修订与 Undo/Redo），因此分两张状态图表达以避免笛卡尔积爆炸。

**维度 A · 制作状态（`status`）**：
```mermaid
stateDiagram-v2
    [*] --> drafting: CreateEduArtifact
    drafting --> drafting: AttachVerificationBaseline (阶段1核验速览可读)
    drafting --> ready: PublishArtifactVersion (v1)
    drafting --> failed: FailArtifactProduction
    ready --> ready: RequestArtifactRevision / PublishArtifactVersion (v2+)
    ready --> ready: UndoArtifactVersion / RedoArtifactVersion
    failed --> drafting: CreateEduArtifact (新 command_id 重试)
```

**维度 B · 保留状态（`retention_status`，`deleted` / `expired` 为终态，拒绝一切迟到写入）**：
```mermaid
stateDiagram-v2
    [*] --> temporary
    temporary --> saved: SaveEduArtifact [status == ready && no active_revision]
    temporary --> expired: ExpireTemporaryArtifact [now >= expires_at]
    saved --> deleted: DeleteEduArtifact
```

### 2.6 Domain Services

1. **`ArtifactInvariantPolicy`**（无状态）
   - **输入 / 输出**：`(owner_role, artifact_type, candidate_version, baseline?, patch?) -> ValidationResult`
   - **核心规则**：
     - **角色-形态红线**：`owner_role == "ward"` 禁止创建 `grading_report` 与 `lesson_pack`；Ward 的 `interactive_courseware` 仅限概念/原理演示，禁止包含受保护作业题完整答案；
     - **批改诚实红线**：`grading_report` 中任一 `grading_item` 手写置信度不足或等价性未证实时，须标 `needs_manual_review=true`，整版 `verification_status` 强制降级为 `partial_needs_review`；
     - **出题自验红线**：`lesson_pack` 中任一 `variant_question` 未通过 `ProblemSolving` 自解自验，禁止标为 `verified`；
     - **纠错诚实红线**：`requires_reverify=true` 且复核与确定性引擎矛盾时，拒绝标为 `verified`，仅经成人显式二次确认（`allow_unverified_override=true`）才允许发布为 `unverified_custom`；
     - **失败与降级诚实红线**：未通过沙箱预运行或独立审核的动态 HTML 严禁发布；初版失败仅在 `VerificationBaseline` 具备具体题目客观核验结论（`final_answers` 非空）时才允许附带 `degraded_text` 作为核验参考，严禁将纯通用概念需求复述伪装为核验摘要；修订失败必须保留原 `ready` 版本并仅释放 `active_revision_id`。
2. **`ArtifactVersionPolicy`**（无状态）
   - **输入 / 输出**：`(versions, cursor, state_revision, op) -> NextVersionState`
   - **核心规则**：`undo`（`cursor > 0`）与 `redo`（`cursor < len - 1`）零模型调用仅移动指针；在途修订未完成时用户执行 Undo/Redo，立即推进 `state_revision` 并清空 `active_revision_id` 废弃旧任务；迟到任务 CAS 校验基础版本与 `state_revision` 任一不匹配均返回 `409 revision_base_changed`；从历史指针发布新版本时截断旧 redo 分支且单调递增 `version_no`（上限默认 20 版）；每次 Undo/Redo 的核验摘要严格投影自目标版本绑定的不可变 `baseline_hash`。

---

## 三、Application Commands & 异步/跨领域状态变化时序

### 3.1 State-change Trigger Matrix

| Trigger and source | Trigger class | Interface / entrypoint | Receiving Command | Aggregate / domain method | Local domain event | Outbox / next action | Consistency, idempotency, failure |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| Agent 编排或用户创建产物 | User/API intent | `POST /v1/artifacts` / `EduAgentOrchestrator` | `CreateEduArtifact` | `EduArtifact.create()` | `EduArtifactCreated` | 投递异步编排/渲染任务 | 本地短事务；幂等键 `owner_id + command_id`；越权形态 `403` |
| Worker 完成阶段 1 核验 | Deferred worker | Infrastructure Worker Adapter | `AttachVerificationBaseline` | `EduArtifact.attach_baseline()` | `VerificationBaselineAttached` | 刷新只读视图 | 本地短事务；幂等键 `artifact_id + baseline_hash` |
| Worker 完成编排/渲染/审稿 | Deferred worker | Infrastructure Worker Adapter | `PublishArtifactVersion` | `ArtifactInvariantPolicy` + `ArtifactVersionPolicy` + `publish_version()` | `ArtifactVersionPublished` | 释放槽位；若为 Ward 已保存创作则 Outbox 发 `CreationFootprintRecorded.v1` | 本地短事务 + CAS；校验不过不落库，迟到任务 `409` |
| Worker 有界重试耗尽 | Deferred worker | Infrastructure Worker Adapter | `FailArtifactProduction` | `EduArtifact.mark_failed()` | `ArtifactProductionFailed` | 附带纯文本降级引用（如有） | 本地短事务；幂等键 `artifact_id + revision_id` |
| 用户发起对话局部修订 | User/API intent | `POST /v1/artifacts/{id}/revisions` | `RequestArtifactRevision` | `EduArtifact.begin_revision()` | `ArtifactRevisionRequested` | 投递局部 Patch 任务 | 本地短事务 + CAS；已有在途修订返回 `409` |
| 用户点击 Undo / Redo | User/API intent | `POST /v1/artifacts/{id}/{undo\|redo}` | `UndoArtifactVersion` / `RedoArtifactVersion` | `ArtifactVersionPolicy` + `undo()` / `redo()` | `ArtifactCursorMoved` | 无（同步返回最新视图） | 强一致本地短事务；**零模型调用（<50ms）**；越界 `409` |
| 用户主动保存产物 | User/API intent | `POST /v1/artifacts/{id}/save` | `SaveEduArtifact` | `EduArtifact.save()` | `EduArtifactSaved` | 原图副本同事务提交；Ward 创作 Outbox 发 `CreationFootprintRecorded.v1` | 本地短事务 + CAS；仅 `ready` 且无在途修订可保存 |
| 用户修改标题 | User/API intent | `PATCH /v1/artifacts/{id}` | `RenameEduArtifact` | `EduArtifact.rename()` | `EduArtifactRenamed` | 列表立即更新 | 本地短事务 + CAS；仅 `saved`，标题去空白 1–80 字 |
| 用户确认删除 | User/API intent | `DELETE /v1/artifacts/{id}` | `DeleteEduArtifact` | `EduArtifact.delete()` | `EduArtifactDeleted` | 事务内删聚合与素材副本，作废在途任务 | 本地短事务；幂等返回 `204` |
| 定时清理器检查到期 | Scheduled job | Infrastructure Scheduler | `ExpireTemporaryArtifact` | `EduArtifact.expire()` | `TemporaryArtifactExpired` | 级联清理到期临时记录 | 本地短事务；仅清理已标到期的 `temporary`（如源对话删除/清空后），重复扫描无副作用 |

### 3.2 异步创建与局部修订时序图（由 `EduAgentOrchestrator` 驱动，本域与 `ProblemSolving` 零直接依赖）

```mermaid
sequenceDiagram
    actor U as Teacher / Coach / Guardian / Ward
    participant IF as Interface (FastAPI)
    participant CMD as ArtifactWorkspace Commands
    participant PM as EduAgentOrchestrator (Application Process Manager)
    participant RN as Model Director, Render & Judge (Infrastructure)
    participant AGG as EduArtifact (Aggregate Root)

    U->>IF: 在对话中创建产物（经 Conversation Handoff 解析）或 从「我的资源库」发起局部修订
    IF->>CMD: CreateEduArtifact / RequestArtifactRevision
    CMD->>CMD: 鉴权并解析指定来源，失败则不启动制作
    CMD->>AGG: 校验版本与 CAS，创建 drafting 或锁定 active_revision_id（本地短事务）
    CMD-->>IF: 202 Accepted {artifact_id, state_revision}
    CMD--)PM: 触发异步编排 / 局部修订任务

    Note over PM: 若需核验/批改/出题自验，由 EduAgentOrchestrator 调用 ProblemSolving Tool 获取 VerificationBaseline
    alt 读题判定题面与原图均缺失（needs_student_confirmation=true 且无有效题干/小问）
        PM->>CMD: FailArtifactProduction(problem_context_missing)
        CMD->>AGG: 初版立即置 failed（fail-fast，严禁臆造课件或标 verified）
    else 取得有效 VerificationBaseline 或无需独立求解
        opt 取得新的 VerificationBaseline
            PM->>CMD: AttachVerificationBaseline(artifact_id, baseline)
            CMD->>AGG: 挂接不可变基线（本地短事务，首段核验速览可读）
        end

        PM->>RN: 生成初稿（courseware.author，24K 上限）或局部 Patch（courseware.revise）（事务外）
        opt 初稿触发 length_truncated / json_parse_error / contract_error 且预算允许
            PM->>RN: 复用既有基线触发至多 1 次精简模式重生成（author_compact，compact_mode=true）
        end
        alt 未获得合法候选（精简重生成仍失败 或 超时/初始化异常）
            PM->>CMD: FailArtifactProduction(reason_code, degraded_text?)
            CMD->>AGG: 初版置 failed；修订仅释放槽位保留原 ready 版本（永不永久卡死 drafting）
        else 已获得合法候选
            PM->>RN: MathStage 脚本隔离预运行（至多 2 次修复）→ 异构质量审稿（至多 1 次修复）（事务外）
            alt 审核通过
                PM->>CMD: PublishArtifactVersion(candidate_version, expected_state_revision)
                CMD->>AGG: ArtifactInvariantPolicy + ArtifactVersionPolicy + CAS 校验并发布版本
            else 有界重试耗尽
                PM->>CMD: FailArtifactProduction(reason_code, degraded_text?)
                CMD->>AGG: 初版置 failed；修订仅释放槽位保留原 ready 版本
            end
        end
    end
```

> **跨轮创建与失败重试的上下文边界**：从对话转入异步课件创建（含按钮直达与失败重试）时，自包含题干与历史题图由 `Conversation` 的统一 Handoff Context 解析并装配（见 [domain-conversation.md §3.4.3](domain-conversation.md#3-统一跨轮上下文与-skill-交接契约unified-handoff-context2026-12-07-演进)）；失败课件点击重试时须保留原课件已绑定的 `attachment_keys` 或经同线程 Handoff 重新解析，严禁固定传空附件覆盖原题图。

#### Sequence Diagram Participant Inventory（Async Production）

| Participant | Canonical type | Owned responsibility |
| :--- | :--- | :--- |
| Teacher / Coach / Guardian / Ward | Actor | 发起产物创建、对话局部修订或从资源库重开修订 |
| Interface (FastAPI) | Interface | 鉴权、参数校验、幂等头解析与 HTTP 202/409/403 映射 |
| ArtifactWorkspace Commands | Command | 守卫本地短事务、CAS 乐观锁、幂等性并调用聚合与领域服务 |
| `EduAgentOrchestrator` | Process Manager | 统一编排层（位于 Application 层）：按需调用 `ProblemSolving` Tool 获取 `VerificationBaseline` 并驱动生成、精简自愈、门禁修复与失败兜底，再通过本域 Command 提交；不直接改表 |
| `Model Director, Render & Judge` | Infrastructure | 互动课件生成/精简重生成/Patch 修订、Headless JS 隔离预运行与异构质量审稿 |
| `EduArtifact` | Aggregate Root | 守卫版本不可变、核验诚实不变量、并发修订槽位与终态保护 |

Guardian Web 工作台从活动产物提交修订时携带目标产物、基准版本和对话。文档修订和回执在同一事务中提交。互动课件在接收命令时记录修订指令，发布、失败或因撤销和重做取消时在同一 CAS 事务更新回执。对话清空后，旧代际的回执不会重新出现在当前时间线。历史卡片可以读取指定的不可变版本；从当前活动指针提交写命令。互动课件的初版卡片从产物状态和版本记录投影，刷新对话可恢复制作结果。

### 3.3 跨领域 Outbox 编排流（Ward 创作足迹发布：Command–Event–Query Flow）

```mermaid
sequenceDiagram
    actor W as Ward
    participant IF as Interface (FastAPI)
    participant CMD as SaveEduArtifact (Command)
    participant AGG as EduArtifact (Aggregate Root)
    participant OB as Outbox Publisher (Infrastructure)
    participant EV_C as Evaluation Consumer → RecordCreationFootprint
    participant MU_C as Memory Consumer → IngestInterestSignal

    W->>IF: POST /v1/artifacts/{id}/save（保存自由创作作品）
    IF->>CMD: SaveEduArtifact(owner_id, artifact_id, expected_state_revision)
    CMD->>AGG: save() 校验保存不变量
    AGG-->>CMD: EduArtifactSaved
    CMD->>OB: 同一事务保存聚合和来源，写入创作足迹 Outbox
    CMD-->>IF: 200 OK {EduArtifactView}
    OB--)EV_C: 投递 CreationFootprintRecorded.v1（幂等键 artifact_id + version_no）
    OB--)MU_C: 投递 CreationFootprintRecorded.v1（幂等键 artifact_id + version_no）
    EV_C->>EV_C: 投影晚间「好奇心与创作足迹」
    MU_C->>MU_C: 仅写入独立 Interest Signal（严禁修改客观学业掌握度）
```

#### Sequence Diagram Participant Inventory（Cross-Domain Outbox）

| Participant | Canonical type | Owned responsibility |
| :--- | :--- | :--- |
| Ward | Actor | 主动保存自由创作作品至「我的作品」 |
| Interface (FastAPI) | Interface | 鉴权与请求转发 |
| `SaveEduArtifact` | Command | 校验权限、事务外拉取原图副本后同事务提交保存状态与 Outbox |
| `EduArtifact` | Aggregate Root | 校验 `status==ready`、无在途修订且未到期，迁移至 `saved` |
| Outbox Publisher | Infrastructure | 事务提交后可靠投递 `CreationFootprintRecorded.v1` |
| `Evaluation` / `Memory` Consumer → Command | Interface + Command | 校验事件 schema/version、按 `artifact_id + version_no` 去重并各自更新本地模型 |

### 3.4 Complete Command Cards（覆盖全部写命令）

#### 来源与局部修订（目标设计）

以下约束扩展 §3.1 已有命令和 §3.2 异步时序，不增加聚合根或跨域事务。版本包含来源定位值，旧版本缺少此字段时按来源未知处理，不从对话时间或标题猜测。

| 用户意图与触发 | 命令与事务 | 失败和恢复 |
|---|---|---|
| 以旧版片段另做一份 | 应用层先通过受权 Query 取得内容，`CreateEduArtifact` 只写新根。规范化来源列表计入请求摘要，新旧产物可独立演进 | 原作不变。同命令异载返回 409，缺失或越权来源不启动制作 |
| 只改指定片段 | `RequestArtifactRevision` 比较当前版本、状态修订号和目标块，锁定修订槽。新来源只用于本次修改，未修改块保留原有出处 | 无法定位返回 422，过期基线返回 409。基于历史版本另作时走创建路径 |
| 异步完成 | 生成与核验在事务外。应用层发布前复查来源授权与版本。根通过 `publish_version` 校验修订槽和依赖，版本、来源、回执与必要 Outbox 原子提交 | 权限失效停止发布，通过失败命令释放本次槽位。重复完成返回原回执，迟到任务不得释放其他修订槽 |

技能可以返回候选块、依据与核验结果，工作区按交付意图组装。只改讲法时复用未变内容；若条件、引用片段或核验依据发生变化，受影响结论需重新核验。无法界定影响时扩大复核范围，禁止沿用不确定的 verified。禁止反向改写历史版本或自动级联改动其他产物。

##### 第四阶段实现边界

**本轮组合**。成人 Agent 在技能结果通过写入校验后，将可复用的正文、图示、受权图片和音频登记为[本轮片段](../../duxue-server/app/application/capabilities/workspace/fragments.py)。后续创作步骤只收到编号、类型与短预览。作者按所需顺序在候选块中指定 `fragment_ref`。服务端从本轮取回原块，分配新块 ID，忽略模型填入的替代内容，随后核验组合结果。编号过期、类型不符或越权时不接受该引用。原页、批注、教师备注、待复核草稿和互动脚本均不登记。中间步骤无需创建产物。独立交付仍按原有多成果路径执行。

**局部修订**。成人文档详情的 `revision_anchors` 与块数组位置一一对应。优先用块 ID，旧块使用版本内序号。空值表示不支持或定位有歧义。向 `POST /v1/artifacts/{id}/commands` 提交 `action=revise`、`expected_revision`、`command_id` 和 `instruction` 时，可另带以下字段。

| 字段 | 约束 |
|---|---|
| `target` | 一个产物型 `MaterialRef`，必须指向当前产物、当前版本和一个明确的可编辑块。现阶段选区为整块，段内引用仅用于读取。 |
| `material_refs` | 仅供选中块修订使用的新材料，复用材料读取权限和长度限制。生成前与发布前均核对。 |

[修订命令](../../duxue-server/app/application/commands/workspace_documents.py)对目标和新来源计算请求摘要。无选区、无新增来源时沿用旧摘要。同步路径沿用生成前后两次版本检查与命令回执，不另设修订槽。由模型复核整体一致性，[领域规则](../../duxue-server/app/contexts/artifact_workspace/domain/revision.py)检查选区、类型、标识及其他块是否变化。影响超出选区时拒绝发布，用户可选择整稿修订。未修改块取自原始快照，避免把展示用媒体 URL 写入新版本。需要后台新生成插画的创作块暂走整稿修订。既有异步插画发布保留独立的基线版本和任务回执校验。

**来源与使用**。在版本 JSON 中，`material_refs` 记录制作时提供的材料，`block_sources` 记录明确用于局部修订的引用，`fragment_origins` 记录原样复用块的生产技能、步骤和位置。步骤编号只在该轮内有意义。旧快照不倒推出处。受众交付不输出这些内部字段。历史版本另作走已有引用与创建路径。切换打印、预览或授课不写版本。学生绘本和 MathStage 沿用原有修订协议。

#### 1. `CreateEduArtifact`
```python
class CreateEduArtifactInput(BaseModel):
    owner_id: UUID
    owner_role: Literal["guardian", "ward"]
    artifact_type: Literal["interactive_courseware", "grading_report", "lesson_pack", "creative_work"]
    command_id: str
    source_thread_id: UUID | None = None
    source_refs: list[MaterialRefInput] = Field(default_factory=list)  # 目标扩展
    prompt_text: str = Field(max_length=4000)
    attachment_keys: list[str] = Field(default_factory=list, max_length=8)
    target_grade_hint: str | None = None
```
- **授权与前置**：校验所有者身份、`owner_role` 与 `artifact_type` 合法性（Ward 禁建 `grading_report`/`lesson_pack`）、附件前缀归属与账号级频控（通用色情/暴力安全直接复用上游 LLM/生图 API 过滤）。
- **事务与幂等**：本地短事务仅创建 `drafting / temporary` 聚合并入队异步任务；幂等键 `owner_id + command_id`（同键同载返回同一 `artifact_id`，同键异载 `409`）。
- **事件与失败**：本地事件 `EduArtifactCreated`；越权 `403`，超频 `429`。

#### 2. `AttachVerificationBaseline`
```python
class AttachVerificationBaselineInput(BaseModel):
    artifact_id: UUID
    baseline: VerificationBaseline
```
- **入口与前置**：仅内部 Worker Adapter 触发；聚合须未进入 `deleted / expired` 终态。
- **事务与幂等**：本地短事务调用 `attach_baseline()`；幂等键 `artifact_id + baseline.baseline_hash`，重复调用无副作用。

#### 3. `PublishArtifactVersion`
```python
class PublishArtifactVersionInput(BaseModel):
    artifact_id: UUID
    revision_id: UUID | None
    base_version_no: int | None
    expected_state_revision: int
    candidate_version: ArtifactVersion
    requires_reverify: bool = False
    reverify_passed: bool | None = None
    allow_unverified_override: bool = False
```
- **入口与前置**：仅内部 Worker Adapter 触发；v1 时 `revision_id=None`，修订版须严格匹配 `active_revision_id`、`base_version_no` 与 `expected_state_revision`。
- **领域校验与事务**：依次执行 `ArtifactInvariantPolicy` 与 `ArtifactVersionPolicy`，通过后原子提交新版本、推进 `cursor` 与 `state_revision`、释放 `active_revision_id`；若为 `owner_role=="ward"` 且 `retention_status=="saved"` 且 `artifact_type=="creative_work"`，同事务写 Outbox `CreationFootprintRecorded.v1`。
- **失败**：CAS 不匹配返回 `409 revision_base_changed` 拒绝激活迟到结果，不截断历史。

#### 4. `FailArtifactProduction`
```python
class FailArtifactProductionInput(BaseModel):
    artifact_id: UUID
    revision_id: UUID | None
    reason_code: Literal[
        "output_safety_blocked",
        "output_length_truncated",
        "model_timeout",
        "model_output_invalid",
        "production_failed",
    ]
    degraded_text: str | None = None  # 仅当 VerificationBaseline 含具体题目核验结论（final_answers 非空）时传入
```
- **入口与行为**：由内部 Worker / Process Manager 在有界重试耗尽或任意外层初始化/追踪异常时触发（确保异步任务永不静默退出而永久卡死 `drafting` 或 `active_revision_pending`）；初版失败迁移 `drafting → failed` 并记录闭集 `reason_code` 与可选 `degraded_text`；修订失败仅释放匹配的 `active_revision_id` 并保留原 `ready` 版本不破坏。幂等键 `artifact_id + revision_id`。
- **状态提示分口径**：写回运行态 `ProductionStatus` 时，初版失败按 `reason_code` 给出明确原因（**禁止使用“已保留可用内容”**）；修订失败明确提示“本次修订未完成，已保留当前可用版本”。

#### 5. `RequestArtifactRevision`
```python
class RequestArtifactRevisionInput(BaseModel):
    owner_id: UUID
    artifact_id: UUID
    command_id: str
    instruction: str = Field(min_length=1, max_length=1200)
    base_version_no: int
    expected_state_revision: int
    source_refs: list[MaterialRefInput] = Field(default_factory=list)  # 目标扩展
    target_block_id: str | None = None
    allow_unverified_override: bool = False  # 仅成人角色允许置 True
```
- **授权与行为**：校验所有者、`status=="ready"`、未过期/未删、无活跃 `active_revision_id` 及 CAS 版本号；锁定修订槽位并投递局部 Patch 任务；幂等键 `artifact_id + command_id`；冲突返回 `409`。

#### 6. `UndoArtifactVersion` / `RedoArtifactVersion`
```python
class MoveArtifactCursorInput(BaseModel):
    owner_id: UUID
    artifact_id: UUID
    command_id: str
    expected_state_revision: int
```
- **行为与性能**：校验所有者与 `expected_state_revision`，调用 `ArtifactVersionPolicy` 仅移动 `cursor` 并递增 `state_revision`；若存在在途修订则立即清空 `active_revision_id` 废弃旧任务。纯本地短事务、**零模型调用（<50ms）**；越界返回 `409`。

#### 7. `SaveEduArtifact`
```python
class SaveEduArtifactInput(BaseModel):
    owner_id: UUID
    artifact_id: UUID
    command_id: str
    expected_state_revision: int
    title: str | None = Field(default=None, max_length=80)
```
- **前置与事务**：校验所有者、`status=="ready"`、无在途修订且未到期；事务外读取私有题图生成缩略图与原图副本，随后本地短事务清空 `expires_at`、置 `retention_status="saved"`、提交原图副本；若为 Ward `creative_work` 同事务写 Outbox `CreationFootprintRecorded.v1`。已保存重复调用幂等返回既有视图，素材不可读不改变状态。

#### 8. `RenameEduArtifact` & `DeleteEduArtifact`
```python
class RenameEduArtifactInput(BaseModel):
    owner_id: UUID
    artifact_id: UUID
    command_id: str
    expected_state_revision: int
    title: str = Field(min_length=1, max_length=80)

class DeleteEduArtifactInput(BaseModel):
    owner_id: UUID
    artifact_id: UUID
    command_id: str
    expected_state_revision: int | None = None
```
- **规则**：均仅限所有者操作；`Rename` 仅允许 `saved` 态且标题去空白后 1–80 字；`Delete` 置 `deleted` 终态、事务内移除聚合与素材副本并作废在途任务，目标已不存在时幂等返回 `204`。

#### 9. `ExpireTemporaryArtifact`
```python
class ExpireTemporaryArtifactInput(BaseModel):
    now: datetime
    batch_limit: int = 200
```
- **入口与规则**：Infrastructure Scheduler 定期触发；仅扫描 `retention_status=="temporary"` 且 `expires_at <= now` 的记录置为 `expired` 并级联清理，重复扫描无副作用。

---

## 四、CQRS Query 侧与 Interface 契约

### 4.1 Queries（输入/输出契约、来源与一致性）

#### 材料与交付查询（目标设计）

`MaterialRef = {ref_type, ref_id, version, anchor_id?}`。产物版本使用不可变版本号，附件使用受控对象版本或内容摘要。片段在指定版本内定位，可指向块、页或已登记的原图区域。引用不能包含任意 URL、存储密钥或其他用户的原始数据。两种查询的已实现范围见下文。

| Query | 返回 DTO 与用途 | 授权、一致性与失败 |
|---|---|---|
| `GetMaterialSlice(actor, ref, purpose)` | `{ref, content, media_refs[], content_hash, limitations[]}`，供本轮上下文按需加载原文 | 只读已提交版本与当前可见片段。缺失不改读最新，引用无权或不存在时对外统一为不可用。校验附件归属，拒绝越权跨线程访问 |
| `GetArtifactDelivery(actor, artifact_id, version_no, audience, mode)` | `{artifact_id, version, audience, mode, policy, title, blocks[], allowed_actions[], delivery_grade, warnings[], candidates?}`，仅返回允许呈现的字段及受控媒体 | 身份取自鉴权，用户指定受众与用途只能收窄权限。版本内容固定，访问权每次重查。未发布版本不冒充可用，非法组合返回 422，不安全的输出明确阻断 |

#### 第二阶段材料读取与来源

`GET /v1/agent/materials/{artifact_id}?version=2` 返回有权读取的版本列表、全文定位值、片段预览、原图定位值和该版本的来源。省略版本用于打开选择器，发送时必须携带确定版本。客户端直接使用返回的 [MaterialRef](../../duxue-server/app/application/ports/materials.py)，不能将标题、预览、URL 或存储键作为定位值。

| 类型 | 定位方式 | 当前范围 |
|---|---|---|
| `artifact` | `ref_id` 为产物 ID，`version` 为正整数。省略 `anchor_id` 读取可见文本 | 成人文档块与空行分段、作品页、已保存课件的结构化步骤。块无稳定 ID 时使用版本内序号。课件 HTML 与内部核验数据不参与引用 |
| `attachment` | `ref_id` 为持有原图的产物 ID，`version` 为图片数据 URL 的 SHA-256，`anchor_id` 标识原图页 | 有受控图片键及快照的成人文档原页。核验归属和摘要后固定本次读取的图片。暂不支持任意裁剪区域 |

[读取实现](../../duxue-server/app/application/queries/materials.py)校验所有权、临时资源有效期和来源对话可见性。无权、已失效或版本不存在统一返回 404。未找到或无法唯一识别的片段返回 422。既有成果独立保存，来源失效时不能再读取原文。

撤销和分支变更不使已授权的历史引用失效。版本选项包含当前分支和本次读取的确切版本。材料选择器按 `is_paragraph` 区分段落与整块。附件在锁定线程前读取，提交时重新核对权限和引用，只复用本轮已读取的图片，缺失时拒绝提交。

成人文档在不可变版本 JSON 中保存 `material_refs`。学生绘本保留原有页面数组，在根的 `version_sources` 中按版本编号记录来源。课件在根中保留初始制作来源。修订沿用原有出处，历史数据缺失时返回未知。明确选区和同轮复用的块级出处见[第四阶段实现边界](#第四阶段实现边界)。

#### 受众交付接口

Artifact 保存创作源内容，Delivery 是只读的受众投影。[产物表现层](design-server.md#产物表现层)负责跨端视觉适配。交付只对授权内容执行展示适配，复核覆盖实际展示结果。主题不作为领域实体或版本字段。

**先区分独立成果，再选择交付片段。** 主 Agent 把每份成果的实际使用者、目的与约束传给创作步骤，创作和独立复核同时参考本份要求与用户原话。可直接发放的独立材料应无需收件人删除组织者说明或参考结论。用户明确要求的示范、解析、自查或合编内容按请求保留。用途由本次对话和交付决定，不增加块级受众属性。

普通正文按段复核。每个候选段落携带原块的 `heading`，标题和正文共同参与复核标识计算。单选中间段仍显示标题，同一块选中多段只在首个选中段前显示一次。标题不会独立获得交付资格，也不从标题文字推断权限。结构化教师备注和其他受限字段继续按类型过滤。

[交付查询](../../duxue-server/app/application/queries/artifact_delivery.py)使用 `GET /v1/artifacts/{id}/versions/{version}/delivery?audience=…&mode=…`。沿用既有身份与归属校验。原详情接口用于有权编辑者，不可作为学生或投屏视图的失败回退。查询不入队、不修改游标、不写学习记录。若需要异步制作新文件，由独立写命令受理；本次不引入新的导出任务生命周期。

每次读取都重新鉴权，取得版本快照后释放数据库连接。成人向学生交付时，先按图示来源和位置的摘要前缀筛选，再用包含实际图片内容的完整复核标识确认。前缀不能单独授权。[图示缓存](../../duxue-server/app/infrastructure/media/diagram_cache.py)只保存渲染后的 PNG，按格式和源码摘要复用。同一缓存目录下最多并行四次渲染，同图并发请求共用一次结果。目录默认为 `~/.cache/duxue-diagrams-v1`，支持 `XDG_CACHE_HOME`，写入后按修改时间淘汰旧文件，容量上限 128 MiB。

| 用途 | 允许的内容 | 必须排除或限制 |
|---|---|---|
| 成人备课 | 有权材料、依据、答案、教师备注与核验状态 | 无权学生资料、内部草稿与模型私有上下文 |
| 授课投屏 | 公开材料、演示及教师主动揭示的教学步骤 | 默认不显示答案，始终排除私人批注、教师备注和个人信息 |
| 自学与作业辅导 | 授权学习材料、按策略允许的提示或反馈 | 作业保护优先，不能通过重开、切换用途或媒体附件获取受限内容 |
| 学生打印 / 教师打印 | 学生版仅含可分发内容与记录空间，教师版可另含答案和判据 | 学生版排除解析、答案和教师专用信息。两版独立生成，不能共用未区分受众的缓存 |

**当前范围（delivery-1）**

- 成人以 `teacher/prepare` 读取本人可见版本。仅此组合返回可勾选的 `candidates`。片段标识绑定策略、所有者、产物、版本、位置和实际内容。自由文本按自然段复核，整段混有私密信息时需取消勾选或先修订。图示先转为去元数据的 PNG，像素内容由成人复核。原页、批注图、音频、外链、替代文本、脚本和未审核回退不进入候选。
- 成人预览 `student/present`、`student/study` 和 `student/print` 时，用 `approved` 传逗号分隔的片段标识。服务端按原顺序重建，标识失配返回 409。授课按 `reveal` 逐步增加已选步骤，初值为 0。教师备注、判据和解析只在教师视图中出现。学生身份仅可用 `student/study` 阅读本人仍可见的绘本文字。片段选择不产生跨账号授权，原有辅导策略继续生效。
- 默认片段投影只输出纯文本、内嵌 PNG 和记录空间。未知可选内容省略并提示，关键材料不可用或没有可展示内容时返回 `blocked`，禁用导出。这里的 `ready/static/blocked` 表达可呈现程度，教学内容核验仍由原版本负责。
- 在同一路径追加 `/export`，限定 `mode=print` 和 `format=pdf|png`。每次重查权限与片段，输出标识区分身份、受众、版本、内容、格式及策略。教师版标注用途。旧 `/v1/artifacts/{id}/export` 只供成人下载原稿，支持固定版本。Office、SVG 不开放学生出口。

#### 资源库连续讲解

Guardian Web 把最多 12 个有序的 `artifact_id + version` 引用和位置放在页面 URL 中。缺失版本时要求重选。队列只用于本次播放，Delivery 仍是只读投影。打开链接或刷新先显示遮挡页，只恢复顺序和位置，无法获得分享人的权限。

- 教师可按选择顺序讲解，或用自己的要求发起 `POST /v1/artifacts/delivery-order`。服务端先校验每个已保存版本的归属和分支，再把序号、类型、标题与有限的小标题交给主 Agent。只接受原序号的完整排列，不执行技能或工具。排序失败或请求期间选项有变，保留教师的选择。
- 复核页按版本暂存勾选和已揭示步数，允许逐份切换检查。开始连讲后仅请求学生投影，未复核时遮挡并允许跳过，权限或摘要失效时移除展示内容。退出投屏先遮挡，教师明确返回复核后才展示候选。批准状态和进度不写入地址栏或持久存储。
- 完整互动演示单独复核。仅成人所有者可对 `verification_status` 和 `delivery_grade` 均为 `verified` 的课件请求 `teacher/prepare&stage=preview`。通过静态安全检查后按学生运行环境组装离线沙箱，教师须检查交互可达内容并批准整份。摘要绑定所有者、资源、版本、策略和实际组装结果。授课时以 `student/present` 和 `stage=<摘要>` 重验，不能混用静态片段选择或揭示步数。沙箱只允许脚本，不授予同源能力。学生账号、自学和打印不提供该出口。互动不可用时教师可另行复核静态片段，不能回退到编辑详情。切换后重新加载互动舞台，不恢复脚本内部状态。

#### `GetEduArtifactView`
- **消费方**：`duxue-app` 与未来 Web 工作台产物详情页。
- **来源与脱敏**：直读 `edu_artifacts` + `edu_artifact_versions`；严格校验 `owner_id`；私有原图仅在详情鉴权返回短期签名或受权字节，绝不暴露模型隐藏草稿。
- **一致性**：对 Undo / Redo / Save / Rename **强一致**；对异步生成/修订 **最终一致**（配合 SSE 或轮询）。

```python
class GetEduArtifactQuery(BaseModel):
    owner_id: UUID
    artifact_id: UUID

class EduArtifactView(BaseModel):
    artifact_id: UUID
    artifact_type: Literal["interactive_courseware", "grading_report", "lesson_pack", "creative_work"]
    title: str
    status: Literal["drafting", "ready", "failed"]
    retention_status: Literal["temporary", "saved", "deleted", "expired"]
    state_revision: int
    active_revision_pending: bool
    failure_reason: str | None             # 闭集 ProductionFailureReason，仅失败态非空
    degraded_text: str | None              # 仅当存在具体题目客观核验结论时返回，不复述通用需求
    verification_summary: dict | None
    current_version: dict | None          # version_no, baseline_hash, verification_status, delivery_grade, review_warnings[], review_notes[], change_summary, blocks[]
    history_controls: dict                # cursor, total_versions, can_undo, can_redo, version_summaries[]
    updated_at: datetime
    expires_at: datetime | None
```

#### `GetArtifactProductionStatus`
- **消费方**：产物生成/修订进度条与失败提醒条。
- **来源与一致性**：只读查询运行阶段（`solving | directing | rendering | judging | ready | failed`），最终一致（秒级）。

```python
class ArtifactProductionStatusView(BaseModel):
    artifact_id: UUID
    stage: Literal["solving", "directing", "rendering", "judging", "ready", "failed"]
    message: str
    revision_id: str | None = None
    error_code: str | None = None          # 闭集 ProductionFailureReason，驱动端侧分场景提示与恢复按钮
    updated_at: datetime
```

- **端侧交付成色与失败态展示契约（Query 消费约定）**：
  - **草稿/降级交付（`status == "ready"` 且 `delivery_grade != "verified"`）**：正常渲染画布与内容，顶部展示非阻塞提示条呈现 `review_warnings` / `review_notes`（如“草稿 · 教学审核有 1 项待核对”或“已降级为静态步骤版”），并在提示条旁提供 **「按提示继续修复」** 快捷按钮（直接把 `review_notes` 作为修订指令发起下一轮迭代）。
  - **初版硬失败（`status == "failed"`，仅限安全拦截或无任何可渲染草稿）**：按 `failure_reason` 映射用户可理解的原因说明（禁止出现“已保留可用内容”），并提供明确恢复入口：①「精简版重试」（针对 `output_length_truncated`，自动附带聚焦单典型例题与精简样式的约束重新发起）；②「原样重试」（针对 `model_timeout` / `model_output_invalid` 等偶发失败）；③「修改要求」（将原始需求回填至输入框并聚焦）；④「先生成文字讲义」（兜底转做 `lesson_pack`）。仅当 `degraded_text` 非空时以折叠区展示客观核验参考。
  - **修订硬失败（`status == "ready"` 且 `production_status.stage == "failed"`）**：保留当前 `vN` 产物画布与交互完整可用，仅在顶部展示非阻塞提醒条说明本次修订失败原因及“已保留第 vN 版”，并提供「重试本次修改」。

#### `ListSavedEduArtifacts`
- **消费方**：成人「我的资源库」与 Ward「我的作品」。
- **来源与脱敏**：直读 `edu_artifacts` 主表（`retention_status='saved'`），列表仅返回缩略图引用与摘要，不加载全量版本块。
- **一致性**：保存/改名/删除提交后下一次查询**强一致立即可见**。

```python
class ListSavedEduArtifactsQuery(BaseModel):
    owner_id: UUID
    owner_role: Literal["guardian", "ward"]
    artifact_type: str | None = None
    cursor: str | None = None
    limit: int = Field(default=20, ge=1, le=50)

class SavedEduArtifactListView(BaseModel):
    items: list[dict]                     # artifact_id, artifact_type, title, preview_text, thumbnail_ref?, updated_at
    next_cursor: str | None
```

### 4.2 Interface Contracts（终端无关，同时服务 App 与未来 Web 工作台）

```text
GET    /v1/artifacts?saved=true&type=…&cursor=…  → ListSavedEduArtifacts (200 OK)
POST   /v1/artifacts                             → CreateEduArtifact (202 Accepted)
GET    /v1/artifacts/{id}                        → GetEduArtifactView (200 OK)
GET    /v1/artifacts/{id}/status                 → GetArtifactProductionStatus (200 OK)
POST   /v1/artifacts/{id}/revisions              → RequestArtifactRevision (202 Accepted)
POST   /v1/artifacts/{id}/undo                   → UndoArtifactVersion (200 OK + View)
POST   /v1/artifacts/{id}/redo                   → RedoArtifactVersion (200 OK + View)
POST   /v1/artifacts/{id}/save                   → SaveEduArtifact (200 OK + View)
PATCH  /v1/artifacts/{id}                        → RenameEduArtifact (200 OK + View)
DELETE /v1/artifacts/{id}                        → DeleteEduArtifact (204 No Content)

# 跨领域 Integration Event（Outbox）
ArtifactWorkspace.CreationFootprintRecorded.v1   → {event_id, event_type, occurred_at, ward_id, artifact_id, version_no, title, topic_tags[], thumbnail_ref?}
```

- **向后兼容**：既有 `/guardian/courseware/*` 路径作为 `/v1/artifacts/*`（固定 `artifact_type="interactive_courseware"`）的兼容适配层保留。
- **错误映射**：跨账号或越权形态返回 `403`；并发修订/CAS 冲突/Undo 越界返回 `409`；超频返回 `429`；到期返回 `404`。

---

## 五、Infrastructure Design Card

### 5.1 Ports & Adapters

| Port owned by Domain/Application | Concrete adapter | Protocol / dependency | Configuration / secret boundary | Timeout, retry, rate limit | Error mapping / fallback |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `EduArtifactRepository` | `PgEduArtifactRepository` | PostgreSQL + `state_revision` 乐观锁 | 复用服务端连接池 | 短事务，无长锁 | 到期 `404`，冲突 `409`，库不可用可重试 |
| `ArtifactRenderPort` | `HybridMathStageAdapter` + `ImageGenAdapter` + `AudioTimelineAdapter`（P1）+ `HeadlessExportAdapter`（P2） | 本地预置组件校验、无凭证禁网 Headless 预运行、生图接口、私有 OSS | 锁定本地 runtime 版本；预运行进程无业务凭证且禁网；离线按需注入 `katex`（含 `mhchem`）、`three` 与学科原语库（`arith` 等）；`courseware.author`（强路径：主 `deepseek-v4-pro` / 备选 `glm-5.2-fast-preview`）、`courseware.author-fast`（快路径：主 `deepseek-v4.1-flash` / 备选 `qwen3.8-flash`）与 `courseware.revise` 单次输出上限均为 **24K（`max_output_tokens=24576`）**（`courseware.review` 4096、`courseware.plan` 256），模型名与超时由 Admin 托管 | 预运行独立进程墙钟/内存预算外部终止；模型网关保留原始完成结局（`length_truncated` / `incomplete_stream` / `json_parse_error` / `timeout`）并映射闭集领域失败码；主模型异常自动按顺序切备用槽；初稿超长/格式异常自动精简重试至多 1 次，沙箱修复至多 2 次 | 预算耗尽仍失败时不发布残次动态代码，按初版/修订分口径落闭集失败原因并给端侧恢复入口（中期扩展静态分步板书自动降级） |
| `ArtifactJudgePort` | `AdminModelArtifactJudgeAdapter` | 异构 LLM API（严禁与生成同型号） | Admin 快照组件配置 | 单次 25s，打回重修最多 1 次 | 教研质量与防代写审核 fail-closed（通用内容安全复用上游 API） |
| `ArtifactOutboxPort` | `PgOutboxPublisher` | PostgreSQL Outbox 表 + Celery 投递 | 复用服务端 Outbox 通道 | 指数退避重试 + 死信告警 | 投递失败保留 Outbox 待对账重放 |

### 5.2 Entity-Relationship Diagram

- **图源**：本文 §5.2 Mermaid。
- **表归属与角色**：`edu_artifacts` 与 `edu_artifact_versions` 均由 `ArtifactWorkspace` 拥有，共同作为 `EduArtifact` 聚合的权威写表，并直接支撑 `GetEduArtifactView` / `ListSavedEduArtifacts` 强一致查询。
- **外域 ID-only 引用**：`owner_id` 引用 `Identity` 账号、`source_thread_id` 引用 `ConversationThread`，均不建跨领域数据库外键。

```mermaid
erDiagram
    edu_artifacts ||--o{ edu_artifact_versions : owns
    edu_artifacts ||--o{ edu_issue_records : issues
    edu_artifacts {
        uuid artifact_id PK
        uuid owner_id
        string owner_role
        string container_kind
        string artifact_type
        uuid source_thread_id
        string title
        string command_id
        string retention_status
        int state_revision
        timestamp expires_at
        timestamp updated_at
        json payload
        json attachments
    }
    edu_artifact_versions {
        uuid artifact_id PK, FK
        int version_no PK
        json payload
    }
    edu_contents {
        string content_id PK
        int version PK
        string kind
        uuid owner_id
        json body
        json source
        json verification
        timestamp created_at
    }
    edu_issue_records {
        uuid issue_id PK
        uuid artifact_id FK
        int version_no
        uuid owner_id
        string audience
        string title
        json question_order
        json scoring_rubric
        timestamp issued_at
    }
```

### 5.3 Persistence and Transaction

| Aggregate / Query | Repository / Store | Tables, keys, indexes, and FK policy | Transaction owner & atomic writes | Schema migration / compatibility / rollback |
| :--- | :--- | :--- | :--- | :--- |
| `EduArtifact` | `PgEduArtifactRepository` | `edu_artifacts`（PK `artifact_id`；唯一键 `(owner_id, command_id)`；列表索引 `(owner_id, owner_role, retention_status, artifact_type, updated_at DESC, artifact_id DESC)`；清理索引 `(retention_status, expires_at)`）；`edu_artifact_versions`（复合 PK `(artifact_id, version_no)`，FK 级联删） | 各 Command 持有本地短事务；聚合状态、新增版本、素材副本与 Outbox 同事务提交 | 增量 Alembic 从既有 `mentor_coursewares`（迁移 `20261127_41`）平滑扩展或回填（映射 `owner_role="guardian"`, `artifact_type="interactive_courseware"`）；回滚先切回旧入口，禁止删表回滚用户资产 |

### 5.4 Async Delivery and Queries

| Event / Job | Outbox / Producer owner | Consumer adapter → Receiving Command | Idempotency key | Ordering & freshness | Retry, dead-letter, reconciliation, replay |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `artifact.produce` / `artifact.revise`（Celery 任务） | `CreateEduArtifact` / `RequestArtifactRevision` | Celery Worker → `AttachVerificationBaseline` / `PublishArtifactVersion` / `FailArtifactProduction` | `artifact_id + revision_id` | 迟到结果按 `base_version_no + state_revision` CAS 拒收 | 有界重试 + 任务租约防死锁；耗尽触发 `FailArtifactProduction` |
| `ArtifactWorkspace.CreationFootprintRecorded.v1` | `SaveEduArtifact` / `PublishArtifactVersion`（本地事务 Outbox） | `Evaluation` Consumer → `RecordCreationFootprint`；`Memory` Consumer → `IngestInterestSignal` | `artifact_id + version_no` | 允许乱序，消费方按最新 `version_no` 幂等覆盖；最终一致（秒级） | 指数退避重试，失败进死信队列并支持按 `artifact_id` 对账重放 |

### 5.5 Security, Data Governance, and Observability

| Concern | Boundary / mechanism | Redaction, retention, or deletion | Evidence / metric / alert |
| :--- | :--- | :--- | :--- |
| Authorization | 所有读写强制校验 `owner_id + owner_role`；`ArtifactInvariantPolicy` 锁定角色可用 `artifact_type` | 跨账号一律 `403`；私有原图分角色前缀隔离 | 越权拒绝计数告警 |
| Content & Code Safety | 生成接口返回内容过滤或拒答时不发布被拒内容；JS 预运行无凭证禁网 | 临时产物跟随源对话生命周期（不设固定 4h 超时），源对话删除或清空后标到期由定时任务物理清理；已保存产物不受对话删除影响，主动删除产物同步擦除原图副本与版本行 | 安全拦截率、预运行失败率、静态降级率 |
| Trace & Operations | OpenTelemetry + Grafana + Langfuse 传播 `artifact_id`、`run_id`、`version_no` | 原始图片字节与敏感 PII 不入观测 | 分阶段耗时、`reused_block_count`、`verification_status` 分布 |

---

## 六、端侧交互渲染底座：离线 Web 数理舞台（Duxue MathStage Runtime）

> 适用于 `interactive_courseware`（成人完整动态课件 + Ward 原理探索演示）及其他需要预定外交互动画的教育产物：采用**「沙箱自包含 HTML/CSS/JS（主路径）+ 既有预置组件兼容 + 容器外已审核静态图文降级」**混合路线，由服务端 LLM 基于确定性核验基线生成交互代码，客户端提供统一隔离 HTML 容器渲染，彻底摆脱按学科题型穷举前端组件白名单的限制。
>
> **全学科交互引擎演进专题**：底层单一标准 Web 主路径（原生 SVG / Canvas 2D + 原生 HTML 控件 + Pointer Events + 按需离线扩展库 `katex`/`three`/`arith`/`physics`/`chem`/`geom`）、11 类标准 K12 交互枚举及 Playwright 真实交互自动验收协议，见唯一事实源 [MathStage 全学科交互引擎与协议专题设计](topic-mathstage-interactive.md)。

1. **三层渲染路径**：
   - **`math_stage_script`（预定外任意交互/动画主路径）**：针对乘法竖式、分数拆解、几何动态演示、函数变换、物理实验等任意不预设场景，在先取得 `ProblemSolving` 不可变 `VerificationBaseline`（验证优先）的前提下，由 LLM 生成**单文件自包含 HTML/CSS/JS**（内联样式与原生 JS/SVG/Canvas，零外部 CDN 依赖；或遵守 `mount` / `render` / `dispose` 契约的脚本），按内容哈希绑定 `runtime_version`；
   - **`component_scene`（既有预置组件兼容）**：仅保留已验收且前后端 Schema 严格对齐的预置组件（如 `coord_plane_2d`、`solid_geometry_3d`），不得对模型自由发明的非标字段做无校验放行或无关图形绘制；
   - **静态降级**：预运行自动截取的首屏代表图、已审核 SVG 与公式正文保留在隔离容器之外，故障或旧端不兼容时立即可读。
2. **服务端制作 Harness、沙箱预运行与局部 Patch 硬边界**：
   - **Admin Workflow 托管与 4 级有界降级自愈漏斗**：动态课件的 4 阶段制作与修订编排（求解核验 → 教学编排与 HTML 生成 → 沙箱预运行门禁 → 异构审稿与有界修复）统一收编为 Admin Workflow 管理（见 [design-agent.md §4.5](design-agent.md#45-skill-契约与渐进式激活教育通用-agent-一等对象)），不再将 Prompt 与流程硬编码在 Python 适配器中；质检按风险分档，数学结论与核验基线强卡死，纯视觉配色/节奏微调不强行跑重型多轮 Critic。
     当前落地 ID 为 `interactive-courseware`，模型单元为 `courseware.plan` / `courseware.author` / `courseware.author-fast` / `courseware.revise` / `courseware.review`；其中生成与修订单元单次输出上限为 **24K（`max_output_tokens=24576`）**（避免带动画与交互控件的整页自包含 HTML 在 16K 边缘频繁截断，同时避免盲目拉高造成长尾超时；未来图片/音频/视频资产由独立 Tool 生成并返回引用，不占用文本输出上限），Prompt 同步约束数据驱动与代码紧凑。初版和用户修订执行同一草稿或发布快照；拓扑与修复回边来自 Admin，代码仍强制最多 6 次生成/修订/审核单元执行（`MAX_MODEL_CALLS=6`），并在目标工作流拓扑中包含快/强分级路由与初稿精简自愈分支（`prepare` → `initial_fast`→`author_fast` / `initial_complex`→`author` / `revision`→`revise`；`author` 与 `author_fast` 均支持 `author_succeeded`→`sandbox` / `author_compact_retry`→`author_compact`→`sandbox|fail` / `author_failed`→`fail`），整体按以下 4 级漏斗执行有界自愈与降级：
     - **Level 0（主路径）**：基于 `VerificationBaseline` 与方式 A 渐进披露的命中原语卡片，按复杂度路由至 `author_fast` 或 `author` 生成完整互动 HTML，经沙箱预运行与异构教学审核通过后发布 `ready`；
     - **Level 1（初稿截断/格式异常精简自愈，至多 1 次）**：若 `courseware.author` 或 `courseware.author-fast` 发生 `length_truncated`、`json_parse_error` 或 `contract_error` 且仍在总调用预算内，复用已挂接的 `VerificationBaseline`（不重跑解题核验），以 `compact_mode=true` 自动注入精简约束（单文件紧凑实现、聚焦核心演示步骤、去掉冗余装饰与次要动效）重生成至多 1 次；
     - **Level 2（下游门禁有界修复）**：沙箱预运行报错至多修复 2 次、异构教学审稿打回至多修复 1 次；
     - **Level 3（分级降级交付 vs. 诚实硬失败）**：
       - **优先交付可迭代草稿（不丢弃安全产物）**：只要内容安全红线通过，若教学审核未过、独立裁判超时/异常（`unknown`）或调用预算触顶但已有通过沙箱的 HTML，仍落盘新版本，标 `delivery_grade = "draft_needs_review"` 并附 `review_warnings` / `review_notes`；若动态 HTML 沙箱修复 2 次仍未稳定，则保留结构化步骤与核验摘要发布为 `delivery_grade = "fallback_only"` + `review_warnings = ("html_sandbox_failed",)`，供教师直接预览并一键继续修复；
       - **仅不可恢复时落终态失败**：仅当触碰 `output_safety_blocked` 或模型完全未产出任何可渲染草稿/静态骨架时，才经 `FailArtifactProduction` 落闭集 `ProductionFailureReason`（绝不永久卡死 `drafting`），向端侧交付明确人话原因及恢复入口；修订硬失败保留当前 `ready` 版本并以非阻塞提示条告知。
     ProblemSolving 内部核验继续受自身 Workflow 预算约束。配置升级与回读见[配置入口](../../duxue-server/agent_specs/README.md#mathstage-课件工作流)。
   - **学科标准符号固化、方式 A 渐进披露与复杂度分级路由**：
     1. **公式与化学式标准化**：离线 `katex` 注入一并加载 `mhchem` 扩展，数学分数/根号/向量/关系符号及化学方程式、离子与反应条件一律走 LaTeX，禁止手拼 HTML/SVG；
     2. **确定性学科视觉原语库（`runtime_libs` 按需离线注入）**：沿用 `assemble_sandbox_html` 离线注入机制，先期落地 **`arith`** 算术竖式原语包（`window.MathStageArith`：`longDivision` 固化标准长除号 `厂` 与等宽数位列并内置确定性商/乘积/余数/落位计算、`verticalMul`、`verticalAddSub`、`numberLine`、`fractionBar`，零硬编码且支持教师现场修改数字）；后续按同样契约平滑扩展 `geom`、`physics`、`chem`；
     3. **方式 A 渐进披露（跨学科多选、严禁关键词正则）**：`prepare` 阶段通过轻量单元 `courseware.plan` 读取极简原语能力目录，由模型语义输出 `recommended_primitives[]`（可为空或跨学科多选叠加）与 `complexity`（`standard | complex`）；仅将命中原语的精简 API 用法卡片注入生成上下文，未命中时仍保留原生 SVG/Canvas 自由绘制能力；
     4. **复杂度分级路由（Admin 托管主备双槽）**：`complexity == "standard"`（常规演示或命中内置原语且非 3D）走快路径 `author_fast`（`courseware.author-fast`，**主 `deepseek-v4.1-flash`、备选 `qwen3.8-flash`**）；`complexity == "complex"` 走强路径 `author`（`courseware.author`，主 `deepseek-v4-pro`、备选 `glm-5.2-fast-preview`）；两路均强制经过 `sandbox` 与 `review` 双门禁，不可跳过。
   - **发布前强制预运行（`media.script_sandbox_prerun`）**：
     1. 静态安全扫描：禁止外链 `<script src="http...">`、`fetch`/`XMLHttpRequest`/`WebSocket`、`window.parent`/`top`、`document.cookie`/`localStorage` 等越界调用；
     2. 无凭证禁网 Headless Chromium 预运行：受 OS 墙钟与内存预算约束，实际加载渲染 HTML，监听 `pageerror` / `console.error` 并校验非空可见 DOM（防白屏）；出错时携具体报错行触发最多 1–2 次有界自动修复，通过后自动截取首屏图作缩略图与降级图，仍失败则仅发布静态降级；
   - **局部修订走精确 Patch（防丢步骤）**：对话式局部修订（如“把进位标红”“放慢第 2 步动画”）必须基于当前版本的 `block_id` 或精确文本/HTML diff patch 局部替换，保留未改动步骤与内容，修订后重新过沙箱预检并发布新版本（保留旧版支持毫秒级 Undo/Redo），严禁全量覆写导致已有步骤丢失。
     每条文本补丁必须唯一命中；任一补丁未命中或歧义时整组回滚并明确失败，不静默改用返回的全文。没有有效修改不能发布为修订成功。
   - **最终候选审核与草稿诚实标注**：初稿最多进行一次教学审稿修复，修复后重新预运行并再次独立审核；审核通过则标 `delivery_grade = "verified"`，拒绝、裁判异常（`unknown`）或预算触顶但内容安全通过时**不丢弃草稿、但禁止标 `verified`**，改为以 `delivery_grade = "draft_needs_review"` + 审校提示落盘版本。用户修订也审核实际完整 HTML，不因生成模型声称 `is_visual_only` 而跳过。需要重新求解时，将实际候选 HTML/步骤与原题、修订要求一起交给核验端，再对照目标基线审核最终候选。低置信基线即使教学审核通过也保留 `verification_status = "low_confidence"`，Web 在容器外显示“待人工复核”。
     独立 Judge 接收完整候选和固定 1024×1440 视口的沙箱截图；修订时额外接收原 HTML 与用户修改要求，核对未授权内容是否被删改。截图仅代表所采样初始视口，不能据此宣称所有动态状态正确。低置信基线即使教学审核通过也保留 `low_confidence`，Web 在容器外显示“待人工复核”。
   - **沙箱墙钟与回收**：UDS 容器和本地开发共用独立进程看门狗。调用使用一个整体截止时间覆盖等待、浏览器启动、脚本执行与截图（请求运行预算加至多 2 秒启动余量，仍受调用者更短期限限制）；超时强杀整组执行进程，下一请求重新创建浏览器。生产禁网、文件系统与内存限制由独立容器负责，本地进程看门狗不能代替这些 OS 隔离。
3. **双端统一隔离容器与宿主恢复**：
   - **Guardian Web（Next.js）**：使用 `<iframe sandbox="allow-scripts" srcDoc={html} />`（**严禁加 `allow-same-origin`**），配合严格 CSP（`default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:`）彻底隔离主站 Cookie/DOM 与外网访问，同源支持工作区嵌入与全屏授课；
     注入的 Bridge 每秒发送心跳；宿主独立监测 10 秒启动期限与 7 秒心跳期限，后台标签暂停超时判断，回到前台重置期限。仅接受当前 iframe 窗口的舞台状态消息，异常时卸载 iframe 并展示降级内容，重试创建新 iframe。课件提问统一由主对话处理，旧课件渲染时隐藏预填问题入口，原版本快照继续保留。宿主计时依赖浏览器宿主线程仍可调度；浏览器整体卡死的恢复不能据此视为已验证。
   - **读学 App（Flutter）**：使用 `webview_flutter` 离线加载同一份 HTML 字符串（禁外网、禁敏感原生 JSBridge），双端零重复开发特定学科组件；首帧截止时间、心跳与内容进程异常由宿主外部计时兜底，死循环/崩溃时切换静态降级并销毁重建容器；
   - **Ward 角色约束**：学生端作业上下文触发原理互动演示时共用同一容器，但仍受答案保护约束（仅演示原理结构，禁止将待求原题的最终答案算出来展示）。
4. **后续演进（同源复用）**：P1 叠加逐 Beat TTS 音轨时间轴；P2 服务端 Headless Chromium 按同一渲染产物采样导出 MP4。

当前 Flutter 预置 `geometry_2d` painter 仅绘制固定三角形、Web 端 `CountDiagram` 仅支持极简水平计数原语，均无法承载任意数理动态演示。在沙箱自包含 HTML 链路（`math_stage_script` + `media.script_sandbox_prerun`）落地前，未严格匹配预置组件 Schema 的场景统一走静态图文降级，不得静默展示无关图形。

---

## 七、多模态教育材料扩充架构（目标演进）

> 确立于 2026-12-01。目标：在不破坏既有 `EduArtifact` 版本链、局部 Patch 与 Undo/Redo 模型的前提下，系统性支持 K12 场景下的 **架构图/结构图、图片、PDF、PPT、音频、微课视频** 的生成、局部编辑与导出。编排路由（三层漏斗）与正交原子 Tool 归属见 [Conversation Domain §3.3](domain-conversation.md)。

### 7.1 核心架构原则：结构化中间表示（IR）+ 分层缓存复用 + 确定性编译导出

- **模型只操作结构化 IR，不直接盲写二进制文件**：所有可编辑对象统一落盘为 `EduArtifact` 的 `ArtifactVersion` + `ArtifactBlock`（带稳定 `block_id` 与 `content_hash`）；`.pptx`、`.pdf`、导出 `.mp4` 本质上是 `EduArtifact` 的**确定性编译输出视图**，而非独立于版本链之外的一次性文件。
- **区分上游生成素材与下游派生结果（可验证的局部复用）**：不承诺“局部修改零重做 / 未改 Block 100% 复用”（改一句配音会影响后续字幕时间轴，改一页讲义会影响后续分页，换字体会影响多个未改文本块）。聚合与导出管线分别记录**内容版本、上游生成素材引用、下游导出物**；缓存键必须同时纳入**块内容哈希 + 依赖素材 + 模板/字体 + 渲染器版本**：
  - **未受影响的上游生成素材可缓存复用**（如未改分镜的生图、未改句子的 TTS 音频）；
  - **受影响的下游派生结果必须重新计算与封装**（如重算字幕时间轴、重新分页排版 PDF、FFmpeg 重新封装 MP4）。
- **PDF 为通用导出动作**：不设单独的 PDF Skill 或模型生成路径，所有文档/课件/图解产物均通过统一编译管线确定性导出 PDF；幻灯片编译导出器同时服务无核验需求的通用 PPT（如家长会）与带核验证据的学科 PPT（如含自验变式题的复习课件）。

### 7.2 七类 K12 教育材料能力映射（IR / 生成 / 局部编辑 / 导出）

| 材料类型 | 结构化 IR（存入 `ArtifactBlock`） | 生成方案 | 局部编辑方案（`ArtifactPatch`） | 确定性导出 / 交付形态 |
| :--- | :--- | :--- | :--- | :--- |
| **架构图 / 结构图 / 思维导图 / 流程图** | `diagram` 块：声明式 DSL（Mermaid / Graphviz / 分层 SVG JSON） | 模型生成结构化图定义 → `diagram.render_and_verify` 渲染并校验语法（报错自动回环修复） | 修改 DSL 节点/连线/分组，重渲染受影响图形 | Web/App 内嵌矢量缩放画布 + 导出 SVG / 高清 PNG |
| **创作朗读音频** | Guardian Web 的 `creative_work` 通过 `audio_asset` 保存音频标题、说明和 `asset_key`，MP3 存在私有对象存储 | `edu.creative_studio` 先定稿，再按用户的朗读、演讲或节奏要求调用 `media.generate_audio`。合成失败仍交付文字并提示 | 与朗读无关的改动沿用原块和资产，文稿或演绎要求变更时重配；同一块的历次配音随版本读取 | 对话与舞台共用按产物版本授权的播放地址，舞台可下载 MP3；打印及导出保留标题和说明 |
| **检索实拍照片** | `photo` 块保存受控 JPEG 资产、图注、来源页与来源标题 | 在成人创作或修订中按需检索，同轮 `photo_ref` 仅用于取图。以实际像素、来源和合并后的交付预览核验，通过后保存 | 沿用目标 `block_id`；仅改图注可沿用照片。换图由模型指定旧视觉块，程序保持 ID 和位置；作者和审核均区分已显示图与待生成占位。局部替换保留未涉及的块；可复用本版已有且可显示的来源照片。目标不清则询问。画面不符尝试下一张，来源不足可改查一次，图注或位置使用同一照片修复并重新验收。候选耗尽返回 `delivery_status=not_completed`，保留原版本；在来源对话内发起的修订以同一命令回执记录说明 | Web 预览及 PDF / PNG |
| **图片 / 教学插画 / 信息图** | `illustration` 块（prompt、风格约束、OSS `asset_id`） | 调用 `media.generate_image` 生成并落 OSS | 调用 `media.edit_image` 基于 `asset_id` 局部重绘，或单独替换目标图块 | PNG / WebP（独立交付或嵌入教案/PPT/绘本） |
| **PDF（讲义 / 试卷 / 错题本 / 诊断单）** | 复用 `lesson_pack`、`grading_report`、`creative_work` 既有 Block | 复用文档内容 + 统一 HTML/CSS Paged Media 模板（含离线 KaTeX 公式与矢量 SVG） | 编辑对应 `ArtifactBlock`，复用未变上游素材并重新分页排版 | `artifact.compile_export(format="pdf")`（Playwright / WeasyPrint 确定性渲染） |
| **PPT（教学课件演示稿）** | `slide_deck`（`slides[]`：模板 ID、标题/要点、配图/图表引用、演讲备注） | 模型生成结构化分页大纲与每页内容，按需调生图/图表 Tool 填充素材；涉及题目时须附带 `VerificationBaseline` | 按 `slide_id` 增删改单页文案、版式或配图；复用未变配图素材并重新编译 `.pptx` | `artifact.compile_export(format="pptx")`（`python-pptx` / `PptxGenJS` 编译 `.pptx` + PDF 预览） |
| **音频（英语听力 / 课文朗读 / 讲题配音）** | `audio_track` 块（分句文本、音色、语速、停顿、分段音频 OSS 引用与时长） | 调用 `media.synthesize_speech` 分句 TTS 合成 | 仅对改动句子重新调用 TTS，重算后续时间轴并用 FFmpeg 重新拼接 | MP3 / WAV + 带时间戳字幕（LRC / SRT） |
| **微课视频（讲解视频 / 绘本动画）** | `storyboard` 块（分镜序列：画面源[PPT 页 / `MathStage` 采样 / 插画 / 短视频片段] + 配音 + 字幕 + 时长） | 主路线：画面 + TTS 配音 + 字幕经 FFmpeg 确定性合成；辅路线：按需调 `media.generate_video_clip` 生成短视觉片段 | 改第 N 幕文案/配音/画面，复用未变分镜的上游图/音素材，重算时间轴并重新封装视频 | `artifact.compile_export(format="mp4")`（720p/1080p MP4 存 OSS） |
| **数理动态交互课件（既有基线）** | `MathStage` Scene / 自包含 HTML | 沿用 [§六](#六端侧交互渲染底座离线-web-数理舞台duxue-mathstage-runtime) 既有 4 级自愈漏斗 | 沿用精确文本/HTML Patch 与沙箱预检 | 离线隔离 HTML + 后续支持逐 Beat 配音与采样导出 MP4 |

### 7.3 交付验收、异步复用与分阶段演进

1. **面向用户的四类交付验收与独立真值依据（Oracle）**：
   图能渲染、页面无白屏、文件能打开仅证明技术可用，不能证明交付了用户预期目标。交付验收必须为每类关键条件明确**独立于生成模型与 Planner 转述摘要的裁判依据（Oracle）**以及**用户实际可观察的结果**，杜绝“左手查右手”的循环论证：
   | 校验类别 | 独立裁判依据（Oracle） | 实际观察对象与验法 | 触发范围 |
   | :--- | :--- | :--- | :--- |
   | **1. 安全与角色合规** | 代码级 `RolePolicy`、静态安全扫描规则、作业保护/防代写红线 | 程序规则 + 独立安全 Gate（`ward.anti_ghostwriting`、`tutoring.answer_protection` 等） | 每次交付必过 |
   | **2. 技术可用与交互行为** | Schema、DSL 语法、文件格式规范、关键交互契约 | **纯程序验**：文件可正常解析打开、Headless 浏览器无报错/非白屏、音视频时长对齐；交互项（如“应用新数字”）须真实输入并点击后断言界面 DOM/算式随之更新 | 每次产物产出/导出必过 |
   | **3. 客观真值（事实/算术）** | **外部确定性引擎或权威源**：数理/批改/出题/交互新数字以 `math.compute` / `ProblemSolving` 算出的标准值为真值；外部事实以 `web.search` 原始片段为依据；缺乏权威源或无法渲染标准形态的内容（如标准曲谱）须诚实声明能力边界，禁止默写硬凑 | 程序比对确定性结果（例如“应用新数字”不仅断言界面数字变化，还断言新结果等于确定性算子真值）；事实溯源核对 | 凡涉及计算、客观题、事实陈述、交互更新算式时必过 |
   | **4. 需求契合与教学质量** | **用户原始消息 + 原始对话历史中实际选定的对象/原附件**（严禁仅对照 Planner 摘要）+ 核验基线 | **独立 Judge 验**：对照用户最终实际可打开的产物内容（渲染截图/谱面/正文），校验目标对象（如继承刚选定的曲目）、预期形态、局部修订未误删改及适龄教学表达；若仅能降级提供文字说明，诚实标注并如实报告 | 产物发布与局部修订必过 |

   - **交付验收不造白卷（完备性缺失不阻断整份交付 + 具体错误修具体地方）**：
     - **硬红线才阻断（422 / `failed`）**：仅限第 1 类（内容安全、角色越权、无法确定性脱敏的受保护答案泄露）、完全空交付（`empty_delivery`）以及科学原理错误（`scientific_status == "failed"`）。
     - **完备性缺失绝不阻断整份草稿交付**：题量不足（`question_count_mismatch`）、缺少内嵌互动舞台（`missing_required_interaction`）、局部素材失败（`partial_media_dropped`）或裁判暂不可用时，先执行零模型确定性修复（如 `strip_protected_fields` 剥离受保护答案字段），再在内容安全通过前提下以 `delivery_grade = "draft_needs_review"` + `review_warnings` + 结构化 `repair_actions` 照常交付草稿，禁止直接抛 422 丢弃已完成部分。
     - **具体错误修具体地方**：文档侧由 `plan_doc_repairs()` 将每类缺口映射到最窄局部动作（`strip_protected_fields` / `append_missing_questions` / `attach_stage_ref` / `replace_block`），互动舞台侧由 `repair_scope` 分流至 `local_patch` / `rewrite_logic` / `regenerate`，严禁因局部缺失触发整篇重写。
2. **从首期起统一复用现有 Celery 与既有三层幂等/CAS 分工（不按时间阈值硬分流）**：
   - 从 **Phase 1 第一项耗时不稳定的能力（如外部生图）** 起，即统一复用既有 Celery 异步执行通道（首期无需按格式各自建队列，避免 `<15s / >30s` 阈值割裂与同类导出跨阈值抖动）；短窗口内完成可当场返回，未完成则通过 SSE 推送进度并支持刷新后按产物状态重查。
   - **严格沿用 [§3.1](#31-state-change-trigger-matrix) 与 [§5.4](#54-async-delivery-and-queries) 既有的三层分工，禁止将易变的 `state_revision` 掺入幂等键**：
     1. **用户命令幂等**：创建用 `owner_id + command_id`、修订用 `artifact_id + command_id`，重复提交直接返回原回执、不重复启动生图或导出；
     2. **Worker 重投去重**：沿用 `artifact_id + revision_id`（及独立导出任务 ID）识别同一任务，重投不重复发布或重复计费；
     3. **写回并发保护（CAS）**：发布时使用**创建任务时冻结的 `base_version_no + state_revision`** 做 CAS 校验。
   - **两条必验验收条件**：① 同一 Worker 任务重投不会重复发布或重复生成；② 用户撤销（Undo）或发起新修订后，迟到的旧任务结果因 CAS 不匹配被拒，绝不覆盖当前版本。
3. **分阶段落地路线**：
   - **Phase 1（图表 + 生图 + PDF 导出 + 复用既有 Celery 异步底座）**：打通成人端 `edu.creative_studio` 与 `creative_work` 渲染；接入 `diagram.render_and_verify`、`media.generate_image`（走既有 Celery 与三层幂等/CAS 分工）与 `HTML → PDF` 导出，补齐四类交付验收与能力降级诚实报告；
   - **Phase 2（PPT + 音频 + 多格式附件解析）**：落地 `slide_deck` IR 与 `.pptx` 编译导出（同时支持无核验通用 PPT 与带 `VerificationBaseline` 学科 PPT）、`media.synthesize_speech`（分句 TTS + 时间轴重算 + FFmpeg 拼接）及 `media.parse_attachment`（支持上传 PDF/PPTX/DOCX/音频二次编辑）；
   - **Phase 3（微课分镜视频 + 局部修图）**：落地 `storyboard` IR 与 FFmpeg 合成管线、`media.edit_image` 与按需短片生成 `media.generate_video_clip`。

---

## 八、验收场景（Acceptance Scenarios）

```gherkin
Given 一页手写作业中第 3 题涂改模糊，确定性核验置信度为 low
When Teacher 或 Guardian 发起批改诊断生成 grading_report
Then 第 3 题标为 needs_manual_review=true，整版 verification_status 为 partial_needs_review，绝不标为 verified

Given Teacher 请求生成 3 道二次函数变式巩固题（lesson_pack）
When 其中第 2 题未通过 ProblemSolving 自解自验
Then PublishArtifactVersion 拒绝将该题标为 verified，触发有界重生成或降级标注

Given 产物处于 ready 且当前为 v2，用户基于 v2 发起局部修订“把第 3 步拆细”
When 用户在修订未完成时点击 Undo 回到 v1
Then Undo 零模型调用毫秒级回到 v1 并立即废弃在途修订，迟到任务提交时因 state_revision 不匹配被拒（409），不破坏版本链

Given Ward 尝试请求创建 grading_report 或 lesson_pack
When 命令进入 ArtifactInvariantPolicy 校验
Then 请求被 403 拒绝，不创建任何聚合或版本

Given Ward 保存一篇自由共创故事绘本（creative_work）
When SaveEduArtifact 事务提交
Then 产物进入 Ward「我的作品」，并通过 Outbox 发布 CreationFootprintRecorded.v1
And Evaluation 投影至晚间「好奇心与创作足迹」，Memory 仅写入 Interest Signal，绝不修改学业掌握度

Given 既有已保存的 MentorCourseware 课件完成平滑迁移
When Guardian 重启 App 打开「我的资源库」
Then 原有 courseware_id、完整版本链、Undo/Redo 与 MathStage 3D 演示 100% 兼容可读

Given Teacher 请求生成通用“两位数除以一位数竖式演示”互动课件（无具体计算题答案）
When courseware.author 首次输出因 24K 上限触发 length_truncated
Then Process Manager 复用已挂接的 VerificationBaseline 自动触发至多 1 次 compact_mode 精简重生成
And 若精简重生成仍失败，FailArtifactProduction 落闭集 failure_reason=output_length_truncated、degraded_text=null
And Web 端展示明确的超长截断原因与「精简版重试 / 修改要求 / 先生成文字讲义」操作，绝不提示“已保留可用内容”或把需求复述标为“核验摘要”

Given 互动课件已处于 ready（v1），Teacher 发起局部修订“把进位标红”
When 修订阶段因模型超时或追踪初始化异常失败
Then FailArtifactProduction 仅释放 active_revision_id 并保留 v1 为当前 ready 版本
And Web 端保持 v1 画布正常可交互，仅在顶部以非阻塞提示条说明本次修订未完成原因并提供「重试本次修改」

Given Teacher 请求生成“两位数除以一位数的竖式计算规则”互动课件
When prepare 阶段的 courseware.plan 依据原语能力目录输出 recommended_primitives=["arith"]、complexity="standard"
Then 工作流路由至快路径 author_fast（主 deepseek-v4.1-flash / 备选 qwen3.8-flash）并仅注入 arith 原语 API 卡片
And 生成的 HTML 声明 runtime_libs=["arith"] 并调用 MathStageArith.longDivision 渲染标准“厂”除号与确定性分步计算，经 sandbox 与 review 双门禁通过后发布
```

### 成人创作的本地验收

成人创作版本以稳定块 ID 应用替换和显式删除。未触及的块保留原样，审批依据绑定到本轮请求、标题和候选内容。交付审核读取原图、原请求与实际渲染预览；审核提取的算术表达式和显示值交给算术引擎比对。插画异步生成后再核验实际成图，媒体未完成的版本不能导出。Worker 在调用供应商前提交领取记录；未收到回执的任务标记为失败，避免不确定状态下重复计费。需要新的创作与审核组件时，由 Admin 草稿升级并编译校验后发布，历史快照沿用已配置模型。

插画进度通过资源所属账号的 SSE 连接推送。完成、失败或版本变化后，工作台重新读取当前产物；断线时也会重新查询并恢复订阅。

浏览器回归使用隔离的本地 HTTP 端口和测试账号。先在 `duxue-web` 按仓库 Node 版本执行 `npm run build`，然后在保持同一 Node 版本的终端中进入 `duxue-server`，执行 `CREATIVE_WEB_E2E=1 .venv/bin/pytest -q tests/contract/api/test_adult_creative_delivery.py`。
