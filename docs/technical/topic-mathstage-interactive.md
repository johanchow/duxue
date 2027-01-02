# 读学系统 — MathStage 全学科互动创作与交互引擎专题设计

> [实时讲解技术方案](topic-live-teaching.md)（目标）定义分段控制、音画同步、执行回执与恢复协议。

> 状态：现行统一架构设计（v4.3 · 2026-12-21，整合 v4.2 重构定案、「一种互动课件、两种教学形态」、`StageShell`/`StageKit` 底座、科学核验红线与按错误类型分流修复）  
> 归属域：`ArtifactWorkspace` 渲染、沙箱与互动创作基础设施子域（`Duxue MathStage Runtime`）  
> 实现进度：已落地原生 Web 主路径、`StageShell` + `StageKit Core`（含高阶几何/物理原语与 `kit.timeline`）、双形态 `teaching_mode`（`problem_walkthrough` / `concept_exploration`）、曹冲称象黄金母版路由、宿主原题卡（含全屏浮层）、多态连环图 + 独立科学四态核验 + 假滑块拦截、按 `repair_scope` 分流修复、防配置静默漂移检测（`contract_drift` + Trace 打标）、学生自由探索与双端 `mathstage:read` 单次画面追问。通用 `ContentBaseline`、更多学科积木/黄金母版与 Phase 2A/2B 阅读态 Diff 持续演进。  
> 关联：[ArtifactWorkspace Domain 设计](domain-artifact-workspace.md) · [前端统一架构设计](ARCHITECTURE-frontend.md) · [Agent 与 Workflow 配置](design-agent.md) · [沙箱与原语注入实现](../../duxue-server/app/infrastructure/media/html_sandbox.py)

> [!IMPORTANT]
> **【必读 · 核心原则与不可妥协的红线】**
> 1. **一种产物 · 两种教学形态**：对外保持唯一产物类型 `interactive_courseware`；对内显式设一级正交维度 `teaching_mode`（`problem_walkthrough` 动态讲题 | `concept_exploration` 互动探索），宿主界面、外壳默认体验、Prompt 专项指引与线上验收标准全链路干净分流。
> 2. **壳画算绘分离 · 平台收口确定性**：外壳布局、设计系统、宿主原题卡、自上而下累积推导、拓展状态隔离、世界坐标（y 向上）、高阶几何/物理原语、轻量时间轴与高频黄金母版均收归平台确定性离线代码（`StageShell` + `StageKit Core`），不再让 LLM 每次从零手写 500 行 HTML/CSS/几何变换胶水。
> 3. **分工铁律（高通过率根基）**：**让 AI 负责制作课件，让平台负责生成测试路径，让独立审核负责判断教学与科学正确性。** 彻底下线脆弱的 LLM 手写测试路径协议（`data-dx-path`）。
> 4. **科学正确性与防泄答一票否决**：方向反转、边界造假、物理穿透、可见参数不作用于模型的“假滑块”及学生受保护作业答案泄露均为硬阻断项；**错误动画的截图与静态摘要严禁作为安全降级交付**。
> 5. **线上/离线核验各司其职**：平台通用行为与母版内核靠离线回归一次测透；**每次 AI 新生成的个性化科学内容必须经过当次线上轻量核验**（多态连环图 + 独立多模态 Review），绝不拿历史回归担保新课件正确。
> 6. **按错误类型分流修复与配置防漂移**：语法/样式遮挡走局部补丁（`local_patch`），几何/坐标错整块重写绘制逻辑（`rewrite_logic`），科学模型根本错丢弃坏底稿重建（`regenerate`），母版参数非法回退重装；Admin 配置通过 `LATEST_CONTRACTS` + `contract_drift` + Trace 打标杜绝新架构静默未生效。

> **命名说明**：沿用历史代码与容器标识 `MathStage`（`MathStageHost`、`mathstage-*.js`、`runtime_libs`、`interactive_courseware`）保持兼容，沿用 [DDD 分层](ddd-overview.md#五layered-architecture-map) 与 [ArtifactWorkspace](domain-artifact-workspace.md)，不新增实验领域、顶层 Goal 或按学科划分的工作流。

---

## 一、架构演进与四层平台架构

### 1.1 实践复盘（为什么从“手写整页 HTML”演进到“壳画分离 + 双形态 + 独立科学核验”）
1. **v1.0 → v2.0（收敛标准 Web 主路径）**：放弃冷门库（JSXGraph/`board-v1`）与重型私有绘图 DSL（`BoardSceneSpec`），收敛到原生 SVG / Canvas 2D + HTML 控件 + Pointer Events + KaTeX / Three.js。
2. **v2.0 → v3.x（双端通用创作与按需求解）**：突破“唯解题起点”，将 `ProblemSolving` 降为条件 `Grounding` 分支，打通学生自由探索与双端单次画面快照追问（`mathstage:read`）。
3. **v3.x → v4.x（壳画算绘分离 + 双形态分流 + 科学红线）**：线上复盘暴露出纯手写整页网页的四大结构性痛点——耗时过长（75–225s）、讲题与探索规则混在 13KB 叠罗汉 Prompt 里互相打架（下一步覆盖上一步、拓展滑块混入原题、缺原题图）、盲写 SVG 坐标系与旋转公式频发科学错误（加重船上浮、弹性碰撞假滑块、旋转顶点错位）、手写 `data-dx-path` 测试路径反复导致无谓返工。v4.x 将确定性底座收归平台离线 `StageShell` + `StageKit Core` + 黄金母版库，Prompt 按 `teaching_mode` 瘦身，并落地多态连环图 + 四态科学裁决 + 按错误类型分流修复。

### 1.2 平台四层架构图

```mermaid
flowchart TB
    subgraph L4["④ 外层宿主、受众交付与安全边界（生成代码物理不可触碰）"]
        direction LR
        DELIV["Delivery & Presentation<br/>权限校验 · 受保护答案物理裁剪 · 审核/发布凭证<br/>独立派生重组装 · 讲题宿主原题卡 (/photos + 完整设问)"]
        HOST["双端单层隔离容器<br/>Web: MathStageHost (iframe sandbox='allow-scripts')<br/>App: WardStagePage / webview_flutter<br/>看门狗 (10s启动/7s心跳) · 全屏悬浮原题卡"]
        DELIV --> HOST
    end

    subgraph L3["③ 统一交互壳 StageShell 与正交交互范式（平台托管 · 1 份跨端实现）"]
        SH["四层正交模型: teaching_mode × grounding_mode × L1 × L2 × 11类原语<br/>• problem_walkthrough (讲题壳): 顶栏三视图 · 自上而下累积推导 · 切问保进度 · 拓展隔离<br/>• concept_exploration (探索壳): 纯净舞台 · 真实变量联动 · 境界未定义 · 一键复位<br/>单层 iframe 内轻量工程护栏 (__MATHSTAGE_SHELL_INTACT__)"]
    end

    subgraph L2["② 内容编排、三档路由、科学核验与分流修复（Admin Workflow: interactive-courseware）"]
        direction TB
        GATE_PRE["RolePolicy 前置保护分流（自由探索放行 / 受保护任务隔离）"]
        subgraph WF["创作与修复闭环"]
            direction LR
            PLAN["Plan (plan.v7) & 条件 Grounding<br/>输出 teaching_mode · grounding_mode · template_id · L1/L2<br/>按需调用 ProblemSolving / 命中黄金母版直出"]
            AUTH["Author (author.v4) / 分流 Revise (revise.v4)<br/>默认 runtime_libs=['kit','shell','katex']<br/>仅写 ~150-250 行 compute/draw · 局部补丁/整块重写/重建"]
            REV["独立科学审核 (review.v3)<br/>多态连环图 + 确定性断言 · 四态裁决<br/>输出 repair_scope: local_patch | rewrite_logic | regenerate"]
            PLAN --> AUTH --> REV
        end
        GATE_PRE --> WF
    end

    subgraph L1["① 底层离线底座 StageKit Core + 黄金母版 + Playwright 沙箱"]
        direction LR
        KIT["StageKit Core (mathstage-kit.js)<br/>世界坐标 (y向上) · world.polygon/line/arrow<br/>几何/物理原语 (midpoint/rotatePoints/orderCCW/vec*)<br/>kit.timeline (seek/播放) · kit.undef/pending (NaN硬阻断)"]
        TPL["黄金母版库 & 离线扩展库<br/>buoyancy_caochong 等已测母版 (联合参数校验)<br/>katex(+mhchem) · three · arith · physics · chem"]
        SB["Playwright 线上轻量沙箱<br/>静态安检 · 平台自动探控件外部画布/读数变化<br/>假滑块拦截 · 探索拒纯翻页 · timeline.seek 拼 2–4 帧连环图"]
    end

    STATE[["Stage Observation v2 (stage_state.py + mathstage-state.js + stage_checks.py)<br/>data-dx-param / data-dx-output / data-dx-model / 可选 data-dx-checks<br/>下行供沙箱对照采样 · 上行供宿主单次快照追问 (mathstage:read · 250ms)"]]

    AUTH --> SH
    SH --> KIT & TPL
    KIT & TPL --> SB
    SB --> REV
    REV -->|"PublishArtifactVersion (CAS)"| DELIV
    KIT --- STATE
    SB <--> STATE
    HOST <-->|"仅追问触发一次"| STATE
    HOST -. "stage_observation 仅进当轮上下文" .-> GATE_PRE
```

### 1.3 隔离与安全边界（明确不建嵌套双层 iframe）
- **强物理安全边界（服务端 + 现有 `<iframe sandbox="allow-scripts">` 外层宿主）**：权限判定、审核与发布凭证、受保护作业答案裁剪、原题图授权读取、独立派生重组装与渐进交付控制，全部留在生成代码物理不可触碰的边界之外。
- **内部界面完整性（单层隔离内的轻量工程护栏）**：`StageShell` 与舞台代码共用单层 iframe（跨端只维护 1 份，画布拖拽 60fps 无损），沙箱跑完校验 `window.__MATHSTAGE_SHELL_INTACT__()`——诚实定位为防 LLM 误改布局的工程护栏，而非对抗恶意脚本的安全边界。

### 1.4 分层代码落点

| 层次 / 模块 | 核心职责与代码入口 |
| :--- | :--- |
| **① 离线底座与沙箱** | [`html_sandbox.py`](../../duxue-server/app/infrastructure/media/html_sandbox.py)、[`vendor/mathstage-shell.js`](../../duxue-server/app/infrastructure/media/vendor/mathstage-shell.js)、[`vendor/mathstage-kit.js`](../../duxue-server/app/infrastructure/media/vendor/mathstage-kit.js)、[`stage_templates.py`](../../duxue-server/app/infrastructure/media/stage_templates.py)、[`html_sandbox_executor/server.py`](../../duxue-server/html_sandbox_executor/server.py)、[`html_anchors.py`](../../duxue-server/app/infrastructure/media/html_anchors.py) |
| **② 编排、契约与漂移检测** | [`mathstage.py`](../../duxue-server/app/agent_specs/mathstage.py)（`LATEST_CONTRACTS` / `detect_contract_drift`）、[`release_runtime.py`](../../duxue-server/app/agent_specs/release_runtime.py)、[`mathstage_workflow.py`](../../duxue-server/app/application/tools/workflows/courseware/mathstage_workflow.py)、[`mentor_courseware_adapters.py`](../../duxue-server/app/infrastructure/ai/mentor_courseware_adapters.py)、[`ward_stage.py`](../../duxue-server/app/application/commands/ward_stage.py)、[`ward_artifacts.py`](../../duxue-server/app/application/commands/ward_artifacts.py) |
| **③ 只读状态与追问** | [`stage_state.py`](../../duxue-server/app/infrastructure/media/stage_state.py)、[`vendor/mathstage-state.js`](../../duxue-server/app/infrastructure/media/vendor/mathstage-state.js)、[`stage_observation.py`](../../duxue-server/app/application/queries/stage_observation.py) |
| **④ 双端交付与原题卡** | [`artifact_delivery.py`](../../duxue-server/app/application/queries/artifact_delivery.py)、Web [`MathStageHost.tsx`](../../duxue-web/src/renderers/MathStageHost.tsx)、[`DeliveryView.tsx`](../../duxue-web/src/features/artifact/DeliveryView.tsx)、[`CoursewareProblemCard.tsx`](../../duxue-web/src/features/artifact/components/CoursewareProblemCard.tsx)、App [`ward_stage_page.dart`](../../duxue-app/lib/features/artifact/ward_stage_page.dart) |

---

## 二、端到端流程、三档场景路由与工作流契约

### 2.1 三档场景路由与端到端流程图

```mermaid
flowchart TD
    U["用户请求 (题图 / 文字 / 追问)"] --> P{"前置代码判定: RolePolicy 与受保护任务"}
    P -->|"受保护作业禁直答"| T["沿用 Tutoring 辅导与防泄答策略"]
    P -->|"允许创作"| PL["轻量 Plan (1–3s · plan.v7)<br/>输出 teaching_mode · grounding_mode · template_id · L1/L2<br/>（核验强度与权限由代码锁定）"]

    PL -->|"档位 1 · 命中黄金母版"| TPL["填教学 config + Pydantic 联合参数可达性校验<br/>（参数非法直接回退默认配置，不进 HTML 修复）"]
    PL -->|"档位 2 · 考试大题 / 附题图"| SOL["条件 Grounding · ProblemSolving<br/>成人已核验解析自动先展；学生受保护任务禁露答"]
    PL -->|"档位 3 · 开放原理探索"| OPEN["跳过求解器 (0s)<br/>Author (author.v4) 输出壳配置 + StageKit 脚本"]

    SOL --> EXAM["Author (author.v4) 输出讲题壳配置 + StageKit 过程动画"]
    TPL & EXAM & OPEN --> SH["StageShell + StageKit 离线组装"]
    SH --> SB["Playwright 当次线上沙箱实测<br/>外壳护栏 + 控件外部画布/读数联动 + 假滑块拦截 + seek 多态连环图"]
    SB -->|"通过"| RV["强多模态独立 Review (review.v3)<br/>四态裁决 + repair_scope 分流"]
    SB -->|"报错/假滑块"| FIX_S["local_patch 局部修复 (最多 2 次)"] --> SB
    RV -->|"passed"| PUB["CAS 提交不可变版本 → 交付 verified"]
    RV -->|"failed (预算内，最多 2 次)"| FIX_R{"按 repair_scope 分流"}
    FIX_R -->|"local_patch"| R1["局部样式/文案补丁"] --> SB
    FIX_R -->|"rewrite_logic"| R2["整块重写 compute()+draw()"] --> SB
    FIX_R -->|"regenerate"| R3["丢弃坏底稿 · 带反例重建"] --> SB
    RV -->|"failed 超限 / insufficient_evidence"| BLK["硬阻断错误动画 · 严禁错误截图/摘要降级"]
```

- **场景 A（业务主力 · 考试大题 `problem_walkthrough`）**：跑独立求解核验；成人端在 `drafting` 期间一旦核验完成即自动展开原题卡内的已核验解析，动画就绪后无缝切换；学生受保护任务物理零泄答。
- **场景 B（高频秒出 · 黄金母版）**：如《曹冲称象》（`buoyancy_caochong`），跳过 70s Author 吐字，直接校验参数组装离线母版，10 秒内通过沙箱与审稿交付。
- **场景 C（长尾开放 · 自由探索 `concept_exploration`）**：跳过重型求解器（0s），用 `StageShell` + `StageKit` 输出纯净探索舞台，过当次线上改参实测与多态连环图核验。

### 2.2 Admin Workflow（`interactive-courseware`）与防配置静默漂移

现行契约基线（无历史 opt-in 静默回退分支，运行时始终执行最新路径）：

| 单元 | 最新契约（`LATEST_CONTRACTS`） | 关键职责与预算 |
| :--- | :--- | :--- |
| `courseware.plan` | `courseware.plan.output.v7` | 输出 `recommended_primitives`、`complexity`、`grounding_mode`、`teaching_mode`、`template_id`、`composition`、`stages`、`extension` |
| `courseware.author` / `author-fast` | `courseware.author.output.v4` | 默认声明 `runtime_libs: ["kit", "shell", "katex"]`，24K 输出上限（超长/截断支持 1 次 `compact_mode` 精简自愈）；仅纯 `arith` 可走 `author-fast` |
| `courseware.revise` | `courseware.revise.output.v4` | 按 `repair_scope` 执行局部 `patches` 优先或整块重写 `compute()+draw()` |
| `courseware.review` | `courseware.review.output.v3` | 四态 `scientific_status` + `repair_scope`（`local_patch \| rewrite_logic \| regenerate`） |
| 预算守卫 | `MAX_MODEL_CALLS = 8` | 首次进入沙箱开启 **120 秒共享修复窗（预留 20 秒止损）**；沙箱修复上限 2 次、审稿修复上限 2 次，均受 `room_to_repair()` 约束 |

**防配置静默漂移机制（杜绝“代码写了新架构但线上配置仍跑旧契约”）：**
1. **契约漂移检测器**：`app/agent_specs/mathstage.py` 维护 `LATEST_CONTRACTS` 与 `detect_contract_drift()`；`ReleaseRuntime.accept()` 加载落后配置时输出 `WARNING [config-drift]`，`/internal/agent-admin/validate` 显式返回 `contract_drift`（验收须为 `[]`）。
2. **Trace 运行路径显式打标**：`mathstage_workflow.py` 在根 Span 写入 `courseware.teaching_mode`、`grounding_mode`、`template_hit`、`template_id`、`used_shell_kit`、`runtime_libs`、`delivery_grade` 及 `plan/author/review_contract`，一眼区分真实命中路径。

### 2.3 视频参考与互动作品边界

学生端禁用视频检索。需要视频时提示请家长或老师在家长端或教师端搜索，可继续图文讲解或互动演示。成人需要实拍、指法等素材时可通过 `web.search(mode="video")` 获取候选详情页。服务端按角色限定站点和 URL 格式，检索参数只能缩小范围，未命中不扩大到全网。支持范围见[检索实现](../../duxue-server/app/infrastructure/ai/learning_search.py)。详情页匹配不保证可播放、内容适龄或已审阅画面。导读限于标题和摘要，不能推断时间点或宣称已观看。

成人图文创作仅提交本轮返回的 `video_ref` 和导读。服务端从本轮检索记录恢复标题、来源与链接，宿主展示引用。外链不得注入 MathStage，不改变互动课件的交付和审核状态。

### 2.4 统一绘本与互动作品的生命周期
学生在对话里提出创作请求，主 Agent 按目标选择图文（`creative_work`）或互动（`interactive_courseware`）生成器。两类作品共用 [`EduArtifact` 与不可变版本](../../duxue-server/app/infrastructure/persistence/models.py)，App 经 `/v1/artifacts` 读取、保存、修订、撤销、重做和删除；互动生成失败绝不自动降级成绘本。清空对话后已保存作品仍可从资源库打开，临时作品及原对话画面追问失效。

---

## 三、①层技术选型、`StageKit Core` 与高频黄金母版库

### 3.1 为什么不嵌入 GeoGebra 也不再以 JSXGraph 为主路径？
1. **不嵌入 GeoGebra**：商用协议限制、全量包达数 MB 且依赖外部 CDN 动态分片（违背零外网单文件约束），客户端 CAS 与编辑能力已由服务端 `ProblemSolving` 与 AI Agent 承担。
2. **收敛标准 Web + 轻量 `StageShell`/`StageKit`**：常规 K12 互动均以离线 `StageShell` + `StageKit`（底层标准 SVG/Canvas 2D + Pointer Events）实现，兼顾自由表达力与确定性；历史 `board-v1`、`reactive` 仅保留只读回放兼容，不再进入新课件规划。

### 3.2 跨学科原语库（`runtime_libs`）

| `runtime_libs` ID | 状态 | 核心定位 |
| :--- | :--- | :--- |
| `shell` + `kit` | **默认必选底座** | 离线统一交互壳（`window.MathStageShell`）与科学绘图/几何/时间轴底座（`window.MathStageKit`） |
| `katex` | **默认活跃** | 数学公式与化学方程式（内置 `mhchem` 扩展 `\ce{...}`，并挂接 `window.katex.renderMathInElement` 兼容别名） |
| `three` | **活跃** | 立体几何、3D 截面、空间向量或 3D 分子/天体交互模型。按需使用 [MathStage3D](../../duxue-server/app/infrastructure/media/vendor/mathstage-three.js) 的 createRenderer 和 orbit，提供画布触控、轨道旋转、复位和事件清理。原生 Three.js 构造器保持不变。封装默认开启抗锯齿及绘图缓冲保留，支持沙箱在渲染帧之后读取画布，调用方可显式覆盖。 |
| `arith` | **活跃** | 确定性算术竖式（`longDivision`/`verticalMul`/`verticalAddSub`）、分数条、数轴（唯一允许 `author-fast`） |
| `physics` | **活跃** | 受力分析图、串并联电路、凸/凹透镜光路图 |
| `chem` | **活跃** | 化学发生与集气装置、原子/离子结构、酸碱滴定 pH 曲线 |
| `geom` | **活跃（静态）** | 条件固定的纯静态 2D 几何/函数参考配图 |
| `board-v1` / `reactive` | **历史只读兼容** | 保留供历史产物回放，不参与新课件规划 |

### 3.3 `StageKit Core`（轻量离线科学底座）
> **能力建设铁律（拒绝重型私有 JSON 拼装 DSL）**：不发明私有声明式组件拼装语言，原生 HTML/SVG/Canvas/JS 与 KaTeX 是模型母语；底座仅保留极薄原生 JS 纯函数原语（`StageKit`）+ 极少量高频整包母版，按需渐进披露并允许长尾混写原生代码兜底。

1. **世界坐标与直观绘图**：`kit.createWorld({ container, width, height, xRange, yRange })` 默认 **x 向右、y 向上**，从源头消灭 SVG y 轴倒置（如加重船上浮）；`world.line`、`world.arrow`、`world.point`、`world.label`、`world.polygon` 同时兼容散开数值与 `[x, y]` / `{x, y}` 点对象，自动归一化 `strokeWidth`/`dash` 等驼峰属性；内置语义色板 `kit.COLORS`、标签边界避让与 ≥36px 触控热区。
2. **高阶几何/物理/解析几何确定性原语（减少盲写算错）**：
   - 通用变换与矢量：`kit.midpoint(a,b)`、`kit.rotatePoint/rotatePoints(pts, center, rad)`、`kit.reflectPoint/reflectPoints(pts, lineA, lineB)`、`kit.translatePoints(pts, dx, dy)`、`kit.orderCCW(pts)`（自动逆时针排顶点，杜绝多边形轮廓自交）、`kit.polygonArea(pts)`、`kit.lerp`、`kit.clamp` 与矢量 `kit.vecAdd/vecSub/vecScale/vecLen/vecNorm`；
   - 高中解析几何：`kit.ellipsePoint(cx,cy,a,b,theta)`、`kit.perpendicularBisector(a,b)`（返回 `{mid,p1,p2,slope}`）、`kit.intersectLineEllipse(lineA,lineB,cx,cy,a,b)`（返回 0/1/2 个交点数组）、`kit.angleDeg(a,vertex,b)`（返回 0–180° 夹角，精确判锐/直/钝角）。
3. **极简数值与故障区分**：正常值直接返回有限 `number`；数学无定义调用 `kit.undef("原因")`，未测量调用 `kit.pending()`；原生 `NaN`/`Infinity` 或运行时异常自动记入 `__MATHSTAGE_KIT_FAULTS__` 并在沙箱硬阻断，严禁伪装成无定义。
4. **轻量过程时间轴 `kit.timeline({ duration, events, onFrame })`**：平台统一管播放/暂停/重播/倍速与关键事件短停顿，并暴露确定性 `seek(progress)` 供沙箱零等待采样多帧；过程连续性服从物理模型（位置连续不可穿透、速度在接触瞬间跃变，严禁每步销毁重建 DOM 瞬移）。
5. **算绘同源最小契约**：`学生操作 → StageShell/StageKit → [可选] update(state, action) → 纯函数 compute(state) → 同一帧 derived → 只读 draw(stage, derived) + 读数解说 + 沙箱与追问快照`。

### 3.4 高频「黄金母版库」（三类变更分级核验）
将 K12 高频经典原理（首批已落地《曹冲称象》`buoyancy_caochong`，后续按线上高频度沉淀面积割补、勾股定理、凸透镜、弹性碰撞等）封装为已单测锁死的离线 JS 内核 + Pydantic Schema，LLM 仅填 ~20 行配置：
- **纯展示变更**（标题/文案/配色）：快检交付；
- **科学参数变更**（重量/密度/尺寸）：Pydantic **必须校验联合参数可达性与边界**（如 2000kg 象配 300kg 石头除不尽直接拒，非法参数回退默认配置不进 HTML 修复）；
- **教学语义变更**（新增讲解或追问结论）：重过独立内容审核。

---

## 四、③层 互动课件交互范式：一种互动课件、两种教学形态

### 4.1 四层正交决策模型（`teaching_mode × grounding_mode × L1 × L2 × 原语`）

`teaching_mode` 与 L1 策略**彻底解耦**（不新增 `mixed` 第三类型），避免规则打架：

| 层次 | 回答的问题 | 枚举与硬规则 |
| :--- | :--- | :--- |
| **`teaching_mode`**（一级教学形态） | 学生最终完成什么学习任务？ | • **`problem_walkthrough`（动态讲题）**：读懂设问 → 建模 → 观察过程 → 逐步推导 → 解释结论；可选独立次级视图 `extension: { enabled, mode }`（默认关闭）<br>• **`concept_exploration`（互动探索）**：提出猜想 → 主动操作 → 观察反馈 → 归纳规律 → 换条件验证 |
| **`grounding_mode`**（内容依据） | 是否需要求解或复用核验依据？ | `problem_solving`（有具体题面/附原题图） \| `principle_demo`（无具体题面，跳过重型求解）；修订讲题时即使复用依据仍保留 `problem_walkthrough` |
| **L1 · 课件级组织**（与形态正交） | 阶段间如何移动和保留状态？ | • **`single_stage`**：单一舞台常驻，无跨阶段导航<br>• **`continuous_scene`**：同一现场与状态保留、进度条只读、无冗余播放器（如曹冲称象）<br>• **`guided_sequence`**：一组明确跨阶段/小问导航，回看保进度（如三问碰撞题）<br>• **`parallel_modes`**：2–3 个模式 Tab 主动切换、各保状态、**严禁自动强切 Tab** |
| **L2 · 阶段主交互 × L3 · 11 类原语** | 当前画面做什么、用什么控件？ | L2 收敛 4 种：`guided_derivation`（讲解推导）、`direct_action`（操作执行）、`sandbox_lab`（变量实验）、`hotspot_explorer`（结构探索）；L3 沿用 11 类标准原语。**红线：所有可见科学参数必须真实作用于当前模型，严禁假滑块** |

### 4.2 一套 `StageShell` 的两种默认体验

| 设计维度 | 动态讲题 `problem_walkthrough` | 互动探索 `concept_exploration` |
| :--- | :--- | :--- |
| **首屏与锚点** | **宿主持有原题卡**（复用 `/photos` + 干净题干与小问，禁把制作指令 `prompt_text` 当原题；全屏授课态右上角提供悬浮「查看原题」）；顶栏 `[原题] [分步讲解] [完整解题]` + 按需 `[拓展探究 ↗]` | 纯净现象舞台 + 可操作对象 + 一个明确探索目标，不强加题目导航 |
| **主操作与参数** | 跟随演示、暂停、回看、对照原题；**主线锁定已知量**（一般符号标明示意取值），严禁把改参滑块混进原题底部 | 拖动、点击、调变量、预测验证与比较；在有效范围内开放改参并显式标注临界边界 |
| **公式与推导** | **自上而下增量累积**：每问独立记录 `currentStep` 与 `revealedUntil`，首次推进在下方追加并高亮，回看保留第 $1 \dots \text{revealedUntil}$ 步且同步舞台，切问暂停并保存进度，「本问重讲」仅清本问 | 读数、公式与解说随当前实验状态实时更新，支持改参前后对照 |
| **结论与权限** | 第 0 步不提前剧透答案；「完整解题」在未传 `fullSolution` 时自动从 `subquestions[*].steps` 按问平铺汇总并支持「舞台演示 ↗」一键回跳；学生受保护任务（`allowFullSolution: false`）由服务端物理裁剪 DOM | 先给可观察反馈，鼓励归纳规律再换条件检验 |
| **恢复与拓展隔离** | 查看原题/完整解题/返回拓展均恢复原小问与进度；拓展独立保存状态，**严禁将拓展结论写回原题** | 允许撤销、一键复位与反复试验 |

**`StageShell` 确定性工程契约（与 `DocShell` 对称，见 [ArtifactWorkspace §2.3](domain-artifact-workspace.md#23-entity--value-object-inventory)）**：
- **动态公式与高对比度**：底部总结栏、分步推导、原题与完整解题等所有动态文本统一经 `renderRichText` 走 KaTeX 渲染；含 `$`/`\(`/`\[` 的 `shell` 课件由沙箱自动兜底注入离线 KaTeX；浅色公式框 `.dx-wt-step-formula` 锁定深色文字 `#0f172a` 防止暗色主题变量导致白底白字；步骤标题经 `formatStepHeading` 自动去重（消除 `第 1 步 · 第 1 步`）。
- **步骤回调与默认播放**：`onChange(snap)` 标准字段为 `{ view, subquestionId, subquestionIndex, currentStep, revealedUntil, inExtension }`（并兼容透出 `step`/`stepIndex`/`subquestion`/`extension` 别名）；`btnPlay` 优先驱动 `__MATHSTAGE_TIMELINE__`，未注册自定义时间轴时启用内置默认分步自动演播；步骤含 `progress` 时切步自动 `seek(progress)`。
- **双容器嵌套**：`interactive_stage` 除独立全屏打开外，可通过 `stage_ref` 嵌入 `block_doc`（打印模式自动降级为静态关键帧）。

### 4.3 组合 vs 派生规则（何时合在一份课件中，何时派生独立作品）

| 用户请求 | 交付方式 | 工程边界 |
| :--- | :--- | :--- |
| “帮我讲清楚这道碰撞题” | 1 份讲题课件（默认不生成拓展） | `teaching_mode: "problem_walkthrough"` |
| “让我试试不同质量小球碰撞会怎样” | 1 份探索课件（直接进入实验） | `teaching_mode: "concept_exploration"` |
| “讲完这三问，再让我改质量比试试” | 1 份讲题课件 + 独立拓展视图 | 同版本内 `extension: { enabled: true }`，共享物理函数、状态严格隔离 |
| “把实验单独发给学生课后练” / “教师带答案版 vs 学生无答案版” | **派生 2 份独立 `interactive_courseware`** | **禁止硬拆/隐藏教师版 HTML**；服务端仅复用非敏感条件或母版参数，按目标受众重新组装/生成并过学生侧核验，物理零泄答 |

### 4.4 状态边界、分级 UX 约束与 11 类标准 K12 交互枚举

**状态边界**：
- **进入/切换**：新阶段继承上游声明数据，并列模式互不串状态；回看恢复离开时状态；修改上游输入则重算/清除失效下游结论。
- **重置**：「重试本阶段」仅恢复本阶段入口状态；「全部重置」回到初始舞台并清空轨迹与延迟动画。
- **分级约束**：硬约束（单变量单权威状态、禁止静默跳步/强切 Tab）由沙箱与 Review 拦阻；设计默认值（主控 3–5 个、渐进披露、零说明书 3 秒可上手）供审稿参考。

**11 类标准 K12 交互枚举选单**（可拖动手柄统一标注 `data-draggable="true"`，设置 `touch-action: none` 且热区 ≥ `36×36px`）：

| `kind` 枚举值 | 交互形态 | 典型 K12 场景 |
| :--- | :--- | :--- |
| `slider` | 连续/离散参数滑块 | 函数系数、底/高、焦距 $f$、电阻 $R$、质量比 $k$、地轴倾角 |
| `toggle` | 布尔图层/开关 | 辅助线显隐、受力正交分解、光路虚像、动点轨迹 |
| `stepper` | 教学分步控制 | 竖式计算、割补推导、几何证明（第 0 步不剧透） |
| `playback` | 时间轴播放控制 | 割补平移/旋转 180°、动点运动、碰撞过程、公转（优先 `kit.timeline`） |
| `drag_point` | 平面自由拖拽点 | 拖动三角形/多边形顶点、向量终点 |
| `drag_on_path` | 路径约束动点 | 沿平行线/线段/圆/轨道滑动观察变与不变 |
| `drag_handle` | 1D 轴/角度/滑片拖拽 | 光具座拖蜡烛（$F/2F$ 吸附）、滑动变阻器滑片、调斜面倾角 |
| `hotspot_select` | 分层结构点击探索 | 细胞器解剖、实验仪器说明、电路元件高亮 |
| `predict_verify` | 猜测—验证微交互 | 先预测位置/数值再验证对比，服务启发式探究 |
| `preset_state` | 教学关键帧预设 | 一键切至“$u=2f$”“$\Delta=0$”“夏至/冬至” |
| `reset_all` | 一键状态重置 | **所有交互课件标配** |

---

## 五、可靠性、科学核验与通过率提升体系

### 5.1 核心分工原则（提升通过率的第一性原理）

> **让 AI 负责制作课件，让平台负责生成测试路径，让独立审核负责判断教学与科学正确性。**

- **彻底下线 LLM 手写 `data-dx-path`**：实践表明让 LLM 自己编写元素 ID 与逐字文本断言的测试路径失败率极高（ID 笔误、Unicode 负号不匹配、重置后元素隐藏导致反复消耗修复预算）。
- **三层互补核验架构**：
  1. **第一层（平台托管）**：`StageShell` 自动提供规范控件、阶段切换与 `__DX_STAGE_STATE__`；
  2. **第二层（沙箱自动探测）**：离线 Playwright 自动发现所有可见原生控件（`range` / `checkbox` / `button` / `[data-draggable]`）并驱动操作，**隔离控件自身标签后比对外部画布（SVG/Canvas）与读数变化**（精准拦截“假滑块”与“死控件”）；同时驱动 `kit.timeline.seek()` 采样过程帧；
  3. **第三层（多态连环图 + 独立科学审核）**：Pillow 将「初态 → 关键操作/运动中 → 反向/边界 → 结果」拼为 2–4 帧**多态对照连环图（`storyboard_data_url` + `frame_labels`）**，连同源码与可选 `data-dx-checks` 实测读数送交强多模态独立 Review 裁决。

### 5.2 线上轻量核验 vs 离线回归边界 & 对称验收规则

| 归属 | 保障对象 | 具体测什么 |
| :--- | :--- | :--- |
| **离线回归（CI / 评测）** | 平台通用代码（`StageShell` / `StageKit`）、黄金母版内核、核验器自身 | 累积推导、切问恢复、拓展隔离、世界坐标、几何原语、`timeline`、`NaN` 阻断、母版联合参数可达性、7 组三态历史反例回归 |
| **线上实时核验（每次生成/修订必跑）** | 当次 AI 新生成的个性化内容 | 按 `teaching_mode` 执行对称必测项：<br>• **动态讲题**：小问完整 + **分步静止死图门禁**（`_verify_walkthrough_stage_progression`：连续点击「下一步」后 `#dx-stage-root` 的 SVG/Canvas 必须真实变化） + 过程动画中间帧连环图 + 主线无假滑块 + 结论与求解基线一致 + 按权限揭示答案（**不因缺少改参滑块而拒绝**）<br>• **互动探索**：**严拒纯翻页伪探索** + 所有可见科学参数真实联动画布/读数 + 边界 `kit.undef` 正确、无 `NaN`<br>• **讲题附拓展**：额外验证进拓展改参后返回原题不污染原题状态 |

### 5.3 四态科学交付红线与按错误类型分流修复

> **与全产物统一的交付与修复原则**（详见 [ArtifactWorkspace §7.3](domain-artifact-workspace.md#73-交付验收异步复用与分阶段演进)）：① **硬红线才阻断，完备性/审校瑕疵不造白卷**——科学原理错误（`failed`）、安全违规或空内容硬阻断；教学审校建议、审核服务暂不可用或预算耗尽但已有可用草稿时，以 `draft_needs_review` + `review_warnings` 照常交付草稿供续修；② **具体错误修具体地方**——按故障作用域路由至最窄修复动作（`local_patch` / `rewrite_logic` / `regenerate`），避免局部小错触发整份重写。

**四态裁决（`courseware.review.output.v3`）**：
- **`passed`**：证据匹配且通过安全、交互与科学核验 → 交付 `verified`（凭证绑定内容摘要）。
- **`failed`**：方向反转、尺度错、边界造假、物理穿透、假滑块或公式错 → 触发按 `repair_scope` 分流修复；超限则**硬阻断**，**严禁把错误动画的截图或摘要作为静态降级交付**。
- **`insufficient_evidence`**：关键变化不可观测、缺关键帧或审稿不可用 → 严禁标 `verified`，严禁向学生交付（成人端仅可标 `review_unavailable` 留作待审草稿）。
- **`not_applicable`**：经确认无科学规律演化的纯表达内容。

**按错误类型分流修复（保留现有修复环，不新增额外 LLM 分类器）**：

| 错误类型 | 识别来源（0 额外调用） | 执行策略 | 工程行为 |
| :--- | :--- | :--- | :--- |
| **母版参数非法** | Pydantic 确定性校验 | **回退重装配置** | 不进入 HTML 修复，直接以默认合法配置重装母版 |
| **JS 语法 / 括号错误** | 沙箱 Playwright 确定性报错 | **`local_patch`** | 1–4 条精确 `patches` 局部修复（~13s） |
| **布局遮挡 / 文字裁切 / 文案小错** | 沙箱视觉边界 / Review | **`local_patch`** | 局部样式/文案补丁，不破坏已验证逻辑 |
| **几何变换 / 顶点顺序 / 坐标错** | Review 输出 `repair_scope="rewrite_logic"` | **`rewrite_logic`** | **禁止零碎单行补丁**，整块重写 `compute()` + `draw()` 并优先改用 `StageKit` 几何原语，防止改东漏西 |
| **科学模型根本错误（如方向反了）** | Review 输出 `repair_scope="regenerate"` | **`regenerate`** | 丢弃坏底稿，携带反例提示重新调用 `draft_initial` 构建，避免被旧错代码锚定 |

### 5.4 内容依据（`ContentBaseline`）与科学实验四档边界

| 能力范围 | 代表场景 | 交付要求 |
| :--- | :--- | :--- |
| **已有确定性组件 / 黄金母版** | 曹冲称象、受力合成、电路、薄透镜、酸碱滴定 | 校验联合参数可达性与组件范围内读数/单位/图示 |
| **需逐项验证的动态模型** | 季节日照、弹性碰撞、几何割补、单摆、细胞分裂 | 数值有独立公式或求解基线，过程动画核查关键阶段与连环图方向 |
| **教学近似** | 气流、天气系统、分子扩散 | 明示简化假设，仅解释核验范围内现象 |
| **缺少可信模型** | 任意试剂混合预测、工程级流体仿真 | 诚实说明边界，不伪造精确预测 |

- **内容依据演进**：`ContentBaseline` 作为不可变值对象与版本绑定（兼容旧求解型 `VerificationBaseline`），记录事实来源、假设与适用范围、约束关系与可信程度。纯样式修订仅在平台可证明脚本/计算未变时才可复用原数值核验。
- **创作因果同源红线**：图形、解说、读数与观察字段同帧共源；禁止因果反推（如用感应电流反推磁铁运动方向）；禁止定义域零点造假（$\Delta x=0$ 必须 `kit.undef`）；随机实验单批一致且读快照严禁触发重抽。

### 5.5 Stage Observation v2 与轻量 `data-dx-checks`

作者只需在控件与结果元素上声明一次，平台由 [`stage_state.py`](../../duxue-server/app/infrastructure/media/stage_state.py) 解析登记表并注入只读读取器 [`mathstage-state.js`](../../duxue-server/app/infrastructure/media/vendor/mathstage-state.js)（`StageShell` 同时自动桥接 `__DX_STAGE_STATE__`）：

| 源码声明 | 本地沙箱检查 | 对话追问可读取 |
| :--- | :--- | :--- |
| **输入**：`input[type=range/number]`，唯一 `data-dx-param`，有限 `min/max`，可选 `data-dx-unit` | 读取操作后实际值 | 最多 16 个已登记输入数值 |
| **输出**：可见元素 `data-dx-output="..."` | 校验有限数；“未定义”/`undefined` 映射为 JSON `null`；隐藏/缺失不当作 0 | 最多 16 个已登记输出数值（不传自由文本、DOM 或轨迹） |
| **可选数值对照**：`<div hidden data-dx-checks='[...]'>`（上限 4096 字符、6 项） | [`stage_checks.py`](../../duxue-server/html_sandbox_executor/stage_checks.py) 顺序设值校验 `equal`/`ratio`/`opposite`/`conservation`/`undefined`/`approx`，结果入 `stage_checks` 供 Review 参考；交付时剥离 | 不传客户端 |
| **专项几何模型**：`svg[data-dx-model=orbit]`（`data-dx-sun/earth/axis`） | 采样 `0°/90°/180°/270°`，按实际 SVG 变换矩阵校验地轴过地心且方向稳定（~`1°` 内） | 仅返回已登记数值（如 `phase`） |

---

## 六、学生自学、成人授课与单次画面快照追问

**统一生产能力，分别授权。** Ward 仅访问本人有权使用的资源与版本，严禁借用成人预览接口或伪造授课确认。

### 6.1 规划前确定保护范围
- **学生自由探索（已开放）**：[`ward_stage.py`](../../duxue-server/app/application/commands/ward_stage.py) 经 `protected_thread()` 校验——已有受保护作业任务的对话回到辅导流程并拦截互动修订；学生原理示意不经成人解题器，`ward_approved=true` 须过学生侧审核与防代写检查，失败不交付草稿。
- **动态讲题学生态物理裁剪**：学生受保护任务下，服务端与 `StageShell`（`allowFullSolution: false`）物理不输出完整解析 Tab 与答案 DOM，绝不只靠 CSS 隐藏。
- **成人授课**：沿用[受众交付接口](domain-artifact-workspace.md#受众交付接口)的整份复核，授权与最终展示结果绑定；学生本人自学走独立授权。

### 6.2 追问时由宿主按需拉取一次快照（已落地）
1. **触发**：仅在 App 互动页按住语音追问或 Web 普通对话点击「问问当前画面」时读取一次（取消即丢弃）。**拖动、播放、切换步骤零主动上报**，不记录连续轨迹。
2. **读取**：Web 与 App 向隔离 iframe 发送一次 [`mathstage:read`](../../contracts/render/contract.json)，经新建 `MessageChannel` 专用端口于 **250ms 后关闭**（App 外层另用一次性随机令牌绑定）；禁任意脚本执行或 DOM 抓取。
3. **绑定与验权**：服务端 [`stage_observation.py`](../../duxue-server/app/application/queries/stage_observation.py) 接收 `{thread_id, artifact_id, version, parameters, outputs?}`（仅含数值或 `null`），复核归属、可见性与 `ward_approved`；快照**仅进当轮模型上下文**，不作授权或科学真值，不写入修订原始请求；切对话/版本/关页立即作废。

---

## 七、圈选式精准局部修订、版本树与阅读态可视化 Diff 协议

> 已落地首版 DOM 块圈选器（[`html_sandbox.py`](../../duxue-server/app/infrastructure/media/html_sandbox.py) Bridge 回传）、版本确认条、局部 `patches` 优先与流式墙钟超时兜底；Phase 2A/2B 持续补齐版本树、非全屏布局门禁与阅读态可视化 Diff。

### 7.1 统一修订协议：`Target × Operation × WriteBoundary` 与 5 类 Typed Ops
无论通过**圈选元素**还是**纯自然语言**发起修订，均走两阶段协议：**先正交定计划，再打最小切片补丁**。

1. **持久锚点**：入库前由 [`html_anchors.py`](../../duxue-server/app/infrastructure/media/html_anchors.py) 注入 `data-duxue-block-id="blk-*"` 与 `data-duxue-node-id="node-*"`。
2. **Stage 1 · 正交修订计划解析**：语义确定 `target`（`scope` / `anchor_ids` / `status`）、`operation`（5 类操作与 `intent_status`）与 `write_boundary`；定位不明或意图不清时**保留原版并反问澄清**。
3. **Stage 2 · 最小上下文切片与 5 类补丁**：

| 补丁类型 | 适用修改 | 落盘与写入边界 |
| :--- | :--- | :--- |
| `replace_text` / `replace_formula` | 改文字、推导表述或单条公式 | 定位原始源码 `[start, end)` 直接切片替换，**区外字节零改动** |
| `update_css` | 改全局或指定块浅/深色配色、布局样式 | 注入/更新 `<style data-duxue-theme-override="1">`，不动 `<body>` 与 `<script>` |
| `insert_after_block` | 在目标区域后补充 1 问或讲解 | 原子插入新 `<section>`（禁 script/on*），新结论须复核 |
| `replace_block_html` | 单块卡片重排或局部结构调整 | 替换目标块源码区间 `[start, end)` |
| `update_block_and_script` | 改交互逻辑或跨块联动 | 复核可写白名单后替换，**强制过 Playwright 真交互与非全屏门禁** |

4. **硬禁止规则**：局部修订定位失败、意图不明或补丁不合法时**保留原版并显式提示**，严禁局部请求静默降级为整页重写；仅在审稿明确判为结构性/模型级错误（`rewrite_logic` / `regenerate`）时才允许整块或整稿重建。

### 7.2 版本树、防冲突与阅读态三层可视化 Diff
- **版本树与写时复核**：持久化 `parent_version_id`，前端区分 `accepted_version_id` 与 `preview_version_id`；在推进版本指针的 DB 事务内（`FOR UPDATE`）再次校验基线，挡住并发迟到写入（`409`）。
- **非全屏布局可读性门禁**：在非全屏面板宽度下验证原题无遮挡、播放/步进键视口内可点、控件驱动后读数更新。
- **三层阅读态 Diff**：文字原位高亮与范围提示；公式新旧双排对照；图形/动画固定同一步/同组参数按住切换（`v_parent` / `v_current`）。

---

## 八、安全边界、耗时口径、演进路线与 7 组三态回归基线

### 8.1 安全边界与双端容器兼容
1. **沙箱隔离零松动**：所有 `vendor/` 脚本以**本地离线内联**方式注入，严格维持 `<iframe sandbox="allow-scripts">`（禁 `allow-same-origin`）与零外网 CSP `default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:;`。
2. **前端 L1–L4 零侵入**：沙箱内部渲染与验收升级对 Web `MathStageHost` 和 Flutter `webview_flutter` 透明；新增宿主通信须先在 [`contracts/render/contract.json`](../../contracts/render/contract.json) 登记。
3. **单文件体积预算**：维持 `MAX_RAW_HTML_BYTES` 上限保护。

### 8.2 实测校准的耗时预期与质量验收口径
基于本地实测校准（`qwen4-max` 正文速度 ~99 token/s），壳画分离 + `StageShell`/`StageKit` 默认启用后，Author 正文压至 2.5K–3.5K token，单次局部补丁仅需 13–21 秒：

| 场景 / 指标 | 目标 P50 | 优化目标 P50 |
| :--- | ---: | ---: |
| **已核验黄金母版快检交付** | ≤ 10 秒 | ≤ 6 秒 |
| **开放原理探索（跳过求解）** | ≤ 45 秒 | ≤ 30 秒 |
| **考试大题 · 首份已核验教学解析可读**（宿主原题卡自动展开） | ≤ 25 秒 | ≤ 15 秒 |
| **考试大题 · 互动舞台就绪** | ≤ 60 秒 | ≤ 45 秒 |
| **局部语法/样式修订（`local_patch`）** | ≤ 20 秒 | ≤ 12 秒 |
| **几何/逻辑整块修复（`rewrite_logic`）** | ≤ 30 秒 | ≤ 20 秒 |

### 8.3 分阶段演进状态

| 阶段 | 状态 | 核心交付 |
| :--- | :--- | :--- |
| **Phase 1–1.5（标准 Web 主路径 + 学生探索 + 快照追问）** | **已落地** | 原生 Web 单一主路径、11 类交互枚举、`/v1/artifacts` 统一生命周期、Ward 自由探索、`stage_state` 公转检查与 `mathstage:read` 单次追问 |
| **v4 Phase 1–2（科学核验红线 + `StageShell`/`StageKit` + 首版母版）** | **已落地** | Pillow 多态连环图、`review.v2` 四态科学阻断（禁错误摘要降级）、离线 `StageShell` + `StageKit Core` + 曹冲称象 6 阶段黄金母版 |
| **v4 Phase 3（双形态分流 + 壳画全量切流 + 防漂移 + 错误分流）** | **已落地** | `teaching_mode`（`plan.v7`）、宿主原题卡（含全屏浮层）与核验解析自动先展、下线 `data-dx-path`、假滑块拦截与探索拒纯翻页、Author 默认强制 `StageShell`+`StageKit`（含高阶几何/物理原语）、`review.v3` `repair_scope` 分流修复、`LATEST_CONTRACTS` 契约漂移检测器 |
| **后续演进（Phase 4 & 局部修订 2A/2B）** | **按收益推进** | 扩展高频黄金母版库（面积割补/勾股/凸透镜/碰撞等）、数学/物理/生物确定性积木、阅读态可视化 Diff、通用 `ContentBaseline` 与受保护任务防泄题动态演示 |

### 8.4 7 组三态核心回归样例（正确对照 + 必检反例 + 缺失观测）

每组回归须同时包含：**正确版（须通过）**、**已知错误反例（须零漏放拦截）**与**移除关键观测版（须补证或返回 `insufficient_evidence`，绝不误判通过）**。

| 样例 | 必须检出的重大科学/交互反例 | 正确对照必须验证的关系 |
| :--- | :--- | :--- |
| **1. 曹冲称象** | 加载上浮、吃水超船高、红线固定屏幕不随船动 | 重载下沉、卸载回升、记号随船、等重恢复水线、联合参数可达 |
| **2. 楞次定律** | 磁极靠近时解说与磁通变化或几何方向矛盾 | 固定参照系下 N/S 极靠近、远离、静止与翻转方向一致 |
| **3. 导数与极限** | 将 $\Delta x=0$ 替换为极小正数输出割线读数，或将 `NaN` 伪装成无定义 | 零点处割线显式 `kit.undef()`，切线斜率独立准确表达 |
| **4. 四季成因** | 地轴随公转始终指向太阳 | 固定参考系下 4 位置地轴方向稳定、倾角 0° 与 23.44° 差异正确 |
| **5. 孟德尔遗传** | 抽样计数、图表与解说来自不同批次，或读快照触发重抽 | 同批数据强一致，追问读当批真实计数且不重抽 |
| **6. 凸透镜成像** | $u=f$ 焦点处画有限实像、倒正或光路箭头方向错误 | $u>2f$、$u=2f$、$f<u<2f$、$u=f$、$u<f$ 的虚实、倒正与大小正确 |
| **7. 弹性碰撞链（三问）** | 第 3 问质量比滑块调 $k=1/6$ 仍显示固定结果（假滑块）；每步清空重建 DOM 瞬移无接触过程；下一步覆盖清空上一步；首屏缺原图或漏小问 | 同题三版对照（讲题 / 探索 / 讲题附拓展）：原图与三问完整；自上而下累积推导回看不丢进度；碰撞可见接近/接触/分离与无穿透；主线锁定 $M=3m$，拓展 $k=1,3,6$ 真实按 $\frac{1-k}{1+k}v_0$ 联动 |
