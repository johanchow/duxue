# 读学系统 — Server 端详细技术设计 (design-server.md)

> 评估领域的 `actionable_tips`、锦囊生成/采纳接口及点选自评为旧版规划，当前阶段不实施；`focus_kits` 实际旧表将在执行[退役迁移](../../duxue-server/migrations/versions/20261022_26_remove_focus_kits.py)时删除。今日总结目标模型以 [Evaluation & Reflection 设计](domain-evaluation.md) 为准。

> 版本：v3.0  
> 核心技术栈：Python 3.11 · FastAPI · SQLAlchemy 2.0 (Async) · PostgreSQL 16 · Redis 7 · Celery 5 · 阿里云 OSS · Qwen3-VL / LLM  
> 系统定位：读学系统的智能中枢与服务中台，负责物理感知接入、视觉行为推理、启发式伴学支架编排、三层孩子记忆模型演进与双轨复盘报告生成。

## 一、系统分层架构与目录结构

API 处理协议，Application 编排用例，Domain 维护业务不变量。Presentation 与 API、Application 分开组织，Infrastructure 提供技术适配。全系统的 Domain Inventory、Bounded Context 所有权和跨 Context 契约由 [DDD 系统级 Overview](ddd-overview.md) 唯一维护；本文件不再把表或实体误作 Context。

```text
duxue-server/
├── app/                         # 唯一生产 Python 包
│   ├── bootstrap/               # FastAPI 入口与环境配置
│   ├── api/                     # Interface：HTTP/SSE/WebSocket、DTO、依赖、路由装配
│   │   └── v1/                  # system、identity、device_ingestion、study、evaluation、memory、conversations、artifacts、behavior routers
│   ├── presentation/            # 跨入口的展示适配与视觉资产，独立于 HTTP 和领域模型
│   ├── agent_runtime/           # 纯 Agent 运行时内核（零业务逻辑）：primitives / loop / gates / registry / tool_definition / budget / read_batch / trace
│   ├── application/             # 应用编排与用例层
│   │   ├── agent_entry/         # 对话总控台（Coordinator / TurnRunner）与代码锁定的 RolePolicy
│   │   ├── skills/              # Git 维护的 5 个场景 Skill（<name>/SKILL.md）与加载器
│   │   ├── tools/               # registry.py、catalog.py、atomic/（@tool 声明与实现）、workflows/（仅 problem_solving 与 courseware）
│   │   ├── services/            # 答疑、创作、工作台、观察与通话服务
│   │   ├── gates/               # 学生文本、视觉、数学审核与埋点
│   │   ├── commands/            # 短事务写用例（操作 Domain 聚合根并落库）
│   │   ├── queries/             # CQRS 读模型查询
│   │   └── ports/               # 领域/应用抽象端口
│   ├── contexts/                # 按 Bounded Context 隔离的纯 Domain 命名空间（零 AI/框架依赖）
│   │   ├── identity/domain/
│   │   ├── device_ingestion/domain/
│   │   ├── study/domain/
│   │   ├── tutoring/domain/
│   │   ├── problem_solving/domain/
│   │   ├── artifact_workspace/domain/
│   │   ├── conversation/domain/
│   │   ├── behavior_analysis/domain/
│   │   ├── evaluation/domain/
│   │   └── memory/domain/
│   ├── infrastructure/          # Persistence、Messaging、AI、Storage、Security、Observability adapter
│   └── workers/                 # Celery worker / beat 入口；只调用 Application 编排
├── migrations/                  # Alembic（prepend_sys_path=.）
└── tests/
```

> **单向依赖铁律**：`application/agent_entry`、`application/skills`、`application/tools`、`application/gates` 与 `application/services` 调用 `agent_runtime` 与 `application/commands`；`agent_runtime` 严禁依赖任何业务 `contexts/*` 或 `application/tools/*`；`contexts/*/domain` 严禁依赖 `agent_runtime` 或任何 AI SDK。Agent 引擎、配置边界与运行数据流唯一归属 [design-agent.md](design-agent.md#21-运行架构引擎--图纸--业务积木)。

### 产物表现层

`app/presentation/artifact/` 对已授权内容进行展示适配，持有基础样式和主题。它不依赖 API、数据库、用户身份或业务用例。HTTP 和后台任务可复用相同实现，无需独立 BFF 服务。Application 负责受众过滤、版本选择和复核，Infrastructure 负责 CSP、离线库、浏览器执行与格式转换。

- **交互课件**。使用 `dx-stage`、`--dx-*` 变量或 `dx-card` 的文档启用默认浅色主题。沙箱在 CSP 后、作者样式和脚本前加载主题及低优先级基础样式。原生控件可直接使用，布局由作者决定。Canvas 从根节点读取计算值。预跑、成人预览和授课使用同一套样式。
- **独立 SVG**。在展示副本中把绘图属性、样式中的已知变量解析为具体值，兼容图片、Flutter 和离线导出。位图不动态换色。普通正文沿用宿主样式。
- **复核与缓存**。先确定呈现结果再计算复核标识。图示缓存使用解析后的内容，授课确认绑定最终沙箱 HTML。主题变动影响已复核内容时需要重新复核。展示结果不回写版本，也不参与原始修订差异比较。
- **配置边界**。样式文件是视觉值的来源。Admin 的作者与修订提示只约定变量、控件用法和用户指定风格的例外。当前仅提供默认主题，后续主题由服务端选择受信资源，禁止将请求参数直接拼成路径或 CSS。

---

## 二、系统级领域边界

[DDD 系统级 Overview](ddd-overview.md) 是 Domain Inventory、Context Map、跨 Context 术语与写入所有权、稳定 Integration Event 契约的唯一来源。它将 Identity & Relationship、Device & Ingestion、Planning、Study、Behavior Analysis、Evaluation & Reflection、Memory & Understanding 与 Companion Orchestration 明确为不同边界。

本文件只保留这些边界的物理实现映射：数据库可被模块化单体中的多个 Context 使用，但共享 PostgreSQL 不等于共享 Aggregate、Repository 或写入权。Context 内的 Aggregate、用例、不变量和读模型应由各自的 Context 设计文档维护。

| Context | 业务与 Workflow 的唯一设计 | 本文负责的物理映射 |
|---|---|---|
| Companion Orchestration | [topic-edu-agent.md](domain-conversation.md) | Thread/Run、Checkpoint/Trace、入口 API/SSE |
| Planning & Scheduling | [domain-study.md](domain-study.md) | Task、PlanDraft、DailySchedule、确认事务 |
| Study | [domain-study.md](domain-study.md) | StudySession、StartCue |
| Tutoring | [domain-tutoring.md](domain-tutoring.md) | TutoringSession、ProblemRecord、消息、运行时存储 |
| Evaluation & Reflection | [domain-evaluation.md](domain-evaluation.md) | SelfReview、报告、投影与 Worker |
| Memory & Understanding | [domain-memory.md](domain-memory.md) | Evidence、Memory、Signal、Profile 与清理 |

---

## 三、数据库设计（ER 图与表结构）

### 3.1 当前物理 ER 图（无 Tenant、直连 Guardian-Ward 关系）

本节描述当前服务端的物理 Schema；字段、主键、唯一约束和表名以已发布的
SQLAlchemy 模型与 Alembic 迁移为准。
`user_wards.history_generation` 与 `conversation_threads.history_generation` 均为非空整数、默认 0，由迁移 `20261030_30` 增加；清空命令复用 `companion_commands`，`thread_id` 为空。历史可见性与并发契约见 [Companion 清空历史](domain-conversation.md)。
各 Context 的业务含义、不变量和生命周期不在本节
重复，分别由对应的 `domain-*.md` 维护。

```mermaid
erDiagram
    users ||--o| user_guardians : "Guardian 角色资料"
    users ||--o| user_wards : "Ward 角色资料"
    user_guardians ||--o{ guardian_ward_relations : "监护/共管关系"
    user_wards ||--o{ guardian_ward_relations : "被监护关系"
    user_guardians o|--o{ user_wards : "档案创建者"
    user_wards ||--o{ guardian_ward_invites : "家庭共管邀请"
    user_guardians ||--o{ refresh_tokens : "持有"
    user_wards ||--o| ward_credentials : "Ward 登录凭据版本"
    user_wards ||--o{ ward_invites : "Ward 登录邀请码"
    user_wards ||--o{ devices : "拥有采集设备"
    user_wards ||--o{ tasks : "任务清单"
    user_wards ||--o{ daily_schedules : "每日计划"
    user_wards ||--o{ plan_drafts : "计划草稿与修订"
    user_wards ||--o{ tutoring_sessions : "伴学答疑"
    user_wards ||--o{ self_reviews : "主观自评"
    user_wards ||--o{ reports : "日报"
    user_wards ||--o{ episodic_memories : "事件记忆流水"
    user_wards ||--o{ learning_events : "学习事实事件"
    user_wards ||--o{ derived_signals : "可校正理解信号"
    user_wards ||--o| long_term_profiles : "长期人物画像"
    user_wards ||--o{ conversation_threads : "陪伴入口线程"

    daily_schedules ||--o{ tasks : "任务排期（schedule_id 可为空）"

    tasks ||--o{ study_sessions : "一次或多次实际执行"
    study_sessions ||--o{ study_session_intervals : "暂停/恢复执行区间"
    study_sessions ||--o{ frames : "执行期间抓拍"
    study_sessions ||--o{ behavior_segments : "会话级行为片段"
    study_sessions ||--o{ tutoring_sessions : "会话内答疑"
    tutoring_sessions ||--o{ tutoring_problems : "作业题与证据状态"

    devices ||--o{ frames : "物理产生"
    frames ||--o| frame_predictions : "逐帧标签"
    frames }o--o{ behavior_segments : "时序聚合成"

    tutoring_sessions ||--o{ tutoring_messages : "问答交互轮次"

    conversation_threads ||--o{ agent_runs : "受权工作流运行"
    conversation_threads ||--o{ companion_commands : "幂等命令记录"
    conversation_threads ||--o{ companion_messages : "Ward 可见对话投影"
    agent_runs ||--o{ agent_checkpoints : "恢复引用"
    agent_runs ||--o{ agent_traces : "脱敏审计"
    agent_runs ||--o{ agent_stream_events : "可重放流事件"

    episodic_memories ||--o{ episodic_memory_events : "由事实事件支撑"
    learning_events ||--o{ episodic_memory_events : "被近期记忆引用"
    derived_signals ||--o{ derived_signal_events : "由事实事件支撑或反证"
    learning_events ||--o{ derived_signal_events : "支持或挑战理解信号"

    users {
        uuid id PK
        string type "guardian | ward"
        timestamp created_at
    }

    user_guardians {
        uuid id PK,FK "users.id"
        string name
        string email UK "可选登录邮箱"
        string phone UK "可选登录手机号，+86 格式"
        string role "admin | guardian"
    }

    email_auth_challenges {
        uuid id PK
        string email "历史列名，存规范化邮箱或手机号"
        string code_hash "HMAC 摘要"
        string request_ip_hash "来源摘要"
        timestamp created_at
        timestamp expires_at
        int attempts
        timestamp consumed_at
    }

    email_auth_failures {
        uuid id PK
        string email "历史列名，存规范化邮箱或手机号"
        string request_ip_hash "来源摘要"
        timestamp created_at
    }

    user_wards {
        uuid id PK,FK "users.id"
        uuid owner_guardian_id FK "user_guardians.id"
        string display_name
        string grade_stage "primary | middle | high"
        text notes
        uuid analysis_profile_id FK
    }

    guardian_ward_relations {
        uuid id PK
        uuid guardian_id FK "user_guardians.id"
        uuid ward_id FK "user_wards.id"
    }

    guardian_ward_invites {
        uuid id PK
        uuid ward_id FK
        string email "历史列名，存规范化邮箱或手机号"
        timestamp expires_at
        timestamp accepted_at
    }

    conversation_threads {
        uuid id PK
        uuid ward_id FK
        string focus_run_ref "当前拥有回复权的 Run 引用"
        int version "乐观锁版本"
        timestamp created_at
        timestamp updated_at
    }

    agent_runs {
        uuid id PK
        uuid thread_id FK
        uuid ward_id FK
        string agent_type "planning | tutoring | reflection"
        string run_ref "与 thread_id 组成同一 Thread 内唯一键"
        string status
        int attempt
        uuid current_turn_id
        timestamp deadline_at
        timestamp cancelled_at
        jsonb failure "脱敏失败元数据"
        jsonb outcome
        string policy_version
        jsonb context_refs
        string graph_checkpoint_ref
        string graph_version
        timestamp started_at
        timestamp last_active_at
    }

    agent_checkpoints {
        uuid id PK
        uuid run_id FK
        string checkpoint_ref
        string graph_version
        string state_digest
        int settlement_version
        timestamp created_at
    }

    companion_commands {
        uuid id PK "客户端 command_id"
        uuid ward_id FK
        uuid thread_id FK
        string payload_digest
        jsonb result "同 command_id 的稳定响应"
        timestamp created_at
        timestamp completed_at
    }

    companion_messages {
        uuid id PK
        uuid ward_id FK "查询授权边界"
        uuid thread_id FK
        uuid run_id FK "可为空；仅关联产生该消息的 Run"
        uuid command_id FK "产生 Ward 输入或 companion 回复的幂等来源"
        uuid turn_id "Run 内 Turn 标识，可为空"
        int attempt "Run attempt，可为空"
        int thread_version "同一 Thread 内稳定排序游标"
        string author_type "ward | companion"
        text content "最终、已校验的可展示文本"
        jsonb attachment_refs "仅受权 OSS 引用；默认空数组"
        jsonb interaction_ref "目标 Context 对象 ID + version；不复制可变业务状态"
        timestamp created_at
    }

    agent_stream_events {
        uuid id PK
        uuid run_id FK
        int attempt
        int sequence
        string event_type
        jsonb payload "仅已校验的展示内容"
        string policy_version
        timestamp created_at
    }

    agent_traces {
        uuid id PK
        uuid thread_id FK
        uuid run_id FK
        string route_target
        string route_mode
        string route_reason
        jsonb context_refs
        jsonb context_snapshot "仅脱敏元数据"
        jsonb outcome
        string policy_version
        string model_version
        int duration_ms
        timestamp created_at
    }

    ward_credentials {
        uuid ward_id PK,FK "user_wards.id"
        int session_version "重新绑定时递增，使旧 Ward token 失效"
        timestamp created_at
    }

    ward_invites {
        uuid id PK
        uuid ward_id FK
        string code UK "Ward 登录邀请码"
        timestamp expires_at
        timestamp consumed_at
    }

    refresh_tokens {
        uuid id PK
        uuid guardian_id FK "user_guardians.id"
        string token_hash UK
        timestamp expires_at
        bool revoked
    }

    devices {
        uuid id PK
        uuid ward_id FK "绑定的被监护学生"
        string device_token_hash "长效设备认证哈希"
        string device_type "当前默认历史值；网关接入时迁移为ip_camera，见7.2"
        string status "online | offline"
        string invite_code "6位数字绑定邀请码(10分钟有效)"
        timestamp invite_code_expires_at
        int capture_interval_seconds "默认15秒"
        timestamp last_heartbeat_at "心跳时间戳"
        timestamp bound_server_time "绑定时服务端校时锚点，可空"
        bigint bound_elapsed_realtime "绑定时单调时间，可空"
    }

    tasks {
        uuid id PK
        uuid ward_id FK
        uuid schedule_id FK "已确认归入的每日计划(可为空；为空时在任务池)"
        int version "乐观并发版本"
        string title "任务名称"
        text details "任务补充说明"
        date due_date "可选截止日期"
        int position "已确认计划内的排序(可为空)"
        int planned_minutes "计划用时(分钟；可为空)"
        string source "guardian | ward"
        string status "open | active | paused | completed"
        timestamp created_at
    }

    daily_schedules {
        uuid id PK
        uuid ward_id FK
        date schedule_date UK "排期所属日期(单学生单日唯一)"
        string status "draft | confirmed"
        int version "正式日程版本"
        jsonb items "当前确认的时间槽快照"
        jsonb history "历次正式版本快照"
        timestamp confirmed_at "Ward最终确认时间"
    }

    plan_drafts {
        uuid id PK
        uuid ward_id FK
        date plan_date "排期所属本地日期"
        int base_schedule_version "草稿基于的正式日程版本"
        jsonb items "审阅中的任务与时间槽"
        jsonb pending_fields "尚待补充字段"
        jsonb working_state "操作、澄清批次与Task版本"
        string status "active | confirmed"
        int version "乐观并发版本"
        timestamp created_at
        timestamp updated_at
    }

    frames {
        uuid id PK
        uuid device_id FK
        uuid ward_id FK
        uuid study_session_id FK "关联的实际学习会话"
        string oss_key "OSS存储相对路径"
        timestamp captured_at "抓拍时间戳"
        timestamp received_at "服务端入库时间"
        jsonb structured_fields "VLM输出的物理结构化字段"
        bool analyzed "false=待推理, true=已提取特征"
        bool training_candidate "是否豁免90天清理(用于模型训练)"
        timestamp purge_after "生命周期物理擦除时间点"
    }

    frame_predictions {
        uuid id PK
        uuid frame_id FK UK "一对一关联Frame"
        uuid ward_id FK
        string behavior_label "study | stray | away | unknown"
        float confidence "置信度 (0.0~1.0)"
        string model_version "如 qwen3-vl-flash-2026-01-22 / duxue-vl-v2"
        string source "api | local"
        timestamp created_at
    }

    behavior_segments {
        uuid id PK
        uuid ward_id FK
        uuid study_session_id FK "关联的实际学习会话"
        timestamp seg_start "片段开始时间"
        timestamp seg_end "片段结束时间"
        string behavior_label "合并后的行为标签"
        int frame_count "片段内聚合的帧数"
        float confidence_avg "平均置信度"
        jsonb meta_info "附加信息(如主要手部动作、桌面物品)"
        timestamp created_at
    }

    tutoring_sessions {
        uuid id PK
        uuid ward_id FK
        uuid study_session_id FK "关联的实际学习会话"
        string subject "学科分类"
        string question_type "concept | problem_solving | grammar | general"
        string question_summary "题目/疑问简要概述"
        string status "active | closed"
        timestamp created_at
        timestamp closed_at
    }

    study_sessions {
        uuid id PK
        uuid ward_id FK
        uuid task_id FK "本次执行的唯一任务"
        string status "active | paused | completed | abandoned"
        timestamp started_at "首次开始时间"
        timestamp ended_at "完成或放弃时间(可为空)"
        int active_seconds "所有已关闭执行区间的累计时长"
        int pause_count "暂停次数"
        timestamp last_activity_at
        string completion_reason "ward_finished | auto_settled | abandoned"
        int version "乐观锁版本"
        timestamp created_at
        timestamp updated_at
    }

    study_session_intervals {
        uuid id PK
        uuid study_session_id FK
        timestamp started_at
        timestamp ended_at "未关闭的当前执行区间为空"
        string end_reason "paused | completed | abandoned"
        int active_seconds "关闭时写入的本段有效时长"
        timestamp created_at
    }

    tutoring_messages {
        uuid id PK
        uuid tutoring_session_id FK "关联的伴学答疑会话ID"
        string role "user | assistant | system"
        text content "消息文本(支持Markdown及LaTeX公式)"
        jsonb media_urls "上传的题目局部抓拍/草稿图"
        int hint_level "已废弃的旧提示等级，新行不写，保留为只读；提示次数见 tutoring_problems.hints_given"
        jsonb interest_signal "抽取的兴趣点/好奇心元数据"
        bool is_stuck_point "Ward 明确表达卡住的事实标识"
        bool safety_blocked "是否因独立安全筛查或安全候选被换成安全话术"
        timestamp created_at
    }

    tutoring_problems {
        uuid id PK
        uuid tutoring_session_id FK
        string status "open | submitted | abandoned（submitted 不等于正确）"
        text active_subgoal "当前唯一最小教学目标"
        int substantive_attempts "有效尝试数"
        int hints_given "已给提示次数"
        text evidence_summary "最近有效证据摘要"
        string last_turn_id "最近一次推进的 Turn，防重放重复计数"
        text summary "题目摘要，供泄露检查"
        timestamp created_at
    }

    pronunciation_lessons {
        uuid id PK "lesson_ref，同时作为 speech_ref"
        uuid ward_id FK
        uuid thread_id "所属对话，不作为第二份事实"
        uuid run_id
        uuid turn_id
        int attempt
        text source_text "已确认、将被朗读的原文"
        string locale "en-US | en-GB"
        text introduction
        text reading_guide
        jsonb notes "重音、连读、弱读、音变或语调说明"
        string speech_ref "等于 id，不是跨 Ward 的凭证"
        jsonb supported_rates "0.5, 0.75, 1.0"
        string payload_digest
        int version
        timestamp created_at
    }

    self_evaluations {
        uuid id PK
        uuid ward_id FK
        uuid schedule_id FK UK "每日计划唯一盲评"
        date schedule_date "评价日期"
        string overall_feeling "smooth | stuck | exhausted | distracted"
        jsonb perceived_friction "自感卡点(如: 几何第二题计算复杂)"
        int self_focus_score "主观专注打分 (1~5)"
        text ward_note "学生自评心得"
        int version "每次可观察修改递增"
        timestamp submitted_at
    }

    dual_track_reports {
        uuid id PK
        uuid ward_id FK
        uuid schedule_id FK UK "每日计划唯一报告"
        uuid self_eval_id FK "关联的自评记录"
        date schedule_date
        int total_duration_seconds "总学习时长"
        int focus_duration_seconds "AI识别专注时长"
        int stray_duration_seconds "走神/离开时长"
        jsonb dual_track_timeline "上轨主观+下轨客观时间轴合并JSON"
        jsonb friction_attribution "结合答疑日志的深度卡点归因"
        string status "generating | ready | failed"
        timestamp generated_at
    }

    actionable_tips {
        uuid id PK
        uuid report_id FK
        uuid ward_id FK
        string title "锦囊标题(如: 拆解大计算量题目)"
        text content "具体执行动作建议"
        string category "pace | environment | method | mindset"
        bool is_adopted "学生是否一键采纳注入下次计划"
        timestamp created_at
    }

    guardian_dialogue_prompts {
        uuid id PK
        uuid report_id FK
        uuid ward_id FK
        string prompt_theme "今日正面沟通主题"
        jsonb suggested_scripts "正向鼓励沟通话术推荐数组"
        string guardian_feedback "liked | dismissed | custom_used"
        timestamp created_at
    }

    learning_events {
        uuid id PK
        uuid ward_id FK
        string event_type "版本化学习事实类型"
        timestamp occurred_at "事实发生时间"
        string source_type
        uuid source_id
        int source_version
        jsonb scope "day / schedule / task / tutoring_session 等关联范围"
        string source "ward | guardian | system | cam"
        float confidence "非确定性系统分析的置信度；确定性事实为空"
        jsonb payload "按 event_type 版本化的事实内容"
        jsonb evidence_refs "领域记录或受控对象引用"
        string visibility "ward | guardian | system"
        string retention_policy "适用的数据留存策略"
        timestamp created_at
    }

    outbox_events {
        uuid id PK
        string aggregate_type
        uuid aggregate_id
        string event_type "LearningFactRecorded.v1 等版本化事件"
        jsonb payload "自包含 Published Language 信封"
        string status "pending | retry | published | dead"
        int attempts
        string last_error "脱敏、有限长度的投递错误"
        timestamp available_at
        timestamp published_at
        timestamp created_at
    }

    episodic_memories {
        uuid id PK
        uuid ward_id FK
        string event_type "兼容展示/查询用途的事件类型"
        string memory_type
        string aggregate_ref
        int aggregate_version
        date event_date "事件所属日期"
        text summary "事件语义摘要"
        jsonb raw_cues "结构化元数据"
        float decay_weight "当前有效权重 (1.0 随时间指数衰减)"
        timestamp hot_until
        timestamp expires_at
        timestamp archived_at
        string policy_version
        timestamp created_at
    }

    episodic_memory_events {
        uuid id PK
        uuid episodic_memory_id FK
        uuid learning_event_id FK
        string role "primary | supporting | counter"
        timestamp created_at
    }

    derived_signals {
        uuid id PK
        uuid ward_id FK
        string signal_type "受控枚举；语义与 value Schema 见 domain-memory.md"
        string subject "可为空；如 math | english"
        string scope "recent | long_term"
        string dimension_key "Signal identity 的受控维度"
        jsonb value "按 signal_type 约束的结构化值"
        string statement "面向运行时的简洁、非标签化解释"
        float confidence "由代码聚合的成立度"
        timestamp observed_from "首个有效证据时间"
        timestamp last_evaluated_at
        timestamp expires_at
        string status "candidate | active | challenged | expired"
        string policy_version "参与计算的规则版本"
        timestamp created_at
        timestamp updated_at
    }

    derived_signal_events {
        uuid id PK
        uuid derived_signal_id FK
        uuid learning_event_id FK
        string role "support | counter | confirmation | rejection"
        float weight "规则计算的证据权重"
        jsonb evidence_snapshot "当次计算使用的关键事实快照"
        timestamp created_at
    }

    long_term_profiles {
        uuid ward_id PK,FK "每个 Ward 唯一长期画像"
        int focus_endurance_baseline_min "长期专注耐力基线(分钟；聚合读值)"
        jsonb focus_endurance_baseline_meta "样本数、计算窗口、算法版本与最后有效样本时间"
        jsonb subject_difficulty_map "学科难点认知画像"
        jsonb mature_interest_radar "沉淀的稳定兴趣雷达"
        jsonb learning_strategy_profile "已验证有效的学习策略"
        jsonb planning_preferences "Ward多次自主确认的计划偏好"
        jsonb self_regulation_metrics "估时偏差、自评觉察等趋势"
        jsonb habit_patterns "仅限日常学习节律特征"
        jsonb parental_interaction_pref "仅限 Ward/Guardian 明确表达的沟通偏好"
        int profile_version "聚合规则或结构版本"
        timestamp calculated_at "最近一次完整聚合时间"
        timestamp updated_at
    }
```

### 3.2 关键索引与约束设计 (PostgreSQL DDL 核心规范)

```sql
-- 1. 当前 Guardian-Ward 绑定与 Ward 登录邀请码索引
CREATE UNIQUE INDEX uq_guardian_ward_relations ON guardian_ward_relations(guardian_id, ward_id);
CREATE INDEX idx_guardian_ward_relations_ward ON guardian_ward_relations(ward_id);
CREATE UNIQUE INDEX uq_ward_invites_code ON ward_invites(code);
CREATE INDEX idx_ward_invites_ward ON ward_invites(ward_id);

-- 2. 帧数据与时序片段高效检索 (按任务与排期拉取/清理)
CREATE INDEX idx_frames_session ON frames(study_session_id, captured_at ASC);
CREATE INDEX idx_frames_ward_date ON frames(ward_id, captured_at DESC);
CREATE INDEX idx_frames_purge ON frames(purge_after) WHERE training_candidate = FALSE;
CREATE INDEX idx_sessions_task ON study_sessions(task_id, started_at DESC);
CREATE INDEX idx_sessions_ward_status ON study_sessions(ward_id, status, started_at DESC);
CREATE UNIQUE INDEX uq_open_session_interval ON study_session_intervals(study_session_id) WHERE ended_at IS NULL;
CREATE INDEX idx_segments_session ON behavior_segments(study_session_id, seg_start ASC);

-- 3. 伴学消息、事实事件与记忆检索
CREATE INDEX idx_tutoring_msg_session ON tutoring_messages(tutoring_session_id, created_at ASC);
CREATE INDEX idx_companion_commands_ward ON companion_commands(ward_id);
CREATE UNIQUE INDEX uq_companion_messages_thread_version ON companion_messages(thread_id, thread_version);
CREATE UNIQUE INDEX uq_companion_messages_ward_command_author ON companion_messages(ward_id, command_id, author_type);
CREATE INDEX idx_companion_messages_ward_thread_version ON companion_messages(ward_id, thread_id, thread_version DESC);
CREATE UNIQUE INDEX uq_pronunciation_lesson_run_turn_attempt ON pronunciation_lessons(run_id, turn_id, attempt);
CREATE INDEX idx_pronunciation_lessons_ward ON pronunciation_lessons(ward_id);
CREATE UNIQUE INDEX uq_companion_messages_run_turn_attempt_author ON companion_messages(run_id, turn_id, attempt, author_type) WHERE run_id IS NOT NULL;
CREATE INDEX idx_agent_stream_events_run ON agent_stream_events(run_id);
CREATE UNIQUE INDEX uq_agent_stream_sequence ON agent_stream_events(run_id, attempt, sequence);
CREATE INDEX idx_learning_events_ward_time ON learning_events(ward_id, occurred_at DESC);
CREATE INDEX idx_learning_events_ward_type_time ON learning_events(ward_id, event_type, occurred_at DESC);
CREATE UNIQUE INDEX uq_learning_event_source ON learning_events(source_type, source_id, event_type, source_version);
CREATE INDEX idx_episodic_ward_date ON episodic_memories(ward_id, event_date DESC);
CREATE UNIQUE INDEX uq_episodic_memory_aggregate ON episodic_memories(memory_type, aggregate_ref, aggregate_version);
CREATE UNIQUE INDEX uq_episodic_memory_event ON episodic_memory_events(episodic_memory_id, learning_event_id);
CREATE INDEX idx_episodic_memory_events_event ON episodic_memory_events(learning_event_id);
CREATE INDEX idx_signals_ward_scope_status ON derived_signals(ward_id, scope, status, last_evaluated_at DESC);
CREATE UNIQUE INDEX uq_derived_signal_identity ON derived_signals(ward_id, signal_type, scope, dimension_key);
CREATE UNIQUE INDEX uq_derived_signal_event_role ON derived_signal_events(derived_signal_id, learning_event_id, role);
CREATE INDEX idx_derived_signal_events_event ON derived_signal_events(learning_event_id);
CREATE INDEX idx_devices_heartbeat ON devices(status, last_heartbeat_at);

-- 4. Planning 并发与修订：同一 Ward/日期只允许一个活动草稿，已确认草稿作为历史保留
CREATE UNIQUE INDEX uq_daily_schedules_ward_date ON daily_schedules(ward_id, schedule_date);
CREATE UNIQUE INDEX uq_active_plan_draft_ward_date ON plan_drafts(ward_id, plan_date) WHERE status = 'active';
```

`companion_messages` 是 Application 维护的 transcript journal store，而非任何 Aggregate 的表；
`CompanionTranscriptView` 仅查询该 journal，不将它用作 Aggregate 写入来源。
每个已接受的 Ward 最终输入写一行，每个通过展示/安全校验且仍通过 Run fence 的 companion 最终回复写一行；
不按自然语言内容合并历史。唯一约束只折叠传输重试：相同 `command_id` 的同一作者不重复写入，
相同 `run_id + turn_id + attempt` 的同一作者不重复写入。SSE delta 仅在客户端临时合并，最终回复才写入。

`thread_version` 是排序和游标，不是新的领域状态：它复用同一 Unit of Work 中 `ConversationThread` 已递增
的版本，因此允许取消等无消息写入留下序号空洞。`interaction_ref` 仅保存目标 Context 的对象标识与版本；
例如计划草稿以当前 `PlanDraftView` 刷新，不将可变草稿快照复制进每条历史消息。Ward 数据删除时，
必须在删除 Thread 前清理其 messages 和 `attachment_refs` 所引用的对象；具体保留期限由产品数据策略定义。

`agent_runs.outcome` 还保存当前已签发、可执行 interaction 的最小 `interaction_id`。结构化命令必须同时
匹配该 ID、Run/attempt、Thread version 和目标对象版本；它不是可由客户端根据草稿 ID 自行推导的授权。
计划确认卡本身只保存 `PlanDraft` 的对象引用，任务列表始终经 Planning Query 刷新。

`pronunciation_lessons` 是发音教学卡的 Read Model，不是 Study Aggregate，也不写入 `LearningFactRecorded`。同一 `run_id + turn_id + attempt` 只保留一行；内容摘要不同的重复提交返回冲突，不覆盖旧卡。`speech_ref` 等于本行 `id`。读取时还要核对 `ward_id`。Guardian 删除 Ward 时，与 Thread、答疑消息一起删除这些行。迁移为 `20261007_22`。

合成音频不入库、不进 OSS、也不写进 Companion journal。每个 API 进程持有一份内存缓存：

| 项目 | 约定 |
|---|---|
| 键 | `sha256(原文 + locale + voice + speech_rate + engine_version)` |
| 值 | MP3 字节。`en-US` 用 `betty`，`en-GB` 用 `emily`。倍速 `0.5 / 0.75 / 1.0` 对应阿里云 `speech_rate` `-500 / -167 / 0` |
| 命中 | 同一进程内再次点读同一句、同一倍速，不再请求阿里云 |
| 失效 | 进程退出即丢。多进程不共享。未配置、超时、超过 300 字或供应商失败不写入缓存 |
| 删除 | 没有音频文件可删。删 Ward 只删教学卡行 |

`engine_version` 当前为 `aliyun-isi-tts-v1`。更换音色或倍速映射时改这个版本，旧缓存自然失效。

---

## 四、核心业务流程与时延架构

### 4.1 今日任务完成即时分析与双轨对比渲染时序

```mermaid
sequenceDiagram
    autonumber
    actor Ward as 学生 (Ward App)
    participant API as FastAPI Gateway
    participant Redis as Redis (Queue & Cache)
    participant Worker as Celery Worker
    participant OSS as 阿里云 OSS
    participant VLM as Qwen3-VL 视觉模型
    participant DB as PostgreSQL 16
    actor Parent as 家长 (Guardian App)

    Ward->>API: 1. 完成全部学习任务，点击「完成今日学习」
    API->>Redis: 2. 派发每日计划分析任务 (schedule_id, ward_id)
    API-->>Ward: 3. 立即下发盲评界面 (状态锁闭，无客观数据)

    par 前端：学生 30 秒轻量盲评
        Ward->>Ward: 勾选体感心情、自感卡点与收获
    and 后端：并发推理与时序平滑 (P90 < 20s)
        Worker->>DB: a. 拉取该 DailySchedule 下所有 Tasks 关联的 Frame 记录 (200~400帧)
        Worker->>VLM: b. 并发批量调用提取 structured_fields (带图片临时只读URL)
        VLM-->>Worker: c. 返回手部动作、桌面物品、在座姿态
        Worker->>DB: d. 写入 structured_fields & frame_predictions
        Worker->>Worker: e. 分类层加权 + 滑动窗口时序平滑 + 片段归并
        Worker->>DB: f. 写入 behavior_segments (关联 schedule_id)
        Worker->>Worker: g. 交叉比对伴学答疑日志，生成卡点归因与锦囊
        Worker->>DB: h. 预生成 dual_track_reports (关联 schedule_id, status='ready')
        Worker->>Redis: i. 标记该 Schedule 分析就绪
    end

    Ward->>API: 4. 提交盲评结果 (SubmitSelfEvaluation)
    API->>DB: 5. 存储 self_evaluations (关联 schedule_id)
    API->>DB: 6. 关联主客观数据，激活 dual_track_reports
    API-->>Ward: 7. 即刻零等待返回双轨对比时间轴与行动锦囊！

    API->>Parent: 8. WebSocket/推送通知：「今日学情洞察已生成」
    Parent->>API: 9. 查看客观事实报告与睡前正向沟通建议 (DialoguePrompt)
```

---

## 五、AI 推理与算法流水线设计

### 5.1 视觉行为特征提取（Stage 1: VLM 物理结构化输出）

为避免视觉大模型在开放域提示词下的幻觉与标签漂移，第一阶段严禁直接输出业务结论（如“走神”或“专注”），而是仅提取**物理世界客观状态**：

```json
{
  "seat_status": "in_seat",
  "body_pos": "leaning_forward",
  "head_orientation": "down_towards_desk",
  "hand_action": "writing_with_pen",
  "desk_objects": ["notebook", "pen", "textbook"],
  "motion_state": "slight_motion"
}
```

> **机位与隐私约束**：摄像设备架设在学生侧后方约 45° 俯拍，取景覆盖书桌、手臂、头顶轮廓，**物理规避正脸**。因此系统坚决不用 `gaze_target`（视线追踪），判别权重聚焦于 `hand_action`（手部动作）与 `desk_objects`（桌面物品）。

### 5.2 轻量规则/加权分类与时序平滑（Stage 2: Classifier & Smoothing）

为了消除单帧瞬时动作与模型偶发抖动带来的噪点，系统通过两步时序滤波算法构建连续的行为时间轴：

1. **多数投票滑动窗口滤波**：设定 5 帧窗口（75 秒），取窗口内频次最高标签平滑孤立单帧噪点；
2. **状态行程归并（Run-Length Merging）**：将连续相同状态合并为 `BehaviorSegment`，小于 1 分钟的碎片片段自动向相邻主导片段吸收。

#### 时序滤波与片段归并算法（精简伪代码）

```text
CLASS TimelineBuilder:
    CONST WINDOW_SIZE = 5        // 75秒滑动窗口
    CONST MIN_SEGMENT_FRAMES = 4  // 最短有效片段 (1分钟)

    METHOD smoothAndMerge(predictions):
        IF predictions IS EMPTY THEN RETURN []
        
        // 1. 滑动窗口滤波平滑单帧
        smoothed = []
        FOR i FROM 0 TO len(predictions) - 1:
            window = getWindow(predictions, i, WINDOW_SIZE)
            smoothed.append(mostFrequentLabel(window))

        // 2. 连续相同状态片段归并
        segments = []
        FOR (label, startIdx, endIdx) IN runLengthEncode(smoothed):
            IF (endIdx - startIdx + 1) >= MIN_SEGMENT_FRAMES OR segments IS EMPTY:
                segments.append(createSegment(predictions, label, startIdx, endIdx))
            ELSE:
                segments.last.mergeWith(predictions, endIdx) // 碎片吸收
                
        RETURN segments
```

### 5.3 伴学启发式引导与作弊拦截网关

引导方式不按轮次或固定等级递进，而是由模型根据这道题实际的推理链和孩子刚才的回答诊断卡点，再选择最合适的下一步；代码只裁决答案保护、内容安全等安全不变量（见 [Tutoring Domain](domain-tutoring.md)）。

```mermaid
graph TD
    REQ[学生发起提问 / 拍照上传题目] --> GUARD{安全拦截网关<br/>Prompt 意图识别}
    GUARD -- "直接要答案 / 代写作业" --> REJECT[不给答案 · 改为点出关键线索或最小的下一步]
    GUARD -- "正常学科求助" --> DIAG{诊断卡点<br/>按题目推理链 + 孩子刚才的回答}

    DIAG -- "不知从何入手" --> A["唤醒概念或方向<br/>'这道题考察的是圆锥曲线的定义，你还记得离心率公式吗？'"]
    DIAG -- "知道方向但没动笔" --> B["拆出一个最小的下一步<br/>'先根据焦点坐标求出 c，试着列出 a, b, c 的方程。'"]
    DIAG -- "做了但有错" --> C["针对性纠错引导<br/>'你看第二步计算判别式时符号是不是搞反了？'"]
    DIAG -- "反复卡在同一处" --> D["换表征 / 拆更小的目标 / 同构的简单例题 / 图示"]
    DIAG -- "孩子给出了完整思路" --> E["帮他核查、指出疑点，不断言对错<br/>是否理解由孩子确认或回答验证性问题体现"]
```

上图中的分支只是常见卡点的示意，不是固定流程：同一道题的各轮可以落在任意分支，也可以反复停留在同一分支，不存在"第几轮必须给什么"。

---

## 六、API 接口规范（RESTful & SSE）

### 7.1 认证与关系管理 (IAM & Bindings)

当前实现采用 `users` 作为身份根、`user_guardians` / `user_wards` 作为角色资料扩展，并以 `guardian_ward_relations` 表示 Guardian 与 Ward 的唯一绑定关系。`ward_invites` 用于 Ward 登录或换机绑定。家庭共管使用独立的 `guardian_ward_invites`。

- `POST /auth/email-code/send`：向邮箱发送一次性验证码，挑战摘要存于 `email_auth_challenges`，校验失败计数存于 `email_auth_failures`；
- `POST /auth/sms-code/send` 使用阿里云 PNVS 生成和发送短信验证码，兑换时检查 PNVS 核验结果。服务端共用两种渠道的挑战、重发和失败次数记录。
- `POST /auth/contact/bind` 由已登录 Guardian 验证另一联系方式后绑定。账号至少有一项联系方式，各自唯一。
- `POST /auth/register`：验证所选联系方式的验证码后注册 Guardian，创建 `users` 与 `user_guardians`，不保存读学密码；
- `POST /auth/login`、`POST /auth/refresh`：Guardian 使用邮箱或短信验证码登录及刷新令牌，令牌记录写入 `refresh_tokens`；
- `GET /wards`、`POST /wards`：Guardian 查询或创建名下 Ward；创建时同时写入 `users`、`user_wards`、`guardian_ward_relations`；
- `GET /guardian-members` 返回本人收到的待确认邀请和孩子关系。创建者可用 `POST /wards/{ward_id}/guardian-invites` 发起邀请，以标准化邮箱或手机号匹配登录账号。受邀人通过 `POST /guardian-invites/{invite_id}/accept` 确认，同一事务内写入 `guardian_ward_relations` 并记录接受时间。
- `DELETE /wards/{ward_id}/guardian-invites/{invite_id}` 取消待确认邀请，`DELETE /wards/{ward_id}/guardian-members/{guardian_id}` 移除成员。成员可用同一路径的 `me` 退出。状态变更以 Ward 行锁串行化，重复接受已消费的邀请不会恢复已撤销的关系。
- `user_wards.owner_guardian_id` 标识创建者，用于共管管理和整份孩子数据清除。历史单绑定档案回填创建者。历史多绑定档案需先核实创建者；日常访问继续由现有绑定处理。
- `POST /wards/{ward_id}/login-invite`：创建一次性 `ward_invites` 登录码；
- `POST /ward-auth/bind`：Ward 使用邀请码绑定，递增 `ward_credentials.session_version` 使旧 Ward token 失效；
- `GET /ward/profile`：Ward 查询自己的资料与已绑定 Guardian。

### 7.2 采集设备接入 (Devices & Frames)

目标拓扑为标准摄像头 + 本地共享网关。采集方式、队列、时间与验收唯一维护于 [采集设计](design-gateway.md)。家庭验证目标已改为人工配置摄像头与 Ward、统一网关认证，无绑定码；新网关接口已实现，协议唯一见 [采集设计 §4.5](design-gateway.md#45-interface云端网关协议)。以下只记录当前 `app/api/v1/device_ingestion.py` 已注册的逐设备认证接口，路径相对部署API根路径；新入口为 `app/api/v1/gateway_ingestion.py`，旧入口保留兼容。

| 接口 | 当前行为（旧逐设备认证方式） |
|---|---|
| `POST /wards/{ward_id}/devices/invite` | Guardian 为已授权 Ward 生成一次性绑定码与逻辑 Device |
| `POST /devices/bind` | 旧采集客户端输入该摄像头绑定码，换取 `device_id`、`device_token` 和采样间隔；`elapsed_realtime` 可省略 |
| `GET /wards/{ward_id}/devices` | 返回已绑定设备及心跳推算的在线状态，当前不包含摄像头采图健康明细 |
| `DELETE /devices/{device_id}` | Guardian 撤销该设备凭证 |
| `POST /frames/upload-url` | 使用该摄像头设备凭证，逐帧申请预签名 URL、OSS key 和上传 headers；当前不是批量接口 |
| `POST /frames` | OSS 上传完成后提交 `oss_key`、UTC `captured_at`；`elapsed_realtime`、`study_session_id` 可省略；按 OSS key 去重 |
| `POST /devices/heartbeat` | 旧采集客户端逐设备每 60s 调用；当前无请求体，只刷新接入存活并返回采样间隔及服务端时间 |

**当前可复用边界**：OSS 存储适配、Frame 模型、可空 StudySession 与既有事实发布基础设施可复用；当前认证和上传请求不能直接接受网关 Token 或由客户端自报 Ward。旧接口维持兼容，新网关接口已并行提供。

**实施范围**：网关认证、摄像头登记、幂等上传预约、Frame 接收、健康上报及数据库迁移，以 [采集设计](design-gateway.md) 的领域与基础设施契约为准；本节不复制其目标字段和协议。新登记写ip_camera，网关时间校验不沿用旧时间改写逻辑；迁移20261101_31已提供并在临时PostgreSQL验证，尚未部署到开发/生产库。

### 7.3 伴学与启发答疑 (Companion & Tutoring)
- `POST /api/v1/companion/tutoring-sessions`：开启某任务的答疑会话；
- `POST /api/v1/companion/tutoring-sessions/{tutoring_session_id}/ask`：流式发起提问（返回 `text/event-stream` SSE，按已提交证据逐步引导）。

#### Ward 实时转写与正式答复朗读

`/ws/asr/transcribe` 接收 16 kHz 单声道 PCM16。使用 `ASR_MODEL=qwen-audio-3.1-asr-flash-message` 时按供应商的句子 ID 修订草稿，松手后等整次任务结束，再发送一次包含原始转写的 `final.text`。普通对话的客户端可在 `start` 中传 `display_transcript: true`，同时将同一音频送入启用原生润色的第二条 ASR 连接。两条连接分别计量，不保存录音。整理结果最多额外等 1.5 秒，超时或失败时仅返回原始转写。旧实时模型仍可通过 `ASR_MODEL=qwen3-asr-flash-realtime` 选用。

`POST /companion/turn` 的 `content` 承载原始转写。可选 `voice_display_text` 仅写入学生答疑消息的展示元数据。路由、导师上下文、发音原句、今日总结及历史逐字引用沿用原始转写。接口兼容历史消息，无需迁移表结构。

`GET /companion/messages/{message_id}/speech` 读取当前 Ward 可见历史中的 Agent 文本回复，排除旧版系统邀请与发音卡，返回 `audio/mpeg`。历史消息投影用 `can_read_aloud` 描述可点读性；请求不能传合成文本。默认使用 `TUTOR_TTS_MODEL=qwen-audio-3.1-tts-flash` 和 `TUTOR_TTS_VOICE=longanhuan_v3.1`，由服务端设置教师语气并过滤 Markdown。封闭公式里的单项负数幂按负号作用范围展开；含其他 LaTeX 公式的回复交给支持公式的 CosyVoice v3 Flash。发音卡沿用独立播放接口。合成使用服务端的百炼凭据，可通过 `SPEECH_TASK_URL` 指定部署地域的双工地址。带 `?stream=true` 时首段合成成功即返回并逐段发送 MP3，播放器取消时关闭上游连接；旧客户端仍可一次获取完整 MP3。

### 7.4 评估与双轨对比 (Evaluations & Reflection)
- `GET /api/v1/evaluations/schedules/{schedule_id}/blind-card`：获取锁闭状态的自评盲评卡片；
- `POST /api/v1/evaluations/schedules/{schedule_id}/submit`：学生提交今日自评，触发双轨对比报告即时就绪；
- `GET /api/v1/evaluations/schedules/{schedule_id}/report`：获取双轨对比报告（主客观时间轴、归因、锦囊与家长沟通话术）；
- `POST /api/v1/evaluations/tips/{id}/adopt`：学生一键采纳行动锦囊进入下次计划。

---

## 七、权限与安全控制（Unified ACL）

服务端摒弃所有多租户与 RLS 基础设施，在 API 依赖项层面统一实行严密收口的权限拦截：

```text
FUNCTION verifyWardAccess(wardId, currentUser, db):
    // 1. 学生身份访问自身资源
    IF currentUser.role == 'ward' THEN:
        IF currentUser.id != wardId THEN THROW 403_Forbidden("越权访问：仅能访问自身数据")
        RETURN wardId

    // 2. 监护人身份访问已绑定学生资源
    IF currentUser.role == 'guardian' THEN:
        isBound = db.hasBinding(guardianId=currentUser.id, wardId=wardId)
        IF NOT isBound THEN THROW 403_Forbidden("未授权：未绑定该学生")
        RETURN wardId

    THROW 403_Forbidden("无权访问")
```

---

## 八、任务队列与定时调度（Celery Pipeline）

```text
┌────────────────────────────────────────────────────────────────────────┐
│                        Celery 队列与 Worker 职能                       │
├─────────────────────┬──────────────────┬───────────────────────────────┤
│ 队列名称            │ 并发与执行模型   │ 职责说明                      │
├─────────────────────┼──────────────────┼───────────────────────────────┤
│ `schedule_pipeline` │ 高并发 (gevent)  │ 今日计划完成即时触发：VLM 并发 │
│                     │ 优先保障 P90<20s │ 解析全部 Task 帧、特征提取、   │
│                     │                  │ 时序平滑、生成双轨复盘报告    │
├─────────────────────┼──────────────────┼───────────────────────────────┤
│ `memory_engine`     │ 低并发 (prefork) │ 每日夜间 01:00：近期事件衰减、│
│                     │ 计算密集型       │ 长期人物画像聚合更新          │
├─────────────────────┼──────────────────┼───────────────────────────────┤
│ `beat_scheduler`    │ 单进程 Beat      │ 60s 心跳离线巡检与推送、      │
│                     │ 定时触发         │ 每日 OSS 90 天到期物理清理    │
└─────────────────────┴──────────────────┴───────────────────────────────┘
```

---

## 九、合规、性能与运维基线

1. **未成年人隐私与存储留存**：
   - 阿里云 OSS 抓拍帧配置生命周期，**90 天到期自动物理销毁**（训练候选集 `training_candidate=true` 豁免）；
   - 伴学问答中上传的草稿与截图片段，**24 小时内物理擦除**；
   - 发音教学卡随 Ward 删除；合成音频只在 API 进程内存中，不落盘；
   - 监护人享有最高“被遗忘权”，支持在 App 端一键彻底注销并清除学生全部记忆与历史档案。
2. **高可用与性能指标（SLO）**：
   - **预签名签发与元数据入库**：P95 < 50ms；
   - **启发式答疑流式首字（TTFT）**：P90 < 1.2s；
   - **会话结束即时分析全流程**：P90 < 20s，P99 < 30s；
   - **采集接入容量**：图片由本地网关直传 OSS，API 仅处理凭证与元数据；具体摄像头数量、心跳和帧登记吞吐量以压测为准，不预设单机容量。

---

## 十、测试策略与目录约定

测试以 Context 的不变量、用例事务边界和 Published Language 为中心，而不是以 ORM 文件或 HTTP
路由数量为中心。各 Context 的业务规则和 Gherkin 验收场景仍以对应的 `domain-*.md` 为唯一事实源；
本节只定义服务端统一的测试边界、目录和执行约定。

### 10.1 核心划分原则

| 测试层 | 验证对象 | 依赖约束 | 典型内容 |
|---|---|---|---|
| `unit` | Aggregate、Value Object、领域服务、纯规则/状态机 | 不启动 HTTP、数据库、Redis、队列或真实模型 | 行为分类与时序平滑、Run 生命周期、信号演进、版本/容量 guard |
| `application` | 单个 Use Case 和 Port 编排 | 使用 fake repository、clock、模型/队列 adapter；不依赖真实基础设施 | 确认计划、应用答疑 Turn、Fact 入账、生成复盘、处理 Companion Turn |
| `integration` | SQLAlchemy repository、PostgreSQL 约束、Outbox、Worker、Alembic | 使用真实 PostgreSQL 与迁移；外部模型/OSS 使用受控 adapter | 唯一/部分索引、乐观锁、事务原子性、投递幂等、重放与升级 |
| `contract` | HTTP/SSE DTO、Integration Event、模型候选和 Workflow Outcome Schema | 可使用 TestClient 与 fake adapter；不校验模型文案质量 | `LearningFactRecorded.v1`、SSE sequence、请求/响应兼容、候选校验 |
| `e2e` | 少量跨 Context 的用户业务闭环 | 完整应用与真实数据库；模型、OSS、推送均使用稳定测试替身 | 抓拍至报告、计划至学习、答疑至记忆、Guardian/Ward ACL |

单元测试只验证业务行为，不因实现方式（SQLAlchemy、FastAPI、Celery 或 LangGraph）改变而重写。
应用层测试验证一次命令的授权、幂等、调用顺序和可观察结果，但不重复验证数据库自身能力。
数据库唯一约束、部分索引、事务隔离和迁移必须由 PostgreSQL 集成测试覆盖；SQLite 可用于快速测试，
但不得作为该类测试的替代品。端到端测试只保留高价值纵切，不断言内部表结构或私有调用顺序。

所有模型输出均视为不可信候选：测试应验证 `OutputValidator` 对候选的接受、降级或拒绝，
不得依赖真实模型生成的具体措辞。测试中的时间、UUID 和随机数必须可控；跨进程投递必须可重放。

### 10.2 目录结构

```text
duxue-server/tests/
├── unit/
│   ├── behavior/              # 分类器、平滑与片段归并
│   ├── companion/             # Thread / Run 状态机、路由、fencing
│   ├── planning/              # 草稿、排程约束
│   ├── study/                 # 学习/答疑 Aggregate 与 Policy
│   ├── evaluation/            # 自评、报告版本
│   ├── memory/                # Episode、Signal、Profile 投影规则
│   └── identity/              # 纯 ACL / Token 规则
├── application/
│   ├── companion/
│   ├── planning/
│   ├── study/
│   ├── evaluation/
│   └── memory/
├── integration/
│   ├── db/                    # Repository、约束、并发与查询
│   ├── outbox/                # 投递、去重、死信与重放
│   ├── workers/               # Celery task 到 Application Use Case
│   └── migrations/            # 空库升级与既有库增量升级
├── contract/
│   ├── api/                   # REST DTO、状态码与 ACL 边界
│   ├── events/                # LearningFactRecorded 等 Published Language
│   └── ai/                    # Candidate / Outcome / ContextSpec Schema
├── e2e/                       # 独立、短小的关键纵切
└── support/
    ├── factories.py           # Guardian、Ward、Task、Fact 等构造器
    ├── fakes.py               # ModelGateway、Dispatcher、OSS、Clock 等替身
    └── assertions.py          # 领域专用断言
```

现有扁平测试可渐进迁移：`test_classifier_rules.py` 和 `test_domain.py` 优先归入 `unit/behavior/`；
`test_companion_runtime.py` 按 unit、application 和 integration/outbox 拆分；大型
`test_e2e.py` 按一条业务闭环一个文件拆分。统一以 `pytest` 运行，已有 `unittest.TestCase`
可在迁移期间继续被收集。

### 10.3 各 Context 的重点覆盖

| Context | 必须覆盖的不变量与失败路径 | 重点集成/契约覆盖 |
|---|---|---|
| Companion Orchestration | Thread version、唯一 focus、Run 生命周期、Handoff、迟到 Outcome fencing、传输断开不等于取消 | `command_id` 重放、SSE sequence 唯一、Checkpoint 兼容与恢复 |
| Planning & Scheduling | 未确认不得写正式日程、任务归属、容量/时间冲突、基准版本冲突、确认幂等 | `draft_id + confirmation_id`、日程/任务/Outbox 原子提交 |
| Tutoring | 关闭后不得追加、直接索答/代写降级、不合规 patch 拒绝、提示/工具预算、Fact 产生条件 | 工具 ACL/超时降级、关闭 Fact 的可靠投递 |
| Evaluation & Reflection | 盲评不泄露客观结论、Evidence Snapshot 锁定、报告只追加版本、行动采纳才产生 Fact | 迟到证据生成 supplement、报告/证据版本兼容 |
| Memory & Understanding | Fact 来源四元组去重、Episode 必须“关闭 + 有效互动”、独立 Episode 才能晋升、反证立即 challenge、Profile 只投影 active long-term Signal | 数据库 identity 约束、顺序/重放/死信、Profile 全量重建 |
| Behavior Analysis | 物理字段分类优先级、滑窗边界/同票、空输入、碎片吸收、异常时间间隔 | YAML 规则加载、帧/片段持久化与查询 |
| Identity & Device | Ward 只能访问自身数据、Guardian 只能访问已绑定 Ward、陌生 Guardian 必须拒绝、邀请码与 Token 失效 | JWT、绑定关系、帧归属、心跳及预签名元数据契约 |

每项强一致不变量至少具有：一条成功路径、一条拒绝路径，以及一条重复命令、并发冲突或迟到事件路径。
领域文档新增或修改 Gherkin 验收场景时，必须同步增加对应测试；该测试是该场景实现完成的退出条件。


## 轻量任务与专注挑战物理映射（2026-11-03，迁移32）

产品事实源：[计划 PRD](../product/prd-schedule.md)；领域契约：[Planning](domain-study.md)、[Study Sprint](domain-study.md#24-sprint主动专注挑战已实现待验收)。本轮实现待验收，未对开发/生产库自动执行迁移。

| 表 / 字段 | 物理契约 |
|---|---|
| tasks.duration_kind / duration_source | 可空 String(30)，区分 completion_estimate / timebox 与来源；planned_minutes 沿用可空字段，不回填旧记录 |
| study_sprints | UUID 主键，Ward/可选 Task/StudySession 外键；主题、目标秒数、创建/实际开始/可选约定起点、累计秒数、active_since、JSON区间、状态/结束原因、通知领取标记与乐观版本 |
| study_sprints 约束 | 正目标秒数、累计在0至目标内、状态闭集；同一 Ward 的 active/paused 由部分唯一索引 uq_sprint_live_ward 保证至多一轮 |
| study_sprint_commands | UUID 主键、Ward、command_id、请求fingerprint、结果JSON；uq_sprint_command(ward_id,command_id) 确保幂等，重复ID不同内容409 |

迁移 `20261103_32` 在既有31版之上新增以上列/表，并将旧 active PlanDraft 标为 superseded、推进版本，防止旧卡按新语义确认。保留旧 Task、DailySchedule、StudySession；回退只删除本迁移新增的表/列，旧草稿不会重新获得确认权限。

API：`GET /sprints/current`；`POST /sprints` 明确 create（现在开启）或 prepare（仅准备）；`POST /sprints/{id}/commands` 承接带 command_id/expected_version 的 start/pause/resume/end/cancel/claim_notice。任务按需操作使用 `POST /assignments/{id}/commands`，兼容旧会话端点；执行区间由服务端计时，不信任客户端累计秒数。

Sprint 命令以 Ward 行锁串行化，行/幂等回执同事务；轮次到时由读取恢复和15秒 Celery维护共同核算，通知仅通过前台安全点最多领取一次，60秒后不强制补弹。到时不触发任务完成或原会话结束；任务完成声明单独记录 `TaskCompletionDeclared.v1`，无会话时计时为空。

数据清除先删除 Sprint 命令回执与 Sprint，再删除关联 Task；携带 Ward 路由的 Outbox 也清除，避免清除后重放完成声明。已有 Sprint 或学习记录的 Task 不允许物理删除。


## Guardian 推导记录查询（迁移33）

领域契约归 [Tutoring](domain-tutoring.md#guardian-逐题推导记录查询)，UI 归 [App](design-app.md#guardian-报告首页已实现)。新增 `20261104_33`，前序为 `20261103_32`；用户授权后测试库已升级至33，生产库未迁移。

`tutoring_messages.problem_id` 为可空 UUID FK 至 tutoring_problems，命名 fk_tutoring_message_problem，带索引；`evidence_kind` 为可空 String(20)。旧消息全部保留空关联，无数据回填，原正文不改写。升降级保留原题目与对话，回退只删除新列、外键及索引。

Query 由 `app/application/queries/tutoring_evidence.py` 承接，鉴权由 Guardian API 检查当前绑定关系；查询仅读已持久化且已展示的教学片段，不触发模型、不创建学习事实、不解锁答案。详情按需读取，客户端展开前不下载正文。账号清除按消息 → 题目 → 答疑会话顺序删，避免外键阻塞；不新建凭证副本或后台重建任务。

### Task约定提醒增量（2026-11-04）

Task可空列`end_reminder_mode: varchar(20)`由迁移`20261104_34`加入；历史默认NULL，不补造提醒授权。规则与持久化边界唯一归属[Planning约定提醒](domain-study.md)。测试库已从33升级至34并完成本轮回归；生产库尚未执行此迁移，后台通知等现场验收边界见进行中spec。


## 近实时观察物理映射（2026-11-12，迁移35）

概念与运行契约由 [Behavior §十](domain-behavior.md#十实现与运行状态2026-11-12) 维护。`20261112_35_behavior_observation` 接续34，新增 `frames.assignment_revision`（可空，不猜测旧帧归属），并新增以下物理表：

| 归属 | 表 |
|---|---|
| 采集证据 | `evidence_sequence`、`accepted_evidence` |
| 观察运行 | `observation_settings`、`observation_windows`、`observation_interpretations`、`observation_jobs`、`observation_cursors` |
| 观察交付 | `observation_days`、`observation_revisions`、`support_assessments`、`observation_consumer_inbox` |
| Study / Companion | `help_offer_budgets`、`help_offers`、`support_channels`、`support_receipts` |
| Evaluation | `reflection_reports`、`reflection_report_versions`、`guardian_report_inbox` |

接收计数器在接收事务中行锁分配，避免数据库 sequence 先分配后乱序提交导致高水位漏消费。观察和报告版本只追加；配置 generation 隔离旧任务。用户数据删除先停用并递增 generation，再删除派生表及证据，保留停用设置作为在途任务围栏。报告来源向量存于不可变版本内，收件索引与报告同事务，不另建冗余报告证据表。
