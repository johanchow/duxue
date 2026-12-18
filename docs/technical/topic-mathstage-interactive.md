# 读学系统 — MathStage 全学科互动创作与交互引擎专题设计

> 状态：统一演进设计（v3.0 · 2026-12-18，合并原版 v2.3 运行时/修订规范与通用教育互动创作 v2 方案）  
> 归属域：`ArtifactWorkspace` 渲染、沙箱与互动创作基础设施子域（`Duxue MathStage Runtime`）  
> 实现进度：2026-12-17 已落地原生 Web 单一主路径、Playwright 真交互烟测、公转 SVG 专项检查、学生自由探索互动创作、统一版本管理及双端 `mathstage:read` 单次画面追问；通用 `ContentBaseline` / `Grounding` 条件分支、关联受保护任务的动态演示及 Phase 2A 锚点局部修订仍属目标设计。  
> 关联：[ArtifactWorkspace Domain 设计](domain-artifact-workspace.md) · [前端统一架构设计](ARCHITECTURE-frontend.md) · [Agent 与 Workflow 配置](design-agent.md) · [沙箱与原语注入实现](../../duxue-server/app/infrastructure/media/html_sandbox.py)

> [!IMPORTANT]
> **【必读 · 核心需求目标】**
> 1. **从想观察、操作和理解的现象出发（双端统一创作）**：既支持教师/家长讲题与改题演示，也支持学生自由探索科学原理（如「如果地轴不倾斜，还会有四季吗」）。有具体待求条件时按需调用 `ProblemSolving`；探索原理、重现过程或比较假设时直接使用可信材料、学科规律与计算模型，无需编造题干与标准答案。
> 2. **K12 讲解与解题过程清晰**：分步演播从第 0 步初始条件出发（绝不初始态剧透），每步粒度清晰、有因果动效（如割补平移、旋转 180° 拼合、辅助线渐显），口语化讲解与公式/数值严格服从核验基线。
> 3. **真正可交互（类 GeoGebra 实时体验）**：支持画布直接操作（拖几何顶点/动点、移物体/滑片）及按知识点从 11 类标准交互枚举中选用实时控件，操作后图形、几何/物理关系与公式读数**立刻同步实时生效**，并配备一键复位。
> 4. **科学正确性与诚实边界**：运行正常不等于科学正确，禁止让生成脚本同时充当计算来源与唯一裁判；区分可核验的定量模型与原理示意模型，核心动画关系按可观测性验证，无法验证时明示适用范围。
> 5. **高首通率与工程简洁（标准 Web 生态唯一主路径）**：优先使用 LLM 预训练最熟练的**标准 Web 生态（原生 SVG / Canvas 2D + 原生 HTML 控件 + Pointer Events + Three.js + KaTeX）**，不再维护双套实现路径，严禁强迫模型编写冷门库（如 JSXGraph）或重型私有 DSL；动态交互课件默认走强模型路径。
> 6. **精准局部修订、防冲突与阅读态可视化对比（类 Cursor 迭代体验）**：圈选元素与纯自然语言共用 `Target × Operation × WriteBoundary` + 5 类类型化补丁（Typed Ops）与原始源码区间 `[start, end)` 替换（严禁局部失败静默整页重写），配合 `parent_version_id` 版本树、写时事务基线复核、非全屏布局可见性门禁与阅读态三层可视化 Diff。
> 7. **视图清晰、安全隔离与受控追问**：课件主体去冗余标题，动画演示与完整解析经显式模式切换栏切换；双端复用离线零外网 CSP 沙箱容器，按受众经 `Delivery → Presentation` 交付，追问时仅按需拉取一次已登记参数快照，不记录连续操作轨迹。

> **命名说明**：沿用历史代码与容器标识 `MathStage`（`MathStageHost`、`mathstage-*.js`、`runtime_libs`、`interactive_courseware`）保持兼容，沿用 [DDD 分层](ddd-overview.md#五layered-architecture-map) 与 [ArtifactWorkspace](domain-artifact-workspace.md)，不新增实验领域、顶层 Goal、独立 Delivery 实体或按学科划分的工作流。

---

## 一、架构演进与增强版四层技术架构

### 1.1 实践复盘（为什么收敛到单一标准 Web 主路径 + 双端通用创作）
1. **放弃 v1.0 双轨私有内核**：v1.0 曾尝试维护轨 A（JSXGraph + `board-v1` + 声明式私有 DSL `BoardSceneSpec`）与轨 B（`mathstage-reactive` 强制私有控件工厂），并由轻量规划模型提前编造跨阶段 `learning_actions`，导致冷门库语法摩擦高、跨阶段 ID 死绑乒乓修复、动态交互误走小模型快路径。v2.0 起收敛为**单一标准 Web 主路径**。
2. **突破“唯解题起点”与成人单端限制**：原版 v2.3 默认先跑 `ProblemSolving`，导致无题面科学探索易失败且 Ward 端链路未通。v3.0 融合通用教育互动创作能力：将 `ProblemSolving` 降为按需 `Grounding` 分支，泛化出 `ContentBaseline`，并在四层骨架上补齐 **RolePolicy 前置保护分流**、**沙箱与宿主共用的只读状态契约（`stage_state`）** 以及 **`Delivery → Presentation` 受众交付链路**。

### 1.2 结构增强版「四层技术架构图」

```mermaid
flowchart TB
    subgraph L4["④ 教学消费、受众交付与安全容器层（Guardian Web / Flutter App）"]
        direction LR
        DELIV["Delivery · 授权与受众投影<br/>(成人授课复核 / 学生自学独立授权)"]
        PRES["Presentation · 展示副本组装<br/>(统一主题 · 复核绑定最终展示)"]
        HOST["双端隔离容器<br/>Web: MathStageHost (iframe sandbox='allow-scripts')<br/>App: WardStagePage / webview_flutter<br/>看门狗 (10s启动/7s心跳) · 容器外静态降级"]
        DELIV --> PRES --> HOST
    end

    subgraph L3["③ 标准交互规范层（平台协议 · 非私有框架）"]
        ENUM["11 类标准 K12 交互枚举选单<br/>参数/图层: slider · toggle | 演播: stepper(第0步不剧透) · playback<br/>直操: drag_point · drag_on_path · drag_handle (data-draggable)<br/>微交互: hotspot_select · predict_verify · preset_state · reset_all(标配)"]
    end

    subgraph L2["② 内容创作、门禁与精准修订层（Admin Workflow: interactive-courseware + Application）"]
        direction TB
        GATE_PRE["【结构增强 A】RolePolicy 前置保护分流<br/>校验角色/材料权/受保护任务 → 自由探索放行 · 受保护任务隔离"]
        subgraph WF["创作与修订核心管线"]
            direction LR
            PLAN["Plan & 条件 Grounding<br/>设计变量/观测量 · 渐进披露选原语<br/>按需调用 ProblemSolving/检索/计算"]
            AUTH["Author / Typed Ops 局部修订<br/>仅 arith 可走 author-fast<br/>动态 2D/3D 一律走强路径 (24K上限)<br/>源码区间 [start,end) 精确替换"]
            REV["分级 Review & 4级自愈<br/>实现错→回 Author | 依据错→回 Grounding<br/>区分定量核验 vs 原理示意 · 诚实标 DeliveryGrade"]
            PLAN --> AUTH --> REV
        end
        GATE_PRE --> WF
    end

    subgraph L1["① 底层离线运行与沙箱底座（Infrastructure · html_sandbox.py + vendor/）"]
        direction LR
        WEB["默认主路径: 标准原生 Web<br/>SVG / Canvas 2D · HTML 控件 · Pointer Events<br/>严格零外网 CSP (default-src 'none')"]
        LIBS["按需离线扩展库 (runtime_libs)<br/>katex(+mhchem) · three · arith<br/>physics · chem · 静态 geom"]
        SB["Playwright 真交互沙箱<br/>静态安检 · 非白屏首屏图<br/>原生 DOM 烟测 · pageerror 堆栈<br/>公转 SVG 等专项几何采样"]
    end

    STATE[["【结构增强 B】共用只读状态契约 (stage_state.py + mathstage-state.js)<br/>作者仅声明一次 data-dx-param / data-dx-model<br/>• 下行供沙箱采样验真值/几何方向  • 上行供宿主追问时单次拉取快照 (mathstage:read)"]]

    WF -. "Prompt/Payload 注入 11 类规范" .-> ENUM
    AUTH --> WEB & LIBS
    WEB & LIBS --> SB
    SB --> REV
    REV -->|"PublishArtifactVersion (CAS)"| DELIV

    WEB & LIBS --- STATE
    SB <-->|"采样与向量校验"| STATE
    HOST <-->|"追问单次拉取 (250ms MessageChannel)"| STATE
    HOST -. "【结构增强 C】stage_observation 回流当轮对话上下文" .-> GATE_PRE
```

### 1.3 四层职责与代码落点

| 层次 / 增强模块 | 建设方与定位 | 核心职责与代码入口 |
| :--- | :--- | :--- |
| **① 底层运行与沙箱底座** | 平台方（Infrastructure） | 离线安全 CSP、标准原生 Web 能力 + 按需内联 `vendor/` 扩展库、Playwright 真实交互烟测与几何采样。入口：[`html_sandbox.py`](../../duxue-server/app/infrastructure/media/html_sandbox.py)、[`html_anchors.py`](../../duxue-server/app/infrastructure/media/html_anchors.py)、[`html_sandbox_executor/server.py`](../../duxue-server/html_sandbox_executor/server.py) |
| **② 内容创作与改题修订** | 平台方（Admin Workflow + Application） | 前置 `RolePolicy` 保护分流、条件化 `Plan / Grounding`、分级生成、局部 Typed Ops 修订、分级审核与版本提交。入口：[`education_workspace.py`](../../duxue-server/app/application/capabilities/workspace/education_workspace.py)、[`companion_coordinator.py`](../../duxue-server/app/application/agent_entry/companion_coordinator.py)、[`mathstage_workflow.py`](../../duxue-server/app/application/capabilities/courseware/mathstage_workflow.py)、[`ward_stage.py`](../../duxue-server/app/application/commands/ward_stage.py)、[`ward_artifacts.py`](../../duxue-server/app/application/commands/ward_artifacts.py) |
| **③ 标准交互枚举选单** | 平台方规范（软协议） | 用 11 类标准 K12 交互枚举统一规范触控体验，同步注入 Prompt / `interaction_guidelines` 与沙箱 DOM 探测规则，避免退化为静态 PPT |
| **④ 教学消费与受众交付** | 服务端查询 + 双端前端 | 先经 [`artifact_delivery.py`](../../duxue-server/app/application/queries/artifact_delivery.py) 与[产物表现层](design-server.md#产物表现层)完成受众投影与展示组装，再由 Web [`MathStageHost.tsx`](../../duxue-web/src/renderers/MathStageHost.tsx) 与 Flutter [`ward_stage_page.dart`](../../duxue-app/lib/features/artifact/ward_stage_page.dart) / [`delivery_page.dart`](../../duxue-app/lib/features/artifact/delivery_page.dart) 离线隔离渲染 |
| **共用只读状态契约** | 跨 ①↔④ 基础设施 | [`stage_state.py`](../../duxue-server/app/infrastructure/media/stage_state.py) 从不可变源码解析登记表，组装时注入 [`mathstage-state.js`](../../duxue-server/app/infrastructure/media/vendor/mathstage-state.js)，统一服务沙箱科学采样与 [`stage_observation.py`](../../duxue-server/app/application/queries/stage_observation.py) 当轮画面追问 |
| **领域模型与持久化** | Core Domain | 沿用 `EduArtifact`、`ArtifactVersion` 与 `interactive_courseware` 类型标识，由 [`domain-artifact-workspace.md`](domain-artifact-workspace.md) 统一管理版本链、并发 CAS 与发布不变量，`Tutoring` 保留教学权限与答案保护 |

---

## 二、端到端核心数据流程图与工作流职责

### 2.1 端到端核心数据流程图

```mermaid
flowchart TB
    subgraph S1["阶段 1 · 统一入口与前置保护分流"]
        direction LR
        U["学生 / 教师 / 家长"] --> A["统一教育 Agent (主对话)"]
        A -->|"直接解释"| R["普通对话回复"]
        A -->|"需要制作 / 修订"| P["RolePolicy 前置判定<br/>• 身份/材料权限<br/>• 任务保护状态 (protected_thread)<br/>• 科学声明级别"]
        P -->|"已有受保护任务<br/>(当前拦截回辅导 / 目标: 限原理演示)"| GUARD["受保护边界<br/>禁止泄露原题答案"]
    end

    subgraph S2["阶段 2 · 规划、条件依据与生成/修订"]
        direction LR
        PLAN["Plan<br/>确定受众、现象、可操作变量与观测量<br/>方式 A 渐进披露选原语"]
        GND["条件 Grounding (按需)<br/>• 具体求解/改题 → ProblemSolving<br/>• 科学探索 → 材料/检索/确定性计算"]
        BASE["固定本版内容依据<br/>ContentBaseline (兼容旧 VerificationBaseline)"]
        AUTH["Author / Typed Ops 局部修订<br/>生成自包含 HTML + 声明 data-dx-*<br/>(仅 arith 可走 author-fast，余走强路径)"]

        PLAN -->|"已有依据足够 / 原理示意"| BASE
        PLAN -->|"需要求解 / 核实 / 计算"| GND --> BASE
        BASE --> AUTH
    end

    subgraph S3["阶段 3 · 沙箱验货、分级审核与错误分流"]
        direction LR
        SB["Playwright 离线沙箱<br/>1. 静态安检 + 首屏非白屏图<br/>2. 原生 DOM 真交互烟测 + 复位<br/>3. stage_state 专项采样 (如公转 SVG)"]
        REV["分级独立 Review<br/>• 基础内容与受众安全审核<br/>• 定量模型: 独立 Oracle 核对默认/边界/中间值<br/>• 受保护任务: 防泄题审查"]
        ERR{"失败归因"}
        CLARIFY["澄清 / 回退 Grounding<br/>保留上个可用版本 (绝不丢草稿)"]

        SB -->|"通过"| REV
        SB -->|"报错/死滑块/方向错"| ERR
        REV -->|"未通过"| ERR
        ERR -->|"实现问题且有预算"| AUTH
        ERR -->|"依据不足 / 冲突 / 超限"| CLARIFY
    end

    subgraph S4["阶段 4 · 发布、受众交付与画面追问闭环"]
        direction LR
        PUB["PublishArtifactVersion<br/>CAS 校验 · 提交不可变版本<br/>标 DeliveryGrade & verification_scope"]
        DEL["Delivery → Presentation<br/>按角色/受众投影 · 统一主题副本<br/>(成人复核 / 学生独立授权)"]
        UI["Web MathStageHost / App WardStagePage<br/>离线隔离渲染 · 本地交互零上报"]
        ASK["按需画面追问 (可选)<br/>点击「问问当前画面」/ 按住语音<br/>mathstage:read (250ms) 单次拉快照"]

        PUB --> DEL --> UI
        UI -. "仅追问触发一次" .-> ASK
    end

    P -->|"自由探索"| PLAN
    GUARD --> PLAN
    REV -->|"通过 / 安全草稿"| PUB
    ASK -. "stage_observation (仅当轮上下文)" .-> A
```

> 上图描述动态互动作品。静态图文绘本复用创作入口与产物发布协议，按图文形态执行审核，无需启动互动沙箱。

### 2.2 主 Agent 与 Admin Workflow（`interactive-courseware`）

主 Agent 判断直接解释、制作新内容或修订已有版本；主动建议耗时制作时沿用[行动提议与执行授权](domain-conversation.md#行动提议与执行授权)，用户确认前不启动生成。

规划前分别确定两个正交条件：**任务保护**决定能否使用原始材料、是否追加防泄题审核；**科学声明**决定哪些结论需要独立核验。两者互不替代（学生自由探索欧姆定律仍要核对电流读数，受保护任务中的定性示意仍要检查答案泄露）。

演进优先沿用 `edu.interactive_courseware` 与 `interactive-courseware` 对外标识，实际拓扑、Prompt、模型与重试上限遵循 [Admin 配置契约](design-agent.md#配置铁律)，**可在已有节点中完成的判断不额外串联一次 LLM 调用**：

| 逻辑职责 | 何时执行 | 输出或失败处理 |
| :--- | :--- | :--- |
| **Plan** | 每次创建或修订 | 确定受众、现象、允许的操作、可观察变化、命中原语（`PRIMITIVE_CATALOG`）与复杂度分级；仅当缺失信息改变模型选择时追问 |
| **Grounding** | 材料不足、事实待核实或需要求解/计算时 | 从有权读取的材料、可信来源、确定性工具或 `ProblemSolving` 补充依据；存在冲突时先解决冲突 |
| **Author** | 依据明确后 | 生成自包含 HTML、交互说明及静态降级内容（24K 输出上限，超长/格式异常可触发至多 1 次 `compact_mode` 精简自愈）；已有版本优先走局部补丁 |
| **Sandbox** | 每个动态候选版本 | 检查离线安全、首屏与代表性交互（防死滑块/报错带堆栈），按核验目标通过 `stage_state` 追加指定状态采样 |
| **Review** | 动态发布前 | 独立检查内容、适用范围与受众安全，按需追加定量数值、运动方向或防泄题检查；基础审核可合并执行 |
| **Repair** | 可修复且在预算内（`MAX_MODEL_CALLS=6`） | 实现错误修补后重跑预检（沙箱最多修 2 次、审稿最多修 1 次）；依据错误返回依据确认并重生成受影响内容；超限停止 |
| **Publish** | 必经校验通过后 | Application 命令校验所有权、并发 CAS 与核验结果，提交不可变版本；发布到资源库不等于对外分享 |

### 2.3 统一绘本与互动作品的生命周期

学生在对话里提出创作请求，主 Agent 按目标选择图文或互动生成器。两类作品共用 [`EduArtifact` 与不可变版本](../../duxue-server/app/infrastructure/persistence/models.py)，由来源消息打开，保存后进入「我的作品」。App 通过 `/v1/artifacts` 读取、保存、修订、撤销、重做和删除，旧 `/v1/creative-works` 接口保留兼容。互动生成失败不自动换成绘本。
- **图文作品**：沿用 `creative_work`、页面数组和 `WardStoryPage`；单页修订通过 `target.anchor_id` 定位原页，保留其余页面。
- **互动作品**：沿用 `interactive_courseware`；[学生作品命令](../../duxue-server/app/application/commands/ward_artifacts.py)在耗时生成前与提交前校验权限和版本，重复命令不重复发布；App `WardStagePage` 复用学生自学 Delivery，支持语音修订与版本切换。清空对话后已保存作品仍可从资源库打开，临时作品及原对话画面追问失效。

---

## 三、①层技术选型与跨学科原语库

### 3.1 为什么不嵌入 GeoGebra 也不再以 JSXGraph 为主路径？
1. **不嵌入 GeoGebra**：商用协议限制、Java/GWT 全量包达数 MB 且依赖外部 CDN 动态分片加载（违背零外网单文件约束），且客户端 CAS 与重型编辑器已由服务端 `ProblemSolving` 与 AI Agent 承担。
2. **收敛单一标准 Web 主路径**：常规 K12 互动（图形割补平移/旋转拼合、等底等高拖顶点、函数变换、光具座拖蜡烛、电路滑片、滴定曲线）均可通过**原生 SVG / Canvas 2D + 原生 HTML 控件 + Pointer Events**流畅实现，减少冷门库摩擦且包体去掉 925KB JSXGraph 运行时更轻量。历史 `board-v1`、`reactive` 与 `scene_spec.py` 仅保留在 `SUPPORTED_RUNTIME_LIBS` 作只读兼容，**不再进入 `PRIMITIVE_CATALOG` 参与新课件规划**。

### 3.2 跨学科原语库与方式 A 渐进披露

沿用 [`html_sandbox.py`](../../duxue-server/app/infrastructure/media/html_sandbox.py) 的 `SUPPORTED_RUNTIME_LIBS` 与渐进披露机制（`courseware.plan` 仅从活跃 `PRIMITIVE_CATALOG` 挑选原语，仅将命中原语的精简 API 卡片注入生成上下文）：

| `runtime_libs` ID | 状态 | 路由与核心定位 |
| :--- | :--- | :--- |
| **原生 Web（空库或仅 `katex`）** | **默认主路径** | 2D 动态几何/面积推导/函数变换/动点/跨学科动画：直接用原生 SVG/Canvas 2D + 原生 HTML 控件 + Pointer Events（强路径 `courseware.author`） |
| `katex` | **活跃** | 数学公式与化学方程式（内置 `mhchem` 扩展 `\ce{...}`） |
| `three` | **活跃** | 立体几何、3D 截面、空间向量或 3D 分子/天体交互模型（强路径） |
| `arith` | **活跃** | 确定性算术竖式（`longDivision`/`verticalMul`/`verticalAddSub`）、分数条、数轴（**唯一允许走快路径 `author-fast` 的确定性模板**） |
| `physics` | **活跃** | 受力分析图、串并联电路与欧姆定律仪表、凸/凹透镜光路图（支持拖动物体与 $F/2F$ 吸附） |
| `chem` | **活跃** | 化学发生与集气装置、1–20 号原子/离子结构、酸碱中和滴定 pH 曲线 |
| `geom` | **活跃（仅静态）** | 条件完全固定的纯静态 2D 几何/函数参考配图；动态 2D 交互无需选此项 |
| `board-v1` / `reactive` | **历史只读兼容** | 保留于 `SUPPORTED_RUNTIME_LIBS` 与 `vendor/` 供历史产物回放，不参与新课件规划 |

---

## 四、③层 11 类标准 K12 交互枚举选单与触控规范

为避免课件退化为静态翻页 PPT 或出现移动端不可用的怪异手势，所有动态交互课件均按知识点特点从以下 **11 类标准交互枚举**中选用组合（已同步注入 `interaction_guidelines` Prompt 与沙箱 DOM 探测规则，可拖动手柄统一标注 `data-draggable="true"`）：

| `kind` 枚举值 | 交互形态 | 典型 K12 场景 | 实现与触控规范 |
| :--- | :--- | :--- | :--- |
| `slider` | 连续/离散参数滑块 | 函数系数 $a,b,c$、底/高、焦距 $f$、电阻 $R$、地轴倾角 | 原生 `<input type="range">`，`input` 事件实时重绘图形与读数 |
| `toggle` | 布尔图层/开关 | 辅助线显隐、受力正交分解、光路虚像、动点轨迹 | 原生 `<input type="checkbox">` 或切换按钮，实时显隐图层 |
| `stepper` | 教学分步控制 | 竖式计算、割补推导、几何证明、生物过程步骤 | 上一步/下一步/步骤指示，**第 0 步默认不剧透** |
| `playback` | 时间轴播放控制 | 割补平移/旋转 180°、动点运动、公转、抛体/碰撞 | `play` / `pause` / `step` / `requestAnimationFrame` 平滑过渡 |
| `drag_point` | 平面自由拖拽点 | 拖动三角形/多边形顶点、向量终点 | Pointer Events + `setPointerCapture` + `touch-action: none` + `data-draggable="true"` |
| `drag_on_path` | 路径约束动点 | 沿平行线/线段/圆/轨道滑动观察变与不变 | 拖动实时投影回合法路径 + `data-draggable="true"` |
| `drag_handle` | 1D 轴/角度/滑片拖拽 | 光具座拖蜡烛、滑动变阻器滑片、调斜面倾角 | 轴向/角度约束 + 临界点吸附（如 $u=2f$）+ `data-draggable="true"` |
| `hotspot_select` | 分层结构点击探索 | 细胞器解剖、化学实验仪器说明、电路元件高亮 | 点击/聚焦高亮 + 详情卡片联动 |
| `predict_verify` | 猜测—验证微交互 | 先拖出预测位置或输入预测值，点击验证后比较 | 课堂提问与 Ward 端防泄题启发探索 |
| `preset_state` | 教学关键帧预设 | 一键切至“$u=2f$”“$\Delta=0$”“夏至/冬至” | 一键切换典型临界状态，免手抖调参 |
| `reset_all` | 一键状态重置 | **所有交互课件标配** | 恢复初始参数、顶点位置、步骤与清空轨迹 |

**通用状态与触控规范**：
1. **单一数据源同步联动**：画布拖动与参数控件读写同一状态对象，双向实时同步，禁止两套状态各自维护。
2. **世界坐标与像素解耦**：计算在清晰坐标系执行；SVG `viewBox` 或 Canvas DPR 自动适配 Web 宽屏与 App 竖屏。
3. **移动端触控友好**：可拖拽元素设置 `touch-action: none` 防滚动冲突，命中热区不小于 `36×36px`。

---

## 五、内容依据（ContentBaseline）与科学可靠性分级验证

### 5.1 内容依据与版本管理（目标演进，兼容旧基线）

将 `ContentBaseline` 作为不可变值对象与当前版本绑定，兼容已有求解型 `VerificationBaseline`，避免同一产物出现两套版本链：

| 信息维度 | 用途 | 四季实验示例 |
| :--- | :--- | :--- |
| **事实与来源** | 记录可追溯的事实与授权材料版本，必要时引用 `ProblemSolving` 求解结果 | 地轴相对于轨道面法线的倾角约为 23.44° |
| **假设与适用范围** | 区分真实条件、教学简化与用户设置的反事实条件 | 假设圆轨道，忽略大气折射，比较不同倾角 |
| **约束与可验证关系** | 声明变量、单位、可取范围及独立检查方法 | 固定纬度与公转位置，改变倾角观察正午太阳高度 |
| **可信程度与未核实项** | 标明核验范围，约束交付声明 | 可说明日照几何关系，不能据此预测某城市气温 |

- **兼容旧版**：沿用 `interactive_courseware`、产物 ID、版本号与已有引用；旧版按原基线读取，禁止重算历史摘要或重写版本；私有答案和内部核验记录不得进入学生展示副本。
- **区分操作与修订**：拖动滑块、播放或复位仅改变本次运行状态；保存新假设、改变模型或替换材料才产生新版本。纯布局修订可复用依据，但**仅当平台能证明计算、脚本、数据及交互绑定未变时**才可复用原数值核验（模型自报“仅改样式”不足以跳过），且仍须检查最终展示与受众安全；关系、单位或适用范围改变必须重建依据。
- **失败处理**：未通过沙箱或审核的 HTML 不交付；初次失败仅可展示独立审核通过的静态说明；修订失败保留原可用版本。

### 5.2 科学实验的四档可靠性边界与分级核验

运行正常只能证明交互可用。科学结论须有独立依据，**不能让生成脚本同时提供计算结果和唯一判定标准**：

| 能力范围 | 代表场景 | 交付要求 |
| :--- | :--- | :--- |
| **已有确定性组件** | 力的合成、串并联电路、薄透镜、简化酸碱滴定 | 在组件支持的参数范围内核对读数、单位与图示（回归见 [`test_mathstage_science_primitives.py`](../../duxue-server/tests/unit/tutoring/test_mathstage_science_primitives.py)） |
| **可用现有引擎实现，需逐项验证** | 季节与日照、单摆、月相、细胞分裂 | 数值模型使用独立公式或参考数据；过程演示检查关键阶段、顺序与图文一致性 |
| **教学近似** | 气流、天气系统、分子扩散 | 明示模型假设与省略因素，只解释核验范围内的现象 |
| **缺少可信模型或外部能力** | 任意试剂混合预测、工程级流体仿真、实时仪器采集 | 诚实说明能力边界，不输出伪造的实测数据或精确预测 |

**按实际声明选择核验强度**：
- **定量模型**：核心读数有独立公式、可信参考数据或确定性组件时，必须在**默认值、有效边界值和至少一个中间值**取样，对照独立依据给出的期望值、单位与容差核对实际输出。
- **原理示意模型**：目标为解释方向、顺序、结构或定性趋势且缺少可靠数值依据时，明示“原理示意”及关键简化，保留内容审核与基础交互烟测，不展示未经核实的精确预测，不标记为已通过定量核验。发现已知错误必须修复或移除，不能仅靠改标签放行。

### 5.3 Playwright 沙箱真交互验收与动画科学关系检查

1. **通用原生 DOM 真实交互烟测（`media.script_sandbox_prerun`）**：
   - 首屏无报错 + 非白屏 + 采首屏图后，自动探测并驱动可见控件：`<input type="range">`（至多 3 个，执行 `Home`/`End` 并断言画布或读数确有变化，拦截“死滑块”）、`[data-draggable]` / `[data-ms-drag]`（至多 2 个，连续 Pointer Events 拖拽）、`<input type="checkbox">`（至多 2 个）、分步/预设 `<button>`（至多 3 个）及重置按钮；
   - 捕获任意 JS 错误时附带完整 `pageerror` 函数调用栈回传修复；历史 `board-v1`/`reactive` 产物仍兼容路径垂距、垂足点积垂直度与鞋带公式面积比对。
2. **动画科学关系专项检查（解决“数对但图画反”）**：
   - 仅靠 DOM 读数或首屏截图无法证明任意动画符合科学规律。首批针对有明确观测办法的关键关系接入专项检查（[`html_sandbox_executor/server.py`](../../duxue-server/html_sandbox_executor/server.py)）；
   - 以四季公转为例：在固定观察坐标系中暂停于 `0°/90°/180°/270°` 四个公转位置，读取平台控制 SVG 中实际绘制的地轴两端点并应用 SVG 变换矩阵统一坐标，由南极到北极构造单位向量，断言轴穿过地心、四位置方向偏差在容差（约 `1°`）内，且日地连线方位确实随公转变化；太阳高度数值断言单独执行；
   - 未暴露可靠几何信息的任意 Canvas 或自定义脚本，不采信作者自报方向作为通过依据，应改用可观测简化图或仅呈已审核分步示意。

### 5.4 沙箱与宿主共用的只读状态契约

作者只需在原生控件和实际绘图元素上声明一次。平台从不可变 HTML [解析登记表](../../duxue-server/app/infrastructure/media/stage_state.py)，组装时注入[同一个只读读取器](../../duxue-server/app/infrastructure/media/vendor/mathstage-state.js)（无需作者手写 getter 或埋点；每次返回新对象，修改副本不影响场景）：

| 源码声明 | 本地沙箱检查 | 对话追问可读取 |
| :--- | :--- | :--- |
| `input[type=range/number]`，唯一 `data-dx-param`，有限 `min/max`，可选 `data-dx-unit` | 读取操作后实际值（标识字母开头、仅含字母/数字/下划线、最多 40 字符） | 最多 16 个登记数值；普通 id、文本、重复名、非法单位与越界值不导出 |
| `svg[data-dx-model=orbit]`，标记 `data-dx-sun`、`data-dx-earth` 及南→北直线 `data-dx-axis` | `phase` 滑杆按度定位采样 `0°/90°/180°/270°`，按实际 SVG 变换矩阵校验地轴过地心、方向不变（约 `1°` 内）与日地方位变化，最后恢复滑杆 | 仅返回已登记数值（如 `phase`），不传坐标、DOM 或脚本 |
| 已有历史场景接口 | 适配旧场景结构检查，不可替代图元实测 | 不传旧场景内部对象 |

> 当前几何专项检查覆盖显式登记的固定视角 SVG；任意 Canvas 与三维世界坐标尚无此保证。登记缺失或采样失败的公转模型不通过专项检查。

---

## 六、学生自学、成人授课与单次画面快照追问

**统一生产能力，分别授权。** Ward 仅访问本人有权使用的资源与版本，服务端同时校验角色、所有权、对话可见性与操作权限，严禁借用成人预览接口或伪造授课确认。

### 6.1 规划前确定保护范围

- **当前开放范围（已落地）**：仅开放学生**自由探索**。[`ward_stage.py`](../../duxue-server/app/application/commands/ward_stage.py) 经 `protected_thread()` 校验——已有受保护任务的对话回到辅导流程，该对话中的互动修订同步拦截，主 Agent 的 `standard` 判断不能解除已有保护。制作前先审核请求，复用 MathStage 工作流与学生视图沙箱，并对实际候选内容检查防代写；失败不发布草稿或成人预览。
- **版本诚实标记**：学生原理示意不经成人解题器；`delivery_grade=verified` 表示通过交付检查，`ward_approved=true` 表示通过学生审核，版本同时记录 `verification_scope=principle_demo` 与 `verification_status=low_confidence`，不宣称全量科学定量验证。

| 场景 | 处理方式 |
| :--- | :--- |
| **自由探索（已开放）** | 无相关受保护任务时，执行离线安全、基础交互烟测、独立内容审核及第五节适用科学核验，无需逐状态防泄题扫描 |
| **关联受保护任务（目标）** | 沿用 `Tutoring` 答案保护，优先使用抽象关系或替代数据；审核须覆盖原始材料、脚本与内嵌数据、静态降级、可达步骤与关键控件组合，无法排除泄露时不下发动态版本 |
| **关联不明** | 有受保护任务但引用不清时先澄清或仅用脱离原题的安全示意，绝不凭模型自报“自由探索”解除保护 |

- **成人授课**：沿用[受众交付接口](domain-artifact-workspace.md#受众交付接口)的整份复核，授权与最终展示结果绑定（变更版本或主题后重核）；学生本人自学走独立授权，无需教师先走投屏流程。

### 6.2 追问时由宿主按需拉取一次快照（已落地）

1. **触发**：仅在 App 互动页按住语音追问或 Web 普通对话点击「问问当前画面」时读取一次（语音以按下瞬间画面为准，读取与录音并行，取消即丢弃）。**拖动、播放、切换步骤零主动上报**，不记录连续轨迹，不把拖动次数计为理解进步。
2. **读取**：Web 与 App 向当前隔离 iframe 发送一次 [`mathstage:read`](../../contracts/render/contract.json)，通过新建 `MessageChannel` 专用端口关联响应并于 **250ms 后关闭**（App 外层另用一次性随机令牌绑定原生回调）；严禁开放任意脚本执行、DOM 抓取或连续订阅。
3. **绑定与验权**：宿主绑定对话、产物、确切版本与容器实例，按登记表校验参数名、类型、单位与范围。服务端 [`stage_observation.py`](../../duxue-server/app/application/queries/stage_observation.py) 接收 `stage_observation = {thread_id, artifact_id, version, parameters}`（仅含数值，单位与范围由该版本不可变源码确定），再次校验归属、可见消息、双重核验与 `ward_approved` 标记；快照**只进当轮模型上下文**（`previous.stage_observation`），不作授权、科学真值或理解证据，不写入后续修订原始请求，不复用为成人解题缓存。
4. **失效**：切换对话、版本、作品或关闭页面立即作废待处理请求；超时、无登记控件或异常时照常发送追问，绝不沿用旧值。

---

## 七、圈选式精准局部修订、版本树与阅读态可视化 Diff 协议

> 已落地首版 DOM 块圈选器（[`html_sandbox.py`](../../duxue-server/app/infrastructure/media/html_sandbox.py) Bridge 回传）、版本确认条（接受/回退）与流式墙钟超时兜底。Phase 2A/2B 目标收口以下三项短板：防纯文本 patch 失配静默整页重写、补齐版本树与非全屏布局门禁、补齐阅读态可视化 Diff。

### 7.1 统一修订协议：`Target × Operation × WriteBoundary` 与 5 类 Typed Ops

底层资产保持**标准自包含 HTML / CSS / JS**。无论用户通过**圈选元素**还是**纯自然语言描述**发起修订，均走两阶段协议：**先正交定计划，再打最小切片补丁**。

1. **所见即所写（持久锚点）**：首次入库前由服务端 HTML 解析器（[`html_anchors.py`](../../duxue-server/app/infrastructure/media/html_anchors.py)）注入 `data-duxue-block-id="blk-*"`（顶层块）与 `data-duxue-node-id="node-*"`（段落、单条 KaTeX 公式、独立 SVG 标注）；圈选时高亮真实可编辑粒度，提交携带 `target_block_id`/`target_node_id` 与 `base_version_id`。
2. **Stage 1 · 正交修订计划解析**：
   - `target`（改哪里）：`{ scope: "node" | "block" | "multi_block" | "global", anchor_ids: [...], status: "resolved" | "ambiguous" | "not_found" }`（圈选直接 `resolved`，纯描述由模型读 1–2KB 块/节点索引表语义定位，不靠正则）；
   - `operation`（做什么）：`{ op: "replace_text" | "replace_formula" | "update_css" | "insert_after_block" | "replace_block_html" | "update_block_and_script", intent_status: "clear" | "needs_clarification", clarification_question?: string }`；
   - `write_boundary`（写入边界）：锁定本轮允许写入的源码区间 / CSS 作用域 / 插入点。定位不明或意图不清时**保留原版并提示澄清，绝不过早动手**；同时按第五节规则判定是否需要重建 `ContentBaseline`。
3. **Stage 2 · 最小上下文切片与 5 类类型化补丁（不传整页 HTML）**：

| 补丁类型 | 适用修改要求 | LLM 返回载荷 | 服务端落盘与写入边界 |
| :--- | :--- | :--- | :--- |
| `replace_text` / `replace_formula` | 改文字、改推导表述、改单条公式 | 仅新纯文本或新 LaTeX（禁 HTML/JS） | 解析器定位原始源码 `[start, end)` 直接切片替换，**区外字节零改动** |
| `update_css` | 改全局或指定块浅/深色主题、配色、浮动样式 | 纯 CSS 规则或 `:root` 变量覆盖 | 注入/更新 `<style data-duxue-theme-override="1">`，不动 `<body>` 与 `<script>` |
| `insert_after_block` | 在目标区域后补充 1 问和讲解 | 新增单个 `<section>` HTML 片段（禁 script/style/on*） | 自动分配不冲突新锚点并原子插在目标块源码末尾；涉及新结论须独立复核 |
| `replace_block_html` | 单块卡片重排或局部结构调整 | 目标块内部 HTML 片段（禁 script/style/on*） | 替换目标块源码区间 `[start, end)`，不整页重序列化 |
| `update_block_and_script` | 改交互逻辑或跨块联动 | 目标块 HTML + 关联 `<script>`（及显式 `linked_blocks`） | 服务端复核可写白名单后替换，**强制过 Playwright 真交互与非全屏布局门禁** |

4. **硬禁止规则**：定位失败、意图不明、补丁不合法或依赖不明时**保留原版并显式提示**，**严禁局部请求静默降级为整页生成（`force_full_html`）**。

### 7.2 连续修订版本树、防冲突与阅读态三层可视化 Diff

- **版本树与写时复核**：每版持久化 `parent_version_id`，前端区分 `accepted_version_id` 与 `preview_version_id`，支持 `A → B → C` 连续迭代与精确撤销回 `B`；在**生成完成、推进版本指针的 DB 事务内（`FOR UPDATE`）再次校验基线**，挡住另一标签页基于 `A` 的并发迟到写入。
- **非全屏布局可读性门禁**：在非全屏工作台实际面板宽度下连续执行两次局部修订，断言题面无遮挡、动画/直铺可切换、播放/步进键视口内可见可点、控件驱动后读数更新。
- **三段耗时指标**：按修改类型分层统计定位（Locate）、预览生成（TTLP）与沙箱/复核验证（TTV）的 P50/P95 及意外升级联动比例；仅零脚本风险的纯文本/纯公式开放原位即时预览，后台校验完成后开放「接受」。
- **三层阅读态可视化 Diff**：
  - **文字**：自动滚动聚焦改动块并声明触达范围（`仅修改 1 个区域，其余 N 个区域未改动`），原位高亮与词/句级删增，一键切换「修订对比 / 最终效果」；
  - **公式**：旧公式与新公式均完整排版对照，而非仅标“已更新”；
  - **图形或动画**：固定到同一块、同一步、同一组滑块值并暂停后按住切换（`v_{parent}` / `v_current`）；旧课件无法恢复状态时退化为同一预设静态快照对比。

---

## 八、安全边界、双端兼容与分阶段演进验收

### 8.1 安全边界与双端容器兼容
1. **沙箱隔离零松动**：所有 `vendor/` 脚本以**本地离线内联**方式注入，严格维持 `<iframe sandbox="allow-scripts">`（禁 `allow-same-origin`）与 CSP `default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:;`。
2. **前端 L1–L4 零侵入**：沙箱内部渲染与验收升级对 Web `MathStageHost` 和 Flutter `webview_flutter` 透明；新增宿主通信必须先在 [`contracts/render/contract.json`](../../contracts/render/contract.json) 登记（当前含 `mathstage:ready/size/heartbeat/error/read` 等）。
3. **单文件体积预算**：维持 `MAX_RAW_HTML_BYTES` 上限保护。

### 8.2 分阶段演进路线与验收目标

| 阶段 | 核心交付 | 状态与最低验收条件 |
| :--- | :--- | :--- |
| **Phase 1：原生 Web 主路径 + 原生 DOM 真交互烟测** | 单一原生 Web 主路径、11 类交互枚举、分级路由（仅 `arith` 快路径）、Playwright 原生 DOM 烟测 + `pageerror` 堆栈、初版 DOM 圈选与版本确认条 | **已完成**：K12 回归样例集记录首通率/修复通过率、第 0 步无剧透与历史 `board-v1`/`reactive` 兼容全绿 |
| **Phase 1.5：学生自由探索 + 统一作品协议 + 双端画面追问** | 统一 `/v1/artifacts` 绘本与互动版本管理、`ward_stage.py` 自由探索与 `protected_thread` 拦截、`stage_state.py` + `mathstage-state.js` 公转 SVG 专项检查、Web/App `mathstage:read` 单次追问 | **已完成（2026-12-17）**：双端可创建/修订/撤销/保存并重新打开，连续拖动零上报、追问单次拉快照且迟到不串台，公转 SVG 地轴方向错误被拦截 |
| **Phase 2A：金标准局部修订 + 版本树 + 阅读态 Diff** | 持久锚点注入、`replace_text`/`replace_formula` 源码区间替换（禁静默整页降级）、`parent_version_id` 版本树与事务写时复核、阅读态文字/公式 Diff、非全屏布局门禁 | **当前优先**：`A → B → C` 连续迭代、撤销精确回 `B`、区外源码字节零改动、迟到写入 `409`、记录 TTLP/TTV 的 P50/P95 |
| **Phase 2B：通用 `ContentBaseline` / `Grounding` 解耦 + 分级定量核验 + 完整 Typed Ops** | 无题面探索按需 `Grounding`（兼容旧求解基线）、日照几何与电路独立定量断言、`update_css`/`insert_after_block`/`update_block_and_script` 与动画同态对比、受保护任务动态演示防泄题审核 | **目标规划**：无题图可生成四季演示不拒答；二次函数仍跑求解核验；数字对但地轴方向错拦截；受保护任务防泄题验收通过后开放 |
| **Phase 3：高难多级隐式几何约束按需评估** | 仅在真实业务确认高考/竞赛级多级隐式几何压轴题刚需时，按需评估轻量数值约束求解能力 | **远期按需**：不污染原生 Web 主路径与常规 K12 首通率 |

> **贯穿验收的四季场景**：北纬 40° 固定观察位置，分别切换两次至日与春秋分。地轴倾角设为 0° 时，圆轨道简化模型下四位置正午太阳高度均约 50°；恢复约 23.44° 后，北半球夏至约 73.44°、冬至约 26.56°。学生可观察差异并在追问时自动带上当前参数；若 UI 数字正确但地轴随公转始终指向太阳，仍判定演示错误并拦截。
