# 读学系统 — DDD 系统级 Overview

> 状态：目标设计（已对齐教育通用 Agent 演进，`Planning`/`Reflection` 已移除，新增 `Curriculum` 公共课标支撑域并升级 `Memory` 四层与 Knowledge Wiki 架构；各领域实现状态见对应文档） · 版本 v3.4 · 2026-12-27。
> 方法：[domain-driven-design skill](../../.cursor/skills/domain-driven-design/SKILL.md)。
> 本文唯一维护全系统 Domain Inventory、Domain Map 与跨领域稳定契约目录。Domain 就是业务边界，Core/Supporting/Generic 是分类；不再嵌套 Subdomain / Bounded Context。既有代码目录名 contexts 不因此要求重命名。

## 一、阅读边界与单一事实源

| 内容 | 唯一归属 |
|---|---|
| 全系统领域清单、所有权、Domain Map、跨域契约目录 | 本文 |
| 领域语言、Aggregate Root、Command、Query、接口、局部 ER 与目标映射 | 各 domain / topic 文档；采集域见 design-gateway |
| 当前物理 Schema、已发布索引/迁移、运行拓扑 | [design-server](design-server.md)、[技术架构](ARCHITECTURE.md) |
| 通用 Agent 编排、RolePolicy、对话载体与模型配置契约 | [Conversation Domain](domain-conversation.md)、[design-agent](design-agent.md) |

目标 ER 不是已迁移 Schema；实施时须同步物理事实源。**模型、Agent Loop、Skill、Tool、Worker、数据库表、UI 页面都不自动成为 Domain**；通用 Agent 编排（`EduAgentOrchestrator`）属于 Application 层 Process Manager。

### 五阶段演进的归属（目标设计）

[五阶段路线](topic-edu-agent-evolution.md)沿用以下十个领域。产品概念与领域没有一一对应关系。新增查询与可选引用不改变聚合根数量。

| 阶段 | 主要职责与契约 | 协作边界 |
|---|---|---|
| 一 · Agent 决策与执行 | Conversation 应用层负责[调度、重试和取消](domain-conversation.md#双端执行与重试目标设计) | [Agent 配置](design-agent.md#46-双端能力注册与发布检查目标设计)声明可用能力，写入由目标领域的命令裁决 |
| 二 · Context 与 Reference | Conversation [组装本轮上下文](domain-conversation.md#本轮上下文查询目标设计)，ArtifactWorkspace [解析版本与片段](domain-artifact-workspace.md#材料与交付查询目标设计) | 附件由接收入口验证。引用按值传递，不能凭引用取得访问权。跨对话复用无需读取另一线程的全部历史 |
| 三 · Delivery | 即时回应归 Conversation，[产物视图](domain-artifact-workspace.md#材料与交付查询目标设计)归 ArtifactWorkspace，晚报归 [Evaluation](domain-evaluation.md) | Application 按当前授权筛选内容，[Presentation](#五layered-architecture-map) 适配展示形式，[客户端](ARCHITECTURE-frontend.md)负责显示和交互 |
| 四 · Artifact 通用能力 | ArtifactWorkspace 管理[派生、局部修订与不可变版本](domain-artifact-workspace.md#来源与局部修订目标设计) | 调用方指定来源与基础版本，工作区校验写入资格和版本冲突，派生不回写来源 |
| 五 · Evidence 与 Memory | [Tutoring](domain-tutoring.md) 等行为发生领域确认事实，Evaluation 汇总，[Memory](domain-memory.md#多来源事实与个性化使用目标扩展)解释可长期使用的证据 | 事实可直接进入报告，个性化摘要不能反向证明事实 |

## 二、Domain Inventory

全系统共 **11 个活跃 Domain**（原 `Planning` 已彻底退场；原 `Companion Orchestration` 收缩为管理线程与实时对谈生命周期的 `Conversation`，避免与 `Tutoring` 重叠；新增 `Curriculum` 公共课标支撑域与 `Memory & Understanding` 公私分离）：

| # | Domain | 类型 | 拥有的语言、模型与规则 / 非目标 | 上游 / 下游与集成 |
|---|---|---|---|---|
| 1 | Identity & Relationship | Generic | 身份、角色资料（`ward` / `guardian` / `teacher` / `coach`）、Guardian-Ward 绑定与凭据；不拥有学习状态 | 向各域提供授权 ACL / Query |
| 2 | Device & Ingestion | Supporting | CameraRegistration、AcceptedFrame、采集归属与健康；不解释学习行为 | Identity → 本域；向 Behavior 提供受权证据 Query；既有采集事实向 Memory 入账 |
| 3 | Study | Core | 轻量主动专注挑战（`Sprint`）、执行区间与观察触发求助邀请（`HelpOffer`）；不拥有任务池、图片解释或题目 | Behavior Query 与事件 → 本域；`GetWardFocusState` ACL → EduAgent；`HelpOfferReady.v1` → Conversation |
| 4 | Tutoring | Core | **Ward 作业受保护教学域**：`TutoringSession`、`ProblemRecord`、答案保护状态机（`TutorPermitPolicy`）、独立泄露裁判、微验证、结构化配图（`visual`）与发音；作为通用 Agent 下的强护栏 Skill 被委派；不拥有通用对话路由或自由创作产物 | Study/Memory 受权 Query → 本域；ProblemSolving ACL；教学事实 → Memory；凭证 Query → Evaluation |
| 5 | ProblemSolving | Core | `ProblemDossier`：结构化题面、多路共识解题路线、确定性算子核验锚点、采分点与置信度；统一服务答疑、整页批改核验、动态课件基线与出题自验 | Tutoring / EduAgent → 本域；`GetProblemDossier` 受权 Query |
| 6 | ArtifactWorkspace | Core | `EduArtifact`（泛化既有 `MentorCourseware`）、不可变 `ArtifactVersion`、`ArtifactBlock`/`Patch`、核验诚实状态、Undo/Redo 与资产保留生命周期；承载动态课件、批改单、教案变式卷与 Ward 创意作品 | Identity / EduAgent Commands → 本域（与 ProblemSolving 零直接依赖）；Ward 创作发布 `CreationFootprintRecorded.v1` → Evaluation & Memory |
| 7 | Behavior Analysis | Supporting | ObservationWindow、ObservationDay、物理活动与被动学段；不判断主观感受、作业完成或掌握 | Device Query → 本域；`ObservationRevisionPublished.v1` + Query ACL → Study/Evaluation |
| 8 | Evaluation | Core | 晚间客观汇总报告（有证据的学习活动、独立解题凭证、好奇心与创作足迹）；原 Ward `SelfReview` 自述已退场；不反写画像 | Behavior/Study/Tutoring/ArtifactWorkspace → 本域；授权报告 Query → Guardian/Coach 与成人工作台（只读） |
| 9 | Memory & Understanding | Core | 四层个体理解模型：L1 `LearningEvidence` 不可变双通道事实账本、L2 `WardObjectiveState`（含双时间轴演化历史）与 `WardClaim`（错因/教学干预/行为/兴趣/偏好）、L3 `Knowledge Wiki`（CQRS 编译读模型：`INDEX.md`/学科总结/目标页/Playbook）、L4 `MemoryFacade` 只读导航与诊断假设；不拥有公共课标图谱或 Runtime Working Memory；严禁成人工作台隐式写回 | `Curriculum` 只读 Query + 已确认客观事实与创作足迹 → 本域；`MemoryBundle` / Wiki / `DiagnoseSubject` 只读 ACL → Tutoring/Evaluation 及显式受权成人工作台（严格只读） |
| 10 | Conversation（原 Companion） | Supporting | 双端对话管理。`LiveTalkSession` 与 `ConversationThread` 是独立聚合根。线程（按 `owner_id + owner_role` 支持 `1:N` 多对话，默认 1 个、按需新建/切换/删除）、`AgentRun`、`history_generation` 与关闭词汇表交互信封；Application 层由 `EduAgentOrchestrator` + `RolePolicy` 编排；不拥有 `EduArtifact`、`TutoringSession` 或业务教学规则 | Identity/Study/Memory/Evaluation 只读 ACL；委派 Tutoring / ArtifactWorkspace / ProblemSolving |
| 11 | Curriculum | Supporting | 公共 K–12 课标与知识图谱：`CurriculumRelease`、`CurriculumNode`（`Subject → Concept → Learning Objective`，稳定 ID 不含年级）、先修依赖 DAG（`hard/soft`）、教材版本映射与达标要求；不存任何具体学生个人状态或记忆 | 教研发布 → 本域；Published Language 只读 Query → ProblemSolving / Tutoring / ArtifactWorkspace / Memory / Evaluation（零循环依赖） |

`EduAgentOrchestrator` 是 Application 的 Process Manager，不是额外 Domain 或 Aggregate Root。Working Memory 属于运行态上下文。`LearningFactRecorded.v1` 与 `CreationFootprintRecorded.v1` 是 Published Language。

## 三、DDD Domain Map

图源：本文 §三 Mermaid；这是唯一的全系统 Domain Map，不包含部署、数据库或队列。带“目标”的契约未实现，不能作为现有接口使用。

```mermaid
flowchart LR
    IR[Identity & Relationship / Generic]
    CU[Curriculum / Supporting<br/>课标 · Concept · LO · 先修 DAG · 教材映射]
    DI[Device & Ingestion / Supporting]
    ST[Study / Core]
    TU[Tutoring / Core<br/>作业启发 · 答案保护 · 凭证]
    PS[ProblemSolving / Core]
    AW[ArtifactWorkspace / Core<br/>产物版本 · 来源 · 受众视图]
    BA[Behavior Analysis / Supporting]
    EV[Evaluation / Core]
    MU[Memory & Understanding / Core<br/>L1 账本 · L2 状态历史 · L3 Wiki · L4 Facade]
    CV[Conversation / Supporting<br/>Thread/Run · EduAgentOrchestrator · RolePolicy]

    IR -->|authorization ACL| DI & ST & TU & PS & AW & BA & EV & MU & CV
    CU -->|目标 Published Language 只读 Query| PS & TU & AW & MU & EV
    DI -->|目标 Evidence Query ACL| BA
    DI -->|既有采集 LearningFactRecorded.v1| MU
    BA -->|目标 ObservationRevisionPublished.v1 + Query ACL| ST & EV
    ST -->|GetWardFocusState / GetStudySession ACL| CV & TU
    ST -->|目标 HelpOfferReady.v1| CV
    CV -->|目标 HelpOfferPresented.v1| ST
    CV -->|作业启发强护栏委派| TU
    CV -->|创建与修订请求 ACL| AW
    AW -->|目标 材料片段与交付 Query ACL| CV
    CV -->|求解 / 批改 / 出题自验 ACL| PS
    TU -->|RequestSolve / GetProblemDossier ACL| PS
    TU -->|教学事实 / 凭证 Query ACL| EV
    TU -->|LearningFactRecorded.v1| MU
    AW -->|目标 CreationFootprintRecorded.v1| EV & MU
    MU -->|MemoryBundle / Wiki / 诊断假设 只读 ACL| CV & TU & EV
    EV -->|目标 近期报告只读 ACL| CV
```

## 四、跨域协作和稳定契约目录

发布方 Command 在本地事务保存 Root 与需要的 Outbox。Consumer Interface 只处理协议/投递，接收域 Command 经 ACL 翻译后改变自己的 Root。禁止跨域 Aggregate/ORM 写入。跨域默认最终一致，不存在全局学习事务。Worker/Timer 属于 Infrastructure，只触发 Command。

| 契约 / 状态 | 发布者 / 本地事实 | 消费者 → 本地意图 | 幂等 / 乱序 / 契约详情 |
|---|---|---|---|
| `LearningFactRecorded.v1` / 既有 | 采集、答疑中有独立用途的客观事实 | Memory → `IngestLearningFact` | `source_type + source_id + event_type + source_version`；见 Memory |
| `CreationFootprintRecorded.v1` / 目标 | ArtifactWorkspace / Ward 自由探索与创作保存或结算 | Evaluation → `RecordCreationFootprint`；Memory → `IngestInterestSignal` | `artifact_id + version_no`；**严禁混入作业专注时长与客观学业掌握度**；见 [ArtifactWorkspace](domain-artifact-workspace.md) |
| `ObservationRevisionPublished.v1` / 目标 | Behavior / `ObservationRevisionPublished` | Study → `ConsiderHelpOffer`；Evaluation → `PublishEveningReport` | `day_id + revision`，各域独立 inbox；见 [Behavior §五](domain-behavior.md#五内部接口与消息协议) |
| `HelpOfferReady.v1` / 目标 | Study / `HelpOfferReadied` | Conversation → `PresentHelpOffer` | `offer_id + version`；过期丢弃、不抢答疑回复权；见 [Study §九](domain-study.md#九观察触发的求助邀请目标扩展) |
| `HelpOfferPresented.v1` / 目标 | Conversation / 前台呈现已确认 | Study → `MarkHelpOfferPresented` | `receipt_id`；见 Study §九 |

受权 Query 目录：

| Query | 所有者 → 消费者 | 边界 |
|---|---|---|
| `ListAcceptedEvidence` / `ReadEvidenceManifest`（目标） | Device → Behavior | 已接收清单与稳定接收游标 |
| `GetObservationDay` / `GetSupportCandidates` / `SceneWindow`（目标） | Behavior → Evaluation/Study | 物理观察、来源版本、freshness；不暴露家长实时图像 |
| `GetStudySession` / `GetWardFocusState`（目标） | Study → Tutoring / EduAgent | 返回 Sprint 专注态与会话状态，支撑 Ward 专注态软边界 |
| `GetMaterialSlice`（目标） | ArtifactWorkspace → Conversation | 按版本和片段读取授权内容，见[材料与交付查询](domain-artifact-workspace.md#材料与交付查询目标设计) |
| `GetArtifactDelivery`（目标） | ArtifactWorkspace → Conversation / Web / App | 按受众和用途收窄内容，受限字段不得交给客户端自行过滤 |
| `GetTutoringEvidence`（目标扩展） | Tutoring → Evaluation | 引导、实际尝试、核验范围和来源版本，见[教学证据](domain-tutoring.md#guardian-逐题推导记录查询) |
| `GetProblemDossier` / 无状态求解核验 | ProblemSolving → Tutoring / EduAgent | 私有解投影与置信度；Ward 侧永不解除答案保护 |
| `GetNode` / `ListPrerequisites` / `GetCurriculumSlice` / `ResolveTopicAliases`（目标） | Curriculum → ProblemSolving / Tutoring / ArtifactWorkspace / Memory / Evaluation | 公共课标知识节点、先修 DAG、教材切片与别名归一化；纯公共只读，无个人数据 |
| `MemoryBundle` / `ReadWikiIndex` / `OpenWikiPages` / `GetLearningTrajectory` / `DiagnoseSubject` | Memory → Tutoring / Evaluation / 成人工作台（显式受权只读） | 校验 `verify_ward_access`；全量证据与轨迹直查 L1/L2；输出显式覆盖率与候选诊断假设；成人工作台只读不写回 |
| `GetRecentReportSummary`（目标） | Evaluation → 成人工作台（显式受权只读） | 仅在显式关联绑定 Ward 时返回摘要，不反写历史报告 |

## 五、Layered Architecture Map

下图展示服务端各层的协作关系。Presentation 是独立的表现层，与 Interface、Application 平级组织。它不增加业务领域，第三节 Domain Map 保持不变。

```mermaid
flowchart TB
    ACT[Ward / Guardian / Teacher / Coach / Gateway]
    IF[Interface / FastAPI、SSE、consumer]
    APP[Application / Commands、Queries、Process Managers<br/>上下文组装 · 执行协调 · 交付筛选]
    PRES[Presentation / 表现层<br/>主题与基础样式 · HTML 与 SVG 展示适配]
    DOM[Domain / Aggregate Roots、Value Objects、Domain Services]
    PORT[Ports / Repository、Query ACL、Model、Publisher]
    INF[Infrastructure / PostgreSQL、Outbox、Celery、OSS、模型网关、沙箱]
    ACT --> IF
    IF --> APP
    IF -->|适配已授权的预览内容| PRES
    APP -->|交付复核前调用展示适配| PRES
    PRES -->|沙箱组装| INF
    APP --> DOM
    APP --> PORT
    INF -.implements.-> PORT
    INF -->|worker / timer triggers Command| APP
```

API 负责协议接入，不操作 ORM。Domain 不调用模型、数据库或队列。Query 可组合授权来源，只返回只读投影。Aggregate 是本地一致性边界。

以产物为例，Artifact 保存创作源内容，Delivery Query 决定本次允许交付的版本和片段，[Presentation](design-server.md#产物表现层)负责生成展示副本。表现层不依赖 HTTP，不决定权限，也不回写原版本。

编辑预览可由接口在查询后调用表现层。授课需要复核最终展示内容，因此接口将展示函数传给 Delivery Query，由查询在权限筛选后调用，并用最终 HTML 或图像计算复核标识。客户端不得在复核后替换已确认的内容。

## 六、领域详情入口

| Domain | 唯一详情 | 状态说明 |
|---|---|---|
| Device & Ingestion | [design-gateway](design-gateway.md) | 采集配置/模型/接入目标契约；Go 网关已实现，现场长测待完成 |
| Behavior Analysis | [domain-behavior](domain-behavior.md) | 目标设计；窗口、观察日、缺口与增量分析待实现 |
| Study | [domain-study](domain-study.md) | 已有会话/StartCue/Sprint；`GetWardFocusState` 与 `HelpOffer` 为目标扩展 |
| ProblemSolving | [domain-problem-solving](domain-problem-solving.md) | 代码已实现（迁移 37），统一服务答疑、批改核验、课件基线与出题自验 |
| Tutoring | [domain-tutoring](domain-tutoring.md) | Ward 作业受保护教学、配图/表达与微验证；作为通用 Agent 强护栏 Skill 保留复用 |
| ArtifactWorkspace | [domain-artifact-workspace](domain-artifact-workspace.md) | `EduArtifact` 多形态产物（泛化既有 `MentorCourseware` 基线）、版本链、Patch 修订、保存与 `MathStage` 隔离渲染 |
| Evaluation | [domain-evaluation](domain-evaluation.md) | `SelfReview` 退场；聚焦晚间分口径汇总报告、解题凭证与创作足迹 |
| Memory & Understanding | [domain-memory](domain-memory.md) | 目标设计 v3.1：L1 双通道账本与 LO 级 `EvidenceObservation`、L2 客观表现/推断/演化快照、L3 Knowledge Wiki（含失效抑制）、L4 导航查询与诊断假设；初代底座与口语偏好已落地 |
| Curriculum | [domain-curriculum](domain-curriculum.md) | 目标设计 v1.1：不可变版本快照、`Subject → Concept → LO`（支持多对多 `assesses`）、`requires` 先修 DAG 与版本化教材映射（首期试点初中数学单单元） |
| Conversation（原 Companion） | [domain-conversation](domain-conversation.md) | `1:N` 多对话与实时对谈（`ConversationThread` / `LiveTalkSession` / `AgentRun` / 交互信封）+ Application 层 `EduAgentOrchestrator` 与代码级 `RolePolicy` |
| Identity & Relationship | [design-server](design-server.md) | 沿用既有身份/关系/授权，演进支持 `teacher` 角色独立使用工作台 |
