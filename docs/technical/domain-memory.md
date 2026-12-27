# 读学系统 — Memory & Understanding Domain 设计

> 状态：目标设计（v3.0 · 2026-12-27 · 已清理退场的 `Planning` 与 `SelfReview` 遗留设计，与公共 `Curriculum` 域解耦，采用「Evidence Ledger + Learner State/History + Knowledge Wiki」四层架构）
> 归属域：`Memory & Understanding`（Core Domain）
> 关联：[DDD 系统级 Overview](ddd-overview.md) · [Curriculum 公共课标图谱](domain-curriculum.md) · [Conversation 与编排](domain-conversation.md) · [Tutoring Domain](domain-tutoring.md) · [ArtifactWorkspace Domain](domain-artifact-workspace.md) · [Evaluation Domain](domain-evaluation.md) · [服务端物理 Schema](design-server.md) · [记忆 PRD](../product/prd-memory.md)

---

## 一、边界、上下游与统一语言

### 1.1 职责与非目标

**职责**：`Memory & Understanding` 的最终目标是建立一个**持续演化、有客观证据支撑、能够指导下一次教学与学情诊断的个体理解模型（Learner Model）**。它消费上游业务域在本地事务中确认的客观事实与创作足迹，将其沉淀为不可变证据账本、结构化学习目标状态与演化历史、跨目标认知/教学主张，并编译为按学科和主题组织的 Knowledge Wiki，经受权只读门面（`MemoryFacade`）服务伴学启发、晚间汇报与成人受权教研。

**非目标**：
- **不拥有公共课程知识体系**：学科分类、Learning Objective 定义、先修 DAG 与教材映射归属独立的 [Curriculum Domain](domain-curriculum.md)，本域仅按 `objective_id + curriculum_version` 引用；
- **不拥有运行态工作记忆（Working Memory）**：单次对话窗口、当前活跃题推理态、图片引用与 `AgentRun` 运行态归属 `Conversation` / `Tutoring` 运行时；
- **不直接消费原始聊天逐字稿或模型猜测**：原始消息、模型候选、安全拒绝与内部 Trace 都不是 Memory；模型无权直接写回事实账本或覆盖长期状态；
- **不替算法违背“零前置负担”**：严禁为消除样本偏差而向学生强加定期考卷或打卡任务；系统诚实呈现已观察覆盖率与未观察盲区；
- **不存人格/临床标签，不反向修改上游业务状态**；成人工作台关联学生时严格只读，零隐式写回。

### 1.2 上下游与集成方式

```mermaid
flowchart LR
    CU[Curriculum / Supporting] -->|Published Language 只读 Query| MU[Memory & Understanding / Core]
    TU[Tutoring / Core] -->|LearningFactRecorded.v1| MU
    DI[Device & Ingestion / Supporting] -->|既有采集 LearningFactRecorded.v1| MU
    BA[Behavior Analysis / Supporting] -->|客观行为事实| MU
    AW[ArtifactWorkspace / Core] -->|CreationFootprintRecorded.v1| MU
    MU -->|MemoryBundle / Wiki / 诊断假设 只读 ACL| TU
    MU -->|MemoryBundle 只读 ACL| EV[Evaluation / Core]
    MU -->|显式受权只读 ACL（零写回）| CV[Conversation / 成人工作台]
```

*全系统 Domain Inventory、Domain Map 与跨域契约目录唯一维护于 [ddd-overview.md](ddd-overview.md)。*

### 1.3 四条不可违反的核心红线

1. **双通道证据分离**：严格区分**独立能力证据**（首次独立尝试、独立解释、独立变式、延迟复测）与**教学干预证据**（提示次数、提示类型、纠错反应、有效类比）。AI 代劳的推理绝不计入学生独立表现，求助行为也不直接作为负向扣分惩罚。
2. **四正交域物理隔离**：记忆主体（`owner_id + owner_type`，当前主建 `ward`，预留独立的 `educator` 工作台偏好空间）内部严格分 4 个域：
   - `academic`：客观学业认知（仅接受核验后的教学/解题事实）；
   - `behavior`：客观桌面行为与专注节律（来自读学 Eye / Sprint）；
   - `interest`：好奇心提问与自由创作足迹（**物理禁止污染 `academic`**）；
   - `preference`：显式交互偏好（如口语纠正时机，不能充当能力证据）。
3. **直面样本选择偏差（Selection Bias）与核验诚实**：学生主动求助的答疑样本天然集中在难题上，不能单独代表整科真实水平。系统必须把**覆盖率（Coverage）**、**未观察（Unobserved）**和**证据充分度（Confidence）**与掌握表现并行呈现；长期未观察优先降低当前判断新鲜度（`retention: unverified`），不直接断言“已遗忘”。
4. **成人受权只读与主体隔离**：成人（Guardian / Teacher / Coach）访问学生记忆必须实时校验 `guardian_ward_relations` 绑定关系，解绑立即失效；成人试用、批改或备课绝不隐式写入该生记忆。

### 1.4 统一语言（Ubiquitous Language）

| 术语 | 本域定义 | DDD 归属 |
|---|---|---|
| **LearningEvidence** | 不可变、来源幂等的客观学习事实账本（物理表 `learning_events`） | Aggregate Root（L1） |
| **WardObjectiveState** | 学生在单个公共 `Learning Objective` 上的结构化认知状态与历史轨迹 | Aggregate Root（L2） |
| **WardClaim** | 跨目标或非课标维度的有证据理解主张（错因、有效教法、行为节律、稳定兴趣、显式偏好） | Aggregate Root（L2） |
| **Knowledge Wiki** | 从 L1 + L2 编译生成的 Markdown 活文档树（`INDEX.md` / 学科总览 / 目标页 / Playbook） | CQRS 编译读模型（L3） |
| **MemoryFacade** | 唯一对外受权只读门面，负责 ACL、导航式 Wiki 读取、诊断假设与预算裁剪 | Application Query / ACL（L4） |

---

## 二、领域模型（Domain Model）

Memory 内部按 **L1 事实账本 → L2 结构化状态与演化历史 → L3 Knowledge Wiki 读模型 → L4 受权查询与诊断** 组织。其中 **L1、L2 属于写侧 Domain 层**，**L3、L4 属于 CQRS 读侧**，全部留在 `Memory & Understanding` 单一 Domain 内，不拆分多余子域。

### 2.1 Aggregate Map

- 图源：本节 Mermaid。
- 写聚合数量：**3 个 Aggregate Roots**（`LearningEvidence`、`WardObjectiveState`、`WardClaim`）。
- 跨聚合一律按 ID 引用；L3 `Knowledge Wiki` 是可从 L1 + L2 完整重算的编译读模型，绝不能作为写侧权威反向改写 L1 或 L2。

```mermaid
flowchart LR
    LE["LearningEvidence<br/>(Aggregate Root · L1 不可变账本)"]
    WOS["WardObjectiveState<br/>(Aggregate Root · L2 目标状态与历史)"]
    WC["WardClaim<br/>(Aggregate Root · L2 错因/教法/行为/兴趣/偏好)"]
    WIKI[("Knowledge Wiki Pages & Revisions<br/>(CQRS 编译读模型 · L3)")]
    FAC["MemoryFacade / DiagnoseSubject<br/>(Authorized Query · L4)"]

    LE -->|ID 引用 · 独立能力通道| WOS
    LE -->|ID 引用 · 干预/行为/兴趣/偏好通道| WC
    WOS -->|状态变更触发 dirty| WIKI
    WC -->|主张变更触发 dirty| WIKI
    LE -.->|证据 ID 溯源校验| WIKI
    WOS & WC & WIKI --> FAC
```

### 2.2 Aggregate Root Summary

本域共拥有 **3 个 Aggregate Roots**：

| Aggregate Root | 一致性边界 | 业务职责 |
|---|---|---|
| `LearningEvidence` | 单条不可变客观事实记录；原子保证来源四元组唯一、主体/域合法及受控 `evidence_refs` | 唯一外部事实入账入口（Append-Only）；明确区分独立能力观测与教学干预过程，严禁更新或覆写历史事实 |
| `WardObjectiveState` | 单个 `(ward_id, objective_id)` 的当前多维状态 + 对应的 `StateHistoryEntry` 演化历史追加 | 基于归属该目标的独立能力证据更新客观计数、掌握阶梯、证据充分度与最近核验时间；每次有意义的状态跃迁原子追加双时间轴演化记录，守卫“未观察不伪装掌握、单次作答不宣称稳定”不变量 |
| `WardClaim` | 单个 `(owner_id, domain, claim_type, claim_key)` 的理解主张及其 `ClaimEvidenceLink`（支持/反证） | 管理典型错误认知（`misconception`）、有效教学干预（`intervention_playbook`）、专注行为节律（`behavior_rhythm`）、稳定兴趣主题（`interest_topic`）与显式偏好（`explicit_preference`）；守卫域隔离（`interest` 不可引用或写入 `academic`）、反证即时降级为 `challenged` 与版本化偏好撤回 |

### 2.3 Entity Inventory（域内共享）

| Object | Kind | Identity | 行为与不变量职责 |
|---|---|---|---|
| `StateHistoryEntry` | Entity（归属 `WardObjectiveState`） | `history_id` | 记录状态跃迁的 `previous_tier → current_tier`、`effective_at`（实际发生时间）与 `recorded_at`（系统评估时间）、`supporting_evidence_ids`、`counter_evidence_ids`、`assessment_version` 与 `curriculum_version`；用于可靠回答跨月成长曲线并区分“学生进步”与“评估版本变更” |
| `ClaimEvidenceLink` | Entity（归属 `WardClaim`） | `(claim_id, learning_event_id, role)` | 维护 `support / counterevidence / ward_confirmation` 三类角色与去重；`academic` 类 Claim 严禁挂载 `domain=interest` 证据 |
| `ObjectivePerformance` | Value Object | None | 记录分通道客观观测：`independent_success`、`independent_evaluated`、`with_hint_count`、`unresolved_count`、以及可选的 `explanation / transfer / retention` 观测计数；未评价的维度保持 `unobserved`，绝不计为失败 |
| `EvidenceCoverage` | Value Object | None | 记录 `distinct_days`、`distinct_tasks`、`last_verified_at`、`confidence(low\|medium\|high)` 与 `retention_status(fresh\|unverified)`；长期未观察只标 `unverified` 并记录间隔天数，不武断扣分 |
| `AssessmentPolicyRef` | Value Object | None | 显式记录评估算法与版本号（如 `v0-evidence-rule`、`bkt-v1`），保证历史重算可审计 |

### 2.4 Aggregate Internal UML

```mermaid
classDiagram
    class LearningEvidence {
        +evidence_id
        +owner_id
        +domain
        +event_type
        +source_four_tuple
        +occurred_at
        +channel
        +objective_ids
        +payload
    }
    class WardObjectiveState {
        +ward_id
        +objective_id
        +curriculum_version
        +mastery_tier
        +confidence
        +record_observation(evidence, policy)
        +recompute_from_evidence(evidences, policy)
    }
    class StateHistoryEntry {
        +history_id
        +effective_at
        +recorded_at
        +previous_tier
        +current_tier
        +assessment_version
        +supporting_evidence_ids
    }
    class ObjectivePerformance {
        +independent_success
        +independent_evaluated
        +with_hint_count
        +unresolved_count
        +understanding_obs
        +transfer_obs
    }
    class EvidenceCoverage {
        +distinct_days
        +distinct_tasks
        +last_verified_at
        +retention_status
    }
    class WardClaim {
        +owner_id
        +domain
        +claim_type
        +claim_key
        +status
        +statement
        +propose(evidence)
        +activate(policy)
        +challenge(counter_evidence)
        +expire(now)
    }
    class ClaimEvidenceLink {
        +learning_event_id
        +role
        +linked_at
    }
    WardObjectiveState "1" *-- "0..*" StateHistoryEntry
    WardObjectiveState *-- ObjectivePerformance
    WardObjectiveState *-- EvidenceCoverage
    WardClaim "1" *-- "1..*" ClaimEvidenceLink
    StateHistoryEntry --> LearningEvidence : ID reference
    ClaimEvidenceLink --> LearningEvidence : ID reference
```

### 2.5 Lifecycle State Diagram（`WardClaim` 状态机）

```mermaid
stateDiagram-v2
    [*] --> candidate : 受控客观证据入账
    candidate --> active : 满足版本化 Policy 门槛（独立会话/无未处理反证）
    candidate --> expired : 样本不足且超窗口
    active --> challenged : 孩子纠正或新反证到达
    challenged --> active : 经独立新证据重新评估通过
    active --> archived : 长期无复发且已有正向独立替代证据
    active --> expired : 超过有效留存窗口
    challenged --> expired : 复核窗口结束
    archived --> active : 再次出现同类客观证据
```

### 2.6 掌握度评估两步走策略（Domain Service：`ObjectiveAssessmentService`）

`ObjectiveAssessmentService` 是纯无状态 Domain Service，负责将归属某 `objective_id` 的独立能力证据转化为 `WardObjectiveState`。本域明确禁止三类不科学做法：**① 禁止把 `ProblemSolving` 的 `T0/T1/T2` AI 求解档位直接当作学生体感难度；② 禁止拍脑袋给提示行为设定任意加减分（如重提示直接扣分）；③ 禁止在无真实拟合数据时对外展示伪精确小数（如 87.2% 或 6.3/10 分）。**

展示层统一使用 **5 档客观掌握状态**，并强制同时附带 `evidence_confidence` 与 `last_verified_at`：

| `mastery_tier` | 展示名称 | 客观含义 |
|---|---|---|
| `unobserved` | 尚未观察 | 缺少有效独立能力证据 |
| `struggling` | 存在困难 | 多次观察到可定位的独立尝试失败或典型错因 |
| `guided` | 引导下完成 | 需提示推进，尚未形成稳定独立完成证据 |
| `independent` | 独立完成 | 跨多个独立日期在常规同类任务中表现出稳定独立完成 |
| `transferable` | 理解与迁移 | 除独立完成外，具备独立原理解释或变式/新情境迁移成功证据 |

*注：仅有单次独立成功等稀疏样本时，最高标为 `independent` 且强制 `confidence = low`（说明“已有初步证据，待更多独立样本验证”）。*

**算法演进采用务实两步走**：
- **第一期（冷启动 · `v0-evidence-rule`）**：不强行套用未经拟合的概率参数，采用 100% 透明的确定性证据统计（独立成功率、跨天数、未解决反证与可选的理解/迁移观察）映射 5 档状态，同时把所有原始双通道证据完整存入 `learning_events`。
- **第二期（数据校准 · 离线评测驱动）**：待积累足够规模的跨时间真实独立验证序列后，在独立 Memory 离线评测集上用时间切分回测对比 `历史基线 / Beta-Binomial / pyBKT / PFA / 遗忘扩展`，重点考核 **概率校准度（Calibration）** 与 **假掌握率（False Mastery Rate）**，只有离线指标显著胜出后才切换 `assessment_version` 并基于账本重算 `WardObjectiveState`。

---

## 三、Application Commands

### 3.1 State-change Trigger Matrix

| Trigger and source | Interface / entrypoint | Receiving Command | Aggregate / domain method | Local domain event | Outbox / query | Consistency, idempotency, failure |
|---|---|---|---|---|---|---|
| 上游发布 `LearningFactRecorded.v1` | Outbox Consumer Adapter | `IngestLearningFact` | 创建 `LearningEvidence`（来源四元组去重、ACL 与通道校验） | `LearningEvidenceRecorded` | 触发同域 `UpdateObjectiveState` / `UpsertClaim` | 本地事务；按四元组幂等；未知 schema 进 `dead`，基础设施错误指数退避重试 |
| `ArtifactWorkspace` 发布 `CreationFootprintRecorded.v1` | Outbox Consumer Adapter | `IngestInterestSignal` | 创建 `LearningEvidence(domain=interest)` + `WardClaim.propose()` | `InterestSignalRecorded` | 标记 `interest/*` Wiki 页为 `dirty`；**严禁触碰 `academic`** | 本地事务；按 `artifact_id + version_no` 幂等 |
| 含 `objective_ids` 的新学业证据入账或重放 | Local Worker / Command | `UpdateObjectiveState` | `ObjectiveAssessmentService.evaluate()` → `WardObjectiveState.record_observation()`（原子追加 `StateHistoryEntry`） | `ObjectiveStateChanged` | 标记对应目标页、所属学科 `_overview.md` 与 `INDEX.md` 为 `dirty` | 单 `(ward_id, objective_id)` 独立事务；按 `evidence_id` 幂等；`FOR UPDATE SKIP LOCKED` 防并发覆盖 |
| 学生显式修改交互偏好（如口语纠正时机） | FastAPI Endpoint (`PUT /v1/agent/feedback-preference`) | `RecordPreferenceChange` | 锁 `Ward` 行校验 `expected_version` → 追加 `LearningEvidence(domain=preference)` + 更新 `WardClaim` | `PreferenceChanged` | 同步刷新 `playbooks/explicit_preferences.md` | 强一致本地事务；重试幂等，版本冲突返回 409 |
| 学生明确纠正/否认某条理解主张 | 受权 API Adapter | `ChallengeClaim` | 追加 `claim.ward_challenged` 证据 → `WardClaim.challenge()` | `ClaimChallenged` | 立即标记关联 Wiki 页为 `dirty` 并同步降级展示 | 本地事务；校验归属与可见性，按 `(claim_id, evidence_id)` 去重 |
| Wiki 页面被标为 `dirty` | Async Worker | `CompileWikiPage` | 不修改 L1/L2；读取 L2 状态与关联证据 → 生成 Staged Markdown → 经确定性 **Wiki Lint Gate** → 原子写 `memory_wiki_pages` 与 `memory_wiki_revisions` | 无（CQRS 读侧更新） | 刷新对应页及父级 `_overview.md` / `INDEX.md` | 乐观锁 `version + 1`；Lint 失败保留上一有效版本并记告警，不破坏 L1/L2 |
| 每日低峰定时调度 | Celery Beat Scheduler | `RunDreamConsolidation` | 仅扫描 `dirty` 页与到期 Claim → 执行跨页 Lint 去重消歧、刷新 `retention_status` 与 `INDEX.md` | `ClaimExpired`（按需） | 批量增量收敛 Wiki，不盲目重读无变化学生的全部历史 | 按 `owner_id` 独立分片事务，可中断重入 |

### 3.2 核心异步因果链时序图（从答疑事实到 L2 状态与 L3 Wiki）

```mermaid
sequenceDiagram
    participant U as Tutoring / Upstream
    participant OB as Upstream Outbox
    participant CA as Memory Consumer Adapter
    participant ING as IngestLearningFact
    participant LE as LearningEvidence (L1)
    participant CU as CurriculumQueryPort
    participant UPD as UpdateObjectiveState
    participant WOS as WardObjectiveState (L2)
    participant WK as CompileWikiPage (Worker)
    participant LG as Deterministic Wiki Lint Gate
    participant WIKI as memory_wiki_pages & revisions (L3)

    U->>OB: 本地事务写入业务状态 + LearningFactRecorded.v1
    OB-->>CA: 异步投递（退避重试）
    CA->>ING: 校验 envelope/schema
    ING->>LE: 按来源四元组幂等写入不可变账本
    ING-->>WK: 提交后触发本地后续任务

    WK->>CU: GetNode / ResolveTopicAliases（核验有效 objective_id）
    WK->>UPD: UpdateObjectiveState(ward_id, objective_id, evidence_id)
    UPD->>WOS: 加载聚合 + record_observation() + 追加 StateHistoryEntry
    WOS-->>UPD: ObjectiveStateChanged（标目标页、学科页、INDEX 为 dirty）

    WK->>WK: 读取 L2 状态 + 关联 L1 证据，编译新 Markdown 草案
    WK->>LG: 确定性校验（evidence_id 真实性、同 owner、同 domain、禁词/结构）
    alt Lint 通过
        LG-->>WK: allow
        WK->>WIKI: 乐观锁提交新页 + 写入 unified diff revision
    else Lint 拒绝
        LG-->>WK: deny（记录观测告警，保留旧版 Wiki）
    end
```

| Participant | Canonical type | Owned responsibility |
|---|---|---|
| Tutoring / Upstream | Actor | 在自有事务中确认并发布稳定客观事实 |
| Upstream Outbox | Infrastructure | 可靠异步投递，不共享事务 |
| Memory Consumer Adapter | Interface | 协议与 Schema 校验，不解释业务规则 |
| IngestLearningFact / UpdateObjectiveState | Command | 鉴权、幂等、协调本地事务与聚合调用 |
| LearningEvidence / WardObjectiveState | Aggregate Root | 分别守卫账本不可变性与目标状态/演化历史不变量 |
| CurriculumQueryPort | Query（外部只读 Port） | 提供标准 `objective_id`、课标要求与重定向解析 |
| CompileWikiPage | Infrastructure → Command | 异步按 `dirty` 整页重编译 L3 Wiki 读模型 |
| Deterministic Wiki Lint Gate | Application Gate | 写前硬校验引用真实性与域隔离 |
| memory_wiki_pages & revisions | Query Store | 持久化当前 Wiki 树与版本 Diff |

---

## 四、Query Side / CQRS：Knowledge Wiki 与诊断假设流

### 4.1 L3 Knowledge Wiki 目录树与表达规范

Knowledge Wiki 是 `Memory & Understanding` 的**核心编译读模型**（逻辑上为每个 `owner_id` 维护一棵 Markdown 文件树，物理上以“1 页 = 1 行”存在 `memory_wiki_pages` 表中，唯一键 `(owner_id, path)`）：

```text
<owner_id>/
├── INDEX.md                              # 【总导航地图】全量目录 + 各学科一句话摘要 + 活跃重点（开场常驻，≤600 tokens）
├── academic/                             # 【客观学业 Wiki · 严禁引用 interest 证据】
│   ├── math/
│   │   ├── _overview.md                  # 数学学科总结（覆盖率分布 + 优先关注点 + 共性习惯 + 学科 Playbook + 子页索引）
│   │   ├── quadratic.complete_square.md  # Learning Objective 活文档
│   │   └── ...
│   ├── chinese/_overview.md
│   └── english/_overview.md
├── playbooks/                            # 【Work-Centric 跨学科教学法与显式偏好】
│   ├── tutoring_playbook.md              # 什么启发步长、类比与提示方式对该生最有效
│   └── explicit_preferences.md           # 显式偏好（如口语纠正时机）
├── behavior/                             # 【L0 读学 Eye 客观行为与专注节律】
│   └── focus_rhythm.md
└── interest/                             # 【好奇心与自由创作 Wiki · 与学业物理隔离】
    ├── _overview.md                      # 稳定兴趣图谱（可用于教学生活化类比）
    └── <interest_slug>.md
```

**页面格式规范（YAML Frontmatter + 结构化 Markdown 正文）**：
- **Frontmatter（由代码直接从 L2 写入，绝不由模型手写统计数字）**：`owner_id`、`domain`、`level(index|subject|concept|objective)`、`objective_id`、`curriculum_version`、`mastery_tier`、`confidence`、`last_verified_at`、`evidence_ids`、`version`；
- **Markdown 正文（由受限编译 Prompt 基于 L2 状态与证据生成，支持 `[[path]]` 双向链接与 `[ev_xxx]` 证据引用）**：聚焦 **当前理解、典型错因、有效教法（Teaching Playbook）、关联主题、演进摘要**。

### 4.2 导航式查询与学科诊断原语（`MemoryFacade`）

`MemoryFacade` 是唯一的对外受权 Query 边界，同时支持**对话热启动导航**、**按主题全量检索**与**学情诊断假设生成**：

| Query | 消费者 | 行为与新鲜度 |
|---|---|---|
| `ReadWikiIndex(actor, owner_id)` | `Conversation` / `Tutoring` | 1 次主键查询返回 `INDEX.md` 摘要（最终一致），用于对话开场零成本建立全局地图 |
| `OpenWikiPages(actor, owner_id, paths[], token_budget)` | `Tutoring` / 成人工作台 | Agent 按 `INDEX.md` 或页内 `[[links]]` 按需翻阅 1–3 个具体页面（如某知识点页 + `tutoring_playbook.md`），经角色裁切与预算控制返回 |
| `QueryTopicWithEvidence(actor, owner_id, topic_or_query, include_evidence=False)` | 成人工作台 / `Evaluation` | **按特定主题检索全部**：支持路径前缀匹配（如 `academic/math/`）或经 `Curriculum.ResolveTopicAliases` + 轻量检索定位相关页及其邻居链接；`include_evidence=True` 时沿 `evidence_ids` 与 `ward_objective_state_history` 拉取**无热窗限制**的完整历史演化与客观证据链 |
| `DiagnoseSubject(actor, ward_id, subject, grade=None, edition=None)` | 成人工作台 / `Tutoring` / `Evaluation` | **图谱 × 个人状态叠加诊断**：调用 `Curriculum.GetCurriculumSlice` 与 `ListPrerequisites`，结合 L2 `WardObjectiveState` 输出：① **目标覆盖率与未观察盲区**；② **优势表现区**；③ **薄弱项及其上游 `hard` 先修候选假设（Diagnostic Hypotheses）**；④ **配套有效 Playbook**。*严禁单凭 DAG 直接宣判根因；诊断假设交由 `Tutoring` 在自然答疑中通过最小微验证证实或证伪* |
| `ResolveContext(MemoryContextRequest)` | 既有 `ContextBuilder` / `Tutoring` | 向后兼容的最小受权 `MemoryBundle` 装配入口，逐步向 `INDEX.md` + `OpenWikiPages` 收敛 |

**受众裁切规则（在 `MemoryFacade` 代码级强制）**：
- **学生（Ward）**：注入 `playbooks/` 与当前问题相关的局部理解以调整启发步长，不向学生展示内部诊断评价文案或分数；
- **家长（Guardian）**：晚报与隐私页按 `academic / behavior / interest` 严格分口径只读展示，显式标注覆盖率与证据来源；
- **教师 / 伴学师（Teacher / Coach）**：绑定校验通过后只读开放 `INDEX.md`、`academic/`、`playbooks/` 与 `DiagnoseSubject`（并可按需扩展班级级结构化查询 L2 `ward_objective_states`），**零写入权限**。

---

## 五、Interface & Event Contracts

当前为模块化单体，以下接口为进程内 Python Port；外部 HTTP 仅开放经过明确授权的少量偏好/隐私端点，不向 App 直接暴露内部聚合或账本写接口。

### 5.1 LearningFactRecorded.v1：入站 Integration Event

该 Published Language 目录归属 [ddd-overview.md](ddd-overview.md)，本域为消费者。最小 envelope 包含：
- `schema_version`（`"LearningFactRecorded.v1"`）、`payload_schema_version`
- `ward_id`（目标扩展兼容 `owner_id + owner_type`）
- 来源四元组（全局消费幂等键）：`source_type`、`source_id`、`event_type`、`source_version`
- `occurred_at`、`source`（`ward | guardian | system | cam`）、`domain`（`academic | behavior | interest | preference`）
- `channel`（`independent_performance | intervention_process | behavior_observation | explicit_preference | ward_challenge`）
- `objective_ids`（可选，映射至 `Curriculum` 标准键；未命中允许为空或暂落待归一化队列，不阻塞入账）
- `confidence`、`scope`、`payload`、`evidence_refs`、`visibility`（`ward | guardian | system`）

**消费语义**：
- 重复来源四元组无副作用，不重复计权；同一来源对象按 `source_version` 有序处理，旧版晚到不覆盖新版；
- 未知 schema、主体不匹配或越权字段归为不可重试错误并进入死信对账，禁止猜测解析；
- 历史遗留的 `self_review.submitted` 与 `focus_kit.adopted` 仅按原有审计与删除规则保留，不触发任何 L2 状态或 L3 Wiki 更新。

### 5.2 CreationFootprintRecorded.v1：创作与兴趣信号

由 `ArtifactWorkspace` 在 Ward 主动保存或结算自由探索/创作作品时发布，幂等键为 `artifact_id + version_no`：
- 仅进入 `domain = interest` 账本，更新 `interest/` 下的 `WardClaim` 与 Wiki 页；
- **强不变量**：代码级阻断 `CreationFootprintRecorded.v1` 修改任何 `WardObjectiveState` 或 `academic/` 页面，且明确标明“作品中的 AI 协作内容不代表孩子独立学科作答”。

### 5.3 MemoryContextRequest → MemoryBundle 与诊断契约

```python
class SubjectDiagnosisView(BaseModel):
    ward_id: str
    subject: str
    curriculum_version: str
    observed_objectives: int
    total_objectives_in_scope: int          # 显式覆盖率，直面样本偏差
    tier_distribution: dict[str, int]       # 各 mastery_tier 数量分布
    strengths: list[dict]                   # 有充分证据的稳定优势
    needs_attention: list[dict]             # 薄弱目标（含错因与证据数）
    unobserved_sections: list[str]          # 诚实标注盲区
    diagnostic_hypotheses: list[dict]       # 结合 DAG 先修生成的候选假设 + 建议微验证方向
    effective_playbooks: list[str]          # 该学科已验证有效的教学方式
    freshness: Literal["current", "eventually_consistent", "empty"]
```

### 多来源事实与个性化使用（目标扩展）

**首个落地偏好**：学生在对话输入区选择“口语纠正偏好”。`GET /v1/agent/feedback-preference` 读取本人当前值与版本；`PUT` 提交 `expected_version` 及 `timing`，支持 `after_speaking`、`immediate` 或显式 `null` 撤回。服务端从当前学生凭据确定主体，锁定学生行后将 `memory.feedback_changed` 直接追加到 Memory 自有账本。重试同一次更改返回已有版本，过期且不一致的写入返回 409。始终读取最新版本，包括撤回记录。

仅在学生本人标记的口语练习中，`MemoryFacade` 向教学上下文提供纠正时机与当轮指令优先标志，普通问答、预测和观察不读取偏好。读取数据库失败时回滚查询保存点并使用空记忆，权限拒绝仍生效。此偏好落在 `domain = preference`，不进入能力画像或教学许可；没有音频级证据时不评价发音。

多来源证据沿用来源四元组幂等、版本化载荷与显式授权 Query，不按学科新建聚合：

| 上游依据 | 允许的用途 | 禁止推断 |
|---|---|---|
| Tutoring 确认的独立尝试、提示与核验范围 | 分别更新独立能力通道与教学干预 Playbook，保留是否获得提示 | 单次局部正确推断长期稳定掌握；重提示直接当作能力扣分 |
| 主动保存或修订的创作足迹 | 独立 `interest` 信号，用于举例类比与晚间创作足迹 | 作品中的 AI 内容属于孩子独立作答，或据此推算学科掌握度 |
| 经授权的 L0 读学 Eye 观察事实 | 补充 `behavior` 专注节律并标明观察覆盖范围 | 静止、离屏或停笔直接等同于理解、失败或分心 |
| 学生显式纠正（Challenge）与偏好变更 | 立即降级对应 `WardClaim` 或调节交互方式 | 偏好改变教学答案保护红线，或充当能力证据 |

---

## 六、Infrastructure Mapping

### 6.1 Ports and Adapters

| Port owned by Domain/Application | Concrete adapter | Protocol / dependency | 失败与弹性策略 |
|---|---|---|---|
| `LearningEvidenceRepository`、`WardObjectiveStateRepository`、`WardClaimRepository` | SQLAlchemy / PostgreSQL adapter | PostgreSQL 16 | 本地事务原子提交；失败回滚交由入口/Worker 退避重试 |
| `MemoryWikiStore`（Query / Read-Model Port） | SQLAlchemy / PostgreSQL（含全文/可选 `pgvector`） | PostgreSQL 16 | 读失败返回安全空视图 + `freshness="empty"`；写失败保留旧版 Wiki，不回写 L1/L2 |
| `CurriculumQueryPort` | 同进程只读适配器 | `Curriculum` 域只读库/版本缓存 | 归一化未命中允许暂落 `unmapped`，不阻断事实入账 |
| `WikiCompilerGateway` | 服务端模型网关（受限编译组件） | 经 Admin 配置槽位调用 | 仅后台异步调用；超时/失败保持 `dirty=true` 下次重试，不影响前台对话 |
| `IntegrationEventConsumer` | Transactional Outbox + Celery Worker | PostgreSQL + Redis/Celery | `FOR UPDATE SKIP LOCKED` 并发消费；可重试错误指数退避，非法负载进 `dead` 告警 |

### 6.2 Entity-Relationship Diagram（目标持久化结构）

- 图源：本节 Mermaid（目标表共 **8 张**，零新增数据库/图库中间件；实际已迁移物理 Schema 以 [design-server.md](design-server.md) 为准）。
- 写侧聚合表：`learning_events`、`ward_objective_states`、`ward_objective_state_history`、`ward_claims`、`ward_claim_evidences`；读侧编译表：`memory_wiki_pages`、`memory_wiki_revisions`；投递基础设施：`outbox_events`。
- 跨域引用：`ward_id / owner_id` 与 `objective_id` 仅为 ID 引用，不跨 `Curriculum` 建强耦合写约束。

```mermaid
erDiagram
    learning_events ||--o{ ward_claim_evidences : "referenced by"
    ward_claims ||--o{ ward_claim_evidences : "owns"
    ward_objective_states ||--o{ ward_objective_state_history : "appends"
    memory_wiki_pages ||--o{ memory_wiki_revisions : "audits"

    learning_events {
        uuid id PK
        uuid owner_id
        varchar owner_type "ward|educator"
        varchar domain "academic|behavior|interest|preference"
        varchar channel "independent|intervention|behavior|preference|challenge"
        varchar event_type
        varchar source_type "UQ4"
        uuid source_id "UQ4"
        int source_version "UQ4"
        timestamptz occurred_at
        varchar source
        float confidence
        jsonb objective_ids
        jsonb payload
        jsonb evidence_refs
        varchar visibility
    }
    ward_objective_states {
        uuid id PK
        uuid ward_id "UQ"
        varchar objective_id "UQ (ref Curriculum)"
        varchar curriculum_version
        varchar mastery_tier "unobserved|struggling|guided|independent|transferable"
        varchar confidence "low|medium|high"
        varchar assessment_version
        jsonb performance
        jsonb coverage
        timestamptz last_verified_at
        timestamptz updated_at
    }
    ward_objective_state_history {
        uuid id PK
        uuid state_id FK
        uuid ward_id
        varchar objective_id
        timestamptz effective_at
        timestamptz recorded_at
        varchar previous_tier
        varchar current_tier
        varchar change_type
        varchar assessment_version
        varchar curriculum_version
        jsonb supporting_evidence_ids
        jsonb counter_evidence_ids
        jsonb reason_summary
    }
    ward_claims {
        uuid id PK
        uuid owner_id "UQ"
        varchar domain "UQ"
        varchar claim_type "UQ"
        varchar claim_key "UQ"
        varchar status "candidate|active|challenged|archived|expired"
        text statement
        jsonb value
        float confidence
        timestamptz expires_at
        timestamptz updated_at
    }
    ward_claim_evidences {
        uuid id PK
        uuid claim_id FK
        uuid learning_event_id FK
        varchar role "support|counterevidence|ward_confirmation"
        timestamptz created_at
    }
    memory_wiki_pages {
        uuid id PK
        uuid owner_id "UQ"
        varchar path "UQ"
        varchar domain
        varchar level "index|subject|concept|objective|playbook"
        varchar objective_id
        jsonb frontmatter
        text markdown
        int version
        boolean dirty
        timestamptz compiled_at
    }
    memory_wiki_revisions {
        uuid id PK
        uuid page_id FK
        int version
        text unified_diff
        varchar trigger_reason
        jsonb trigger_evidence_ids
        timestamptz created_at
    }
```

### 6.3 异步更新节奏与确定性 Wiki Lint 门禁

1. **实时快路径**：L1 事实入账 → 立即确定性更新 L2（`ward_objective_states` / `ward_claims`）→ 仅将受影响的目标页、对应学科 `_overview.md` 与 `INDEX.md` 标记为 `dirty = true`（显式偏好与反证挑战同步即时生效）。
2. **异步整页重编译（Revision over Append）**：Worker 消费 `dirty` 队列，基于该页最新的 L2 结构化状态 + 关联有效证据**整页重写**（消除长期增量修补带来的文本腐化与前后矛盾），同时生成 unified diff 记入 `memory_wiki_revisions`。
3. **夜间 Dream 低频整理**：只扫描当天残留的 `dirty` 页、处理跨页重复/消歧与刷新长期未验证项的 `retention_status`，不盲目重读无变化学生的全部历史证据。
4. **提交前确定性 Wiki Lint 门禁**（线上不做同步 LLM 语义 Judge，避免成本与延迟膨胀；语义一致性核验放进离线抽样评测）：
   - 正文与 Frontmatter 引用的每个 `evidence_id` 必须真实存在于同一 `owner_id` 且合法 `domain` 的 `learning_events` 中（物理阻断幻觉与 `interest → academic` 跨域污染）；
   - Frontmatter 数值指标由代码直接注入，禁止编译模型篡改计数或掌握档位；
   - 校验页内链接合法性、篇幅上限与去人格/临床标签规则。

### 6.4 安全、数据治理、被遗忘权与离线评测

| Concern | 边界与机制 | 留存、删除与度量 |
|---|---|---|
| Authorization | `MemoryFacade` 校验 `actor_id`、`actor_role`、`guardian_ward_relations` 与 `visibility`；成人工作台锁定只读 | 解绑立即失效；越权告警与审计日志 |
| Retention & Deletion（被遗忘权） | Guardian 发起“重置学习记忆”或“注销账号”时：先停在途任务、写删除墓碑防止残留 Outbox 重放复活，再按序物理擦除 L3（`memory_wiki_*`）→ L2（`ward_*`）→ L1（`learning_events`） | 不依赖数据库级联删除；记录删除完成审计与零残留对账 |
| Offline Evaluation（Memory 离线评测） | 建立时间切分回测集（历史 N 月预测下月独立验证表现），与答疑离线评测解耦并行维护 | 核心指标：**概率校准度（Calibration）**、**假掌握率（False Mastery Rate）**、覆盖率、分学科/分年级分组表现及 Wiki 证据语义抽检准确率 |
| Observability | 透传 correlation ID；采集 Outbox 滞后、死信数、`dirty` 积压、Wiki Lint 拦截率、诊断覆盖率与查询耗时 | Grafana / Langfuse 指标与告警 |

### 6.5 当前实现现状与分阶段演进路径

截至当前基线，服务端 [app/application/commands/memory.py](../../duxue-server/app/application/commands/memory.py) 与 [models.py](../../duxue-server/app/infrastructure/persistence/models.py) 已落地初代底座：`learning_events`、`outbox_events`、`episodic_memories`、`derived_signals`、`long_term_profiles`、`SqlAlchemyMemoryFacade` 及**口语纠正偏好**（`memory.feedback_changed`）。

既有实现与本目标设计的主要差距在于：① `episodic_memories` 仍采用 5 天热窗且 `settle_tutoring_episode` 写入固定摘要与空 `raw_cues`；② `derived_signals` 与 `long_term_profiles` 仍保留退场的 `planning_preference / estimation_bias / reflection_accuracy_trend` 字段；③ 尚未接入 `Curriculum` 学习目标对齐、双通道状态演化历史及 Knowledge Wiki。

按“小闭环先验证”原则分四阶段演进（测试期遵循单一现行契约，迁移后同步清理旧退场表/列）：

| 阶段 | 建设范围 | 退出验收标准 |
|---|---|---|
| **P0 · 证据标准与旧债清理** | 对齐 `LearningFactRecorded.v1` 双通道字段（独立尝试 vs 提示过程）与 `CreationFootprintRecorded.v1`；清理退场的 `Planning/SelfReview` 遗留字段与固定空摘要 | 答疑结算与自由创作能准确分通道、分域入账，零跨域污染 |
| **P1 · 单元级闭环验证** | 对接 `Curriculum` 首个试点单元（初中数学 30–50 个 LO），落地 `ward_objective_states` + `ward_objective_state_history` 与 `v0-evidence-rule` | 能准确区分已观察/困难/引导/独立/未观察，并能回溯跨月状态变化与证据原因 |
| **P2 · Knowledge Wiki 与学科总结** | 落地 `memory_wiki_pages` / `revisions`、`INDEX.md` + 学科 `_overview.md` + 教学 Playbook、确定性 Lint 门禁与导航式查询 | 答疑开场读 `INDEX.md` 并按需翻页，下一次启发能真实利用历史错因与有效教法 |
| **P3 · 诊断验证与模型评测** | 接入 `DiagnoseSubject` 候选假设 + 对话内最小微验证；积累独立验证序列后建离线评测集对比 `pyBKT / PFA / 遗忘模型` | 离线回测校准度与假掌握率优于基线后切换 `assessment_version` |

---

## 七、验收场景

```gherkin
Given Ward 在自由探索中主动保存了 3 个天文主题互动作品（CreationFootprintRecorded.v1）
When Memory 消费这些事件并重编译 Wiki
Then 仅更新 domain=interest 下的 WardClaim 与 interest/ 页面
And academic 下的 WardObjectiveState 与物理学科 _overview.md 写入次数为 0

Given 某道数学综合题中 Ward 首次独立尝试失败，经 AI 轻提示后完成并独立做对一道变式
When Tutoring 发布对应客观事实并经 Memory 消费
Then 独立能力通道记录首次独立失败与变式独立成功，不给提示行为施加固定扣分
And 教学干预通道记录该提示方式有效，供 Playbook 编译引用

Given Ward 仅向读学求助了 4 道二次函数难题（单元共 8 个 LO，其余 4 个未观察）
When 教师或家长调用 DiagnoseSubject 查询二次函数诊断
Then 返回显式覆盖率 4/8 并列出 4 个未观察盲区
And 结合 Curriculum DAG 仅生成候选诊断假设（如“是否卡在配方法或定义域”），不直接断言整科薄弱

Given Ward 的配方法 LO 在 9 月为 struggling、11 月提升为 independent、12 月提升为 transferable
When 家长查询近三个月学习轨迹与变化原因
Then 系统从 ward_objective_state_history 按 effective_at 返回完整跃迁时间线与对应 supporting_evidence_ids
And 不会因期间 Wiki 文案重编译而产生虚假能力变化记录

Given Wiki 编译器产出的 academic/math 页面草稿中错误引用了一条 domain=interest 的 evidence_id
When 提交经过 Deterministic Wiki Lint Gate
Then 门禁直接拦截该草案并保留上一有效版本
And 记录告警日志，不污染线上 Wiki

Given 成人（Teacher/Guardian）在工作台显式绑定 Ward 进行备课、批改与出题
When 调用 MemoryFacade 读取 INDEX.md、学科总结或诊断视图
Then 校验绑定关系通过后仅返回只读视图
And 该 Ward 的 learning_events、ward_objective_states 与 memory_wiki_pages 写入次数均为 0
And 一旦解除绑定，后续读取立即返回权限拒绝

Given Ward 在口语练习中将偏好设为 after_speaking（v1），随后显式撤回为 null（v2）
When 口语练习读取反馈偏好
Then 返回最新版本 v2（timing=null）
And 过期 expected_version 写入返回 409，普通非口语问答不读取该偏好
```
