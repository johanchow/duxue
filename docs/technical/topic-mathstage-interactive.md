# 读学系统 — MathStage 通用教育互动创作与交互引擎专题

> 状态：演进收敛设计（v3.0 · 2026-12-17，已合并原 v2.3 引擎协议与通用教育互动创作方案）<br>
> 归属域：`ArtifactWorkspace`（核心生产与版本）· `Tutoring`（教学权限与答案保护）· `Sandbox/Media`（渲染与观测基础设施）<br>
> 关联：[ArtifactWorkspace Domain 设计](domain-artifact-workspace.md) · [DDD 总览](ddd-overview.md#五layered-architecture-map) · [前端统一架构设计](ARCHITECTURE-frontend.md) · [Agent 与 Workflow 配置](design-agent.md) · [沙箱与原语注入实现](../../duxue-server/app/infrastructure/media/html_sandbox.py)

> [!IMPORTANT]
> **【必读 · 核心需求目标】**
> 1. **从现象与探索出发（通用互动创作）**：学生问「如果地轴不倾斜，还会有四季吗」，Agent 先解释关键原理；需要亲手试一试时，可生成改变地轴倾角、拖动地球、比较日照的互动模型。有具体待求条件时调用 `ProblemSolving`；探索科学原理或比较假设时，直接使用可信材料、学科规律与计算模型，无需编造题干与标准答案。
> 2. **K12 讲解与解题过程清晰**：分步演播从第 0 步初始条件出发（绝不初始态剧透），每步粒度清晰、有因果动效，口语化讲解与公式/数值严格服从核验基线。
> 3. **真正可交互（类 GeoGebra 实时体验）**：支持在画布上直接操作以及按知识点从 11 类标准交互枚举中选用实时控件，操作后图形、几何/物理关系与公式读数**立刻同步实时生效**，并配备一键复位。
> 4. **科学核验分级与诚实边界**：有独立公式或确定性组件的定量模型按默认值、边界值和中间值严格校验；缺少精确数值内核的原理探索诚实标为「原理示意模型」；核心动画关系（如公转地轴朝向）由平台独立观测几何验证。
> 5. **高首通率与工程简洁（标准 Web 生态唯一主路径）**：优先使用 LLM 预训练最熟练的**标准 Web 生态（原生 SVG / Canvas 2D + 原生 HTML 控件 + Pointer Events + Three.js + KaTeX）**，不再维护双套实现路径，**严禁强迫模型编写冷门库（如 JSXGraph）或重型私有 DSL**。
> 6. **精准局部修订、防冲突与阅读态可视化对比（类 Cursor 迭代体验）**：圈选元素与纯自然语言描述共用 `Target × Operation × WriteBoundary` 协议与类型化补丁（Typed Ops），执行源码区间替换（严禁静默整页重写），支持 `A → B → C` 版本树、写时事务复核与阅读态三层 Diff。
> 7. **双端共用与严格授权边界**：互动是 `EduArtifact` 的一种呈现能力，不新增实验领域、顶层 Goal 或按学科划分的工作流；统一生产引擎，按 `RolePolicy` 与任务保护状态分流学生自学与成人授课。

> **命名说明**：沿用历史代码与容器标识 `MathStage`（`MathStageHost`、`mathstage-*.js`、`runtime_libs`）保持兼容，面向 **K12 全学科（数学、物理、化学、生物、地理等）** 互动创作、科学实验探索与授课演示。

---

## 一、通用教育互动创作能力：DDD 架构图、分层职责与边界

### 1.1 整体分层架构图

```mermaid
flowchart TB
    subgraph CLIENTS["Clients · 双端隔离展示与宿主快照（L0-L4）"]
        CW["Guardian Web<br/>MathStageHost.tsx · Workspace.tsx<br/>（iframe sandbox · 圈选/Diff/授课）"]
        CA["Flutter App（Guardian & Ward）<br/>MathStageHost · InteractiveStage · WardStagePage<br/>（webview_flutter · 按需拉取一次参数快照）"]
    end

    subgraph INTERFACE["Interface · API 入口与 DTO 契约"]
        I1["/v1/agent/turns · /v1/companion/turns<br/>/v1/artifacts/* · /v1/ward-stages/*"]
        I2["StageObservation DTO<br/>（绑定 thread_id · artifact_id · version）"]
    end

    subgraph APPLICATION["Application · 用例编排、权限分流与交付投影"]
        A1["CompanionCoordinator & RolePolicy<br/>任务保护分流（自由探索 vs 受保护任务 vs 关联不明）"]
        A2["education_workspace · mathstage_workflow<br/>Plan → Grounding → Author → Sandbox → Review → Publish"]
        A3["Commands（ward_stage · ward_artifacts · artifact_workspace）<br/>所有权 · 并发版本 · 幂等命令 · 统一绘本与互动生命周期"]
        A4["Queries（artifact_delivery · stage_observation · artifact_library）<br/>受众投影 · 校验不可变源码参数范围 · 区分学习/备课/授课视图"]
    end

    subgraph DOMAIN["Domain · 限界上下文与领域不变量"]
        D1["ArtifactWorkspace 上下文<br/>EduArtifact / ArtifactVersion / ContentBaseline<br/>（事实来源 · 假设范围 · 可信度 · 父版本树）"]
        D2["Tutoring & ProblemSolving 上下文<br/>答案保护红线 · 按需独立求解核验 · 防泄题审计"]
    end

    subgraph INFRA["Infrastructure · 沙箱、几何观测与模型执行"]
        F1["html_sandbox.py + stage_state.py + mathstage-state.js<br/>离线 CSP 注入 · 受控参数注册清单 · 只读快照 Bridge"]
        F2["html_sandbox_executor/server.py（Playwright）<br/>零报错/非白屏 · 原生 DOM 烟测 · 公转/地轴几何独立校验"]
        F3["vendor/ 离线扩展库<br/>katex · three · arith · physics · chem · 静态 geom"]
    end

    CW --> I1
    CA --> I1
    I1 --> A1
    I2 --> A4
    A1 --> A2
    A2 --> A3
    A3 --> D1
    A2 --> D2
    A4 --> D1
    A2 --> F2
    F1 --> F2
    F3 --> F1
```

### 1.2 每层主要职责、DDD 位置与严格边界

| 架构层次 | DDD 位置 | 主要职责 | 代码入口 | 严格边界（禁止越界） |
| :--- | :--- | :--- | :--- | :--- |
| **展示与宿主层** | Clients（Web / Flutter） | 在安全隔离容器中渲染 HTML，托管 `StageReader` 并在按下追问时拉取一次画面参数快照；呈现版本切换、Diff 与修订输入 | [MathStageHost.tsx](../../duxue-web/src/renderers/MathStageHost.tsx)、[math_stage_host.dart](../../duxue-app/lib/shared/renderers/math_stage_host.dart)、[interactive_stage.dart](../../duxue-app/lib/features/artifact/interactive_stage.dart)、[ward_stage_page.dart](../../duxue-app/lib/features/artifact/ward_stage_page.dart) | **禁止**暴露 `allow-same-origin` 或任意 DOM 抓取；**禁止**在拖动/播放时高频上报事件流；客户端快照仅作用户操作上下文，不代表科学真值 |
| **接口与契约层** | Interface（REST / DTO） | 鉴权、请求校验、SSE 进度转发；接收 `StageObservation` 并校验必填 `thread_id`/`artifact_id`/`version` 与参数数值类型 | [agent.py](../../duxue-server/app/api/v1/agent.py)、[companion.py](../../duxue-server/app/api/v1/companion.py)、[guardian_experience.py](../../duxue-server/app/api/v1/guardian_experience.py)、[stage_observation.py](../../duxue-server/app/application/ports/stage_observation.py) | **禁止**直接绕过 Application 读写库表；新产物与 Ward 互动统一走 `/v1/artifacts/*` 与 `/v1/ward-stages/*`，不得在废弃过渡接口 `/v1/creative-works/*` 新增字段 |
| **应用编排层** | Application（Workflow / Commands / Queries） | `RolePolicy` 鉴权与任务保护分流；编排 `Plan → Grounding → Author → Sandbox → Review → Publish`；校验所有权、并发版本与 `stage_manifest` 参数范围；投影 `Delivery` 副本 | [companion_coordinator.py](../../duxue-server/app/application/agent_entry/companion_coordinator.py)、[education_workspace.py](../../duxue-server/app/application/capabilities/workspace/education_workspace.py)、[mathstage_workflow.py](../../duxue-server/app/application/capabilities/courseware/mathstage_workflow.py)、[ward_stage.py](../../duxue-server/app/application/commands/ward_stage.py)、[stage_observation.py](../../duxue-server/app/application/queries/stage_observation.py)、[artifact_delivery.py](../../duxue-server/app/application/queries/artifact_delivery.py) | **禁止**不经归属和来源消息校验就接受 `StageObservation`；**禁止**将未过 `ward_approved` + `verified` 的版本投影给 Ward；**禁止**因互动失败静默降级为绘本；不把拖动次数计为学习理解证据 |
| **领域核心层** | Domain（`ArtifactWorkspace` + `Tutoring`） | `ArtifactWorkspace` 维护 `EduArtifact`、`ArtifactVersion`（含 `parent_version_id` 不可变版本链）与 `ContentBaseline`；`Tutoring` 守护答案保护红线与 `ProblemSolving` 独立求解核验 | [mentor_courseware.py](../../duxue-server/app/contexts/tutoring/domain/mentor_courseware.py)、[domain-artifact-workspace.md](domain-artifact-workspace.md) | **禁止**新增独立实验领域、顶层 `Goal`、独立 `Delivery` 实体或按学科拆分的 Workflow；私有答案与核验记录绝不进入学生展示副本 |
| **基础设施层** | Infrastructure（沙箱 / 观测 / 扩展库） | 离线组装 CSP 与 `vendor/` 扩展库；解析不可变 HTML 生成只读控件清单；在 Playwright 中执行交互烟测与轨道/地轴几何独立校验 | [html_sandbox.py](../../duxue-server/app/infrastructure/media/html_sandbox.py)、[stage_state.py](../../duxue-server/app/infrastructure/media/stage_state.py)、[mathstage-state.js](../../duxue-server/app/infrastructure/media/vendor/mathstage-state.js)、[server.py](../../duxue-server/html_sandbox_executor/server.py) | **禁止**在运行时访问外部网络（`connect-src 'none'`）；**禁止**采信未暴露可靠几何信息的任意 Canvas 自报方向作为通过依据 |

---

## 二、从对话到交付的编排流程与生命周期

### 2.1 对话到交付主流程

```mermaid
flowchart TD
    U["学生 / 教师 / 家长"] --> A["统一教育 Agent"]
    A -->|直接解释| R["对话回复"]
    A -->|需要制作| P["RolePolicy · 授权与任务保护分流"]
    P -->|自由探索| D["Plan · 设计变量与观测量"]
    P -->|受保护或关联不明| X["限定为不泄露答案的原理演示"]
    X --> D
    D -->|已有依据足够| B["固定本版内容依据（ContentBaseline）"]
    D -->|需要补充| G["Grounding · 读取材料、检索、计算或求解"]
    G --> B
    B --> C["Author · 生成或局部修订"]
    C --> S["Sandbox · 离线安全与基础交互烟测"]
    S -->|通过| V["Review · 基础内容审核，按模型与任务追加检查"]
    S -->|失败| F["按失败原因处理"]
    V -->|失败| F
    F -->|实现问题且预算允许| C
    F -->|依据不足| Q["澄清或停止，保留上个可用版本"]
    V -->|通过| W["Publish · 提交不可变版本"]
    W --> L["Delivery · 授权与受众投影"]
    L --> T["Presentation · 组装展示副本"]
    T --> H["按用途完成复核后进入 Web / App"]
```

> 上图描述动态作品。静态图文复用创作入口与发布协议，按内容形态执行图文审核，无需启动互动沙箱。

### 2.2 主 Agent 与 Admin Workflow 逻辑职责

主 Agent 判断直接解释、制作新内容或修订已有版本。主动建议耗时制作时沿用[行动提议与执行授权](domain-conversation.md#行动提议与执行授权)，用户确认前不启动生成。

规划前分别确定两个正交条件：**任务保护**决定能否使用原始材料、是否追加防泄题审核；**科学声明**决定哪些结论需要独立核验。两者互不替代（学生自由探索欧姆定律仍要核对电流读数，受保护任务中的定性示意仍要检查答案泄露）。

优先演进现有 `edu.interactive_courseware` 与 `interactive-courseware`，实际拓扑、提示、模型和重试上限遵循 [Admin 配置契约](design-agent.md#配置铁律)。可在已有节点中完成的判断不额外串联一次 LLM 调用：

| 职责 | 何时执行 | 输出或失败处理 |
| :--- | :--- | :--- |
| **Plan** | 每次创建或修订 | 确定受众、现象、允许的操作、可观察变化与交付目标。仅当缺失信息改变模型选择时追问 |
| **Grounding** | 材料不足、事实待核实或需要计算时 | 从有权读取的材料、可信来源或确定性工具补充依据。存在冲突时先解决冲突 |
| **Author** | 依据明确后 | 生成自包含 HTML、交互说明及可独立阅读的静态内容。已有版本优先使用局部补丁 |
| **Sandbox** | 每个动态候选版本 | 检查离线安全、首屏和代表性交互，确认主要操作有效。按核验目标追加指定状态采样（含轨道几何验证） |
| **Review** | 动态发布前 | 独立检查内容、适用范围和受众安全，按需追加数值、运动关系或防泄题检查。基础审核可合并执行 |
| **Repair** | 可修复且仍有预算 | 实现错误修补后重跑预检。依据错误返回依据确认，重新生成受影响内容。超限停止 |
| **Publish** | 必经校验通过后 | Application 命令校验所有权、版本并发和核验结果，提交新版本。发布到资源库不等于对外分享 |

### 2.3 统一绘本与互动作品的生命周期

当前 `CreativeWork` 已继承 `EduArtifact`，`CreativeWorkVersion` 复用 `ArtifactVersion`。新版本统一收口到同一生命周期：

- **新作**：统一走 `EduArtifact` 的创建、详情、资源库、保存、修订、撤销与重做协议。新绘本保留 `creative_work`（图文块按页分组并保留稳定锚点），互动内容沿用 `interactive_courseware`。两种生成器共用所有权、版本并发、命令幂等与发布规则，分别保留适龄、防代写与运行安全校验。
- **历史兼容**：按版本载荷识别旧页面数组。新客户端仅用 `WardStoryPage` 只读展示旧版；对旧作的首次编辑由统一命令适配原页面，保留原有 ID、锚点和历史版本，后续版本由新阅读器打开。
- **禁止回退与混用**：新作不得调用过渡接口 `/v1/creative-works/*`，也不得因互动生成失败静默改做绘本。旧接口退役前须验证新旧版本切换、单页修订失败回滚及跨账号拒绝。

---

## 三、①层技术选型、11 类标准交互与跨学科原语

### 3.1 为什么收敛为单一标准 Web 主路径？
1. **不嵌入 GeoGebra（`github.com/geogebra/geogebra`）**：商用协议限制、Java/GWT 全量包达数 MB 且依赖外部 CDN 动态分片加载（违背零外网单文件约束）、且客户端 CAS 与重型编辑器在读学已由服务端 `ProblemSolving` 和 AI Agent 承担。
2. **不再以 JSXGraph（原轨 A）和强制私有控件（原轨 B）作为新生成主路径**：常规 K12 互动均可由**原生 SVG / Canvas 2D + 原生 HTML 控件 + Pointer Events + Three.js + KaTeX** 流畅实现，代码直观、LLM 预训练熟练度高，减少冷门库语法摩擦与跨阶段 ID 乒乓修复。此前落地的 `board-v1`、`reactive` 与 `scene_spec.py` 仅作只读兼容保留，不进入 `PRIMITIVE_CATALOG`。

### 3.2 11 类标准 K12 交互枚举选单

所有动态交互作品按知识点特点选用恰当组合，使用标准原生 HTML/SVG/Canvas + Pointer Events 实现（可拖动手柄统一标注 `data-draggable="true"`，需要被宿主快照读取的参数控件标注 `data-dx-param="<name>"` 与 `data-dx-unit="<unit>"`）：

| `kind` 枚举值 | 交互形态 | 典型 K12 场景 | 实现与触控规范 |
| :--- | :--- | :--- | :--- |
| `slider` | 连续/离散参数滑块 | 函数系数 $a,b,c$、地轴倾角、公转相位、焦距 $f$、电阻 $R$、滴定体积 | 原生 `<input type="range">`，`input` 事件实时重绘图形与读数 |
| `toggle` | 布尔图层/开关 | 辅助线显隐、受力正交分解、光路虚像、动点轨迹 Trace | 原生 `<input type="checkbox">` 或切换按钮，实时显隐图层 |
| `stepper` | 教学分步控制 | 竖式计算分步、割补推导、几何证明推演、生物过程步骤 | 上一步/下一步/步骤指示，**第 0 步默认不剧透** |
| `playback` | 时间轴播放控制 | 割补平移/旋转 180°、公转运动、抛体/碰撞、函数扫参动画 | `play` / `pause` / `step` / `requestAnimationFrame` 平滑过渡 |
| `drag_point` | 平面自由拖拽点 | 拖动三角形/多边形顶点、拖动向量终点 | Pointer Events + `setPointerCapture` + `touch-action: none` + `data-draggable="true"` |
| `drag_on_path` | 路径约束动点 | 沿平行线/线段/圆/抛物线滑动观察变与不变 | 拖动实时投影回合法路径 + `data-draggable="true"` |
| `drag_handle` | 1D 轴/角度/滑片拖拽 | 光具座拖蜡烛改物距 $u$、拖滑动变阻器滑片、调斜面倾角 $\theta$ | 轴向/角度约束 + 临界点吸附（如 $u=2f$）+ `data-draggable="true"` |
| `hotspot_select` | 分层结构点击探索 | 细胞器解剖、化学实验仪器说明、电路元件高亮 | 点击/聚焦高亮 + 详情卡片联动 |
| `predict_verify` | 猜测—验证微交互 | 先拖出预测位置或输入预测值，点击验证后比较预测与观察 | 课堂提问与 Ward 端防泄题启发探索 |
| `preset_state` | 教学关键帧预设 | 一键切至“$u=2f$ 等大实像”“$\Delta=0$ 相切”“夏至/冬至” | 一键切换典型临界状态，免手抖调参 |
| `reset_all` | 一键状态重置 | **所有交互作品标配** | 恢复初始参数、顶点位置、步骤与清空轨迹 |

**通用联动与触控规范**：
1. **单一数据源同步联动**：画布拖动与参数控件读写同一状态对象，禁止两套状态各自维护；
2. **世界坐标与像素解耦**：SVG `viewBox` 或 Canvas DPR 缩放自动适配 Web 宽屏与 App 竖屏；
3. **移动端触控友好**：可拖拽元素设置 `touch-action: none` 防滚动冲突，命中热区建议 $\ge 36\times36\text{px}$。

### 3.3 跨学科原语库与渐进披露对接

| `runtime_libs` ID | 状态 | 核心定位 |
| :--- | :--- | :--- |
| **原生 Web（空库或仅 `katex`）** | **默认主路径** | 2D 动态几何/面积推导/函数变换/动点/跨学科动画：直接用原生 SVG/Canvas 2D + 原生 HTML 控件 + Pointer Events 实现 |
| `katex` | **活跃** | 数学公式与化学方程式（内置 `mhchem` 扩展 `\ce{...}`） |
| `three` | **活跃** | 立体几何、3D 截面、空间向量或 3D 分子/天体交互模型（走强路径） |
| `arith` | **活跃** | 确定性算术竖式、分数条、数轴（唯一可走快路径的确定性模板） |
| `physics` | **活跃** | 受力分析图、串并联电路与欧姆定律仪表、凸/凹透镜光路图 |
| `chem` | **活跃** | 化学发生与集气装置、1–20 号原子/离子结构、酸碱中和滴定 pH 曲线 |
| `geom` | **活跃（仅静态）** | 条件完全固定的纯静态 2D 几何/函数参考配图 |
| `board-v1` / `reactive` | **历史只读兼容** | 保留在 `SUPPORTED_RUNTIME_LIBS` 与 `vendor/` 供历史产物回放，不参与新作品生成 |

---

## 四、内容依据（`ContentBaseline`）与科学实验可靠性边界

### 4.1 `ContentBaseline` 与版本不变量

将 `ContentBaseline` 作为不可变值对象与当前版本绑定，兼容已有求解基线，避免同一产物出现两套版本链：

| 信息 | 用途 | 四季实验示例 |
| :--- | :--- | :--- |
| **事实与来源** | 记录可追溯的事实和授权材料版本，必要时引用求解结果 | 地轴相对于轨道面法线的倾角约为 23.44° |
| **假设与适用范围** | 区分真实条件、教学简化与用户设置的反事实条件 | 假设圆轨道，忽略大气折射，比较不同倾角 |
| **约束和可验证关系** | 声明变量、单位、可取范围及独立检查方法 | 固定纬度与公转位置，改变倾角并观察正午太阳高度 |
| **可信程度与未核实项** | 标明核验范围，约束交付声明 | 可说明日照几何关系，不能据此预测某城市气温 |

- **兼容旧版**：沿用 `interactive_courseware` 类型、产物 ID、版本号与已有引用。旧版按原基线读取，禁止重算历史摘要；私有答案和内部核验记录不得进入学生展示副本。
- **区分操作与修订**：拖动滑块、播放或复位仅改变运行态，不生成版本；要求保存新假设、改模型或换材料才产生新版本。平台能证明计算、脚本、数据及交互绑定未变时（如纯样式修订），可复用原数值核验结果，但仍须检查最终展示与受众安全（模型自报“仅改样式”不足以跳过检查）。
- **失败处理**：未通过沙箱或审核的 HTML 不交付；初次失败仅可展示独立审核通过的静态说明并标明互动不可用；修订失败保留原可用版本。

### 4.2 科学实验能力范围与分级核验

运行正常只能证明交互可用；科学结论必须有独立依据，不能让生成脚本同时提供计算结果和唯一判定标准。

| 能力范围 | 代表场景 | 交付要求 |
| :--- | :--- | :--- |
| **已有确定性组件** | 力的合成、简单串并联电路、薄透镜、简化酸碱滴定 | 在组件支持的参数范围内核对读数、单位和图示 |
| **可用现有引擎实现，需逐项验证** | 季节与日照、单摆、月相、细胞分裂 | 数值模型使用独立公式或参考数据；过程演示检查关键阶段、顺序与图文一致性 |
| **教学近似** | 气流、天气系统、分子扩散 | 明示模型假设与省略因素，只解释核验范围内的现象 |
| **缺少可信模型或外部能力** | 任意试剂混合预测、工程级流体仿真、实时仪器采集 | 说明能力边界，不输出伪造的实测数据或精确预测 |

#### 按实际声明分级核验强度

| 交付形态 | 适用条件 | 发布前必须满足 |
| :--- | :--- | :--- |
| **定量模型** | 核心读数有独立公式、可信参考数据或可复核的确定性组件 | 在默认值、有效边界和至少一个中间值取样；按独立依据给出期望值、单位和容差并核对实际输出。作者脚本重复计算自身结果不算独立核验 |
| **原理示意模型** | 目标是解释方向、顺序、结构或定性趋势，缺少可靠数值依据 | 明示“原理示意”及关键简化，保留内容审核和基础交互烟测。展示副本标明为「原理示意模型」，不展示未经核实的精确预测，不标记为已通过定量核验 |

### 4.3 动画科学关系的独立几何观测

通用 DOM 烟测无法单独证明动画运动符合科学规律。对已登记的受控场景，由 [html_sandbox_executor/server.py](../../duxue-server/html_sandbox_executor/server.py) 执行独立观测：
- **公转与地轴朝向校验（`svg[data-dx-model="orbit"]`）**：在固定观察坐标系中暂停于 `[0, 90, 180, 270]` 四个公转相位，通过 `getScreenCTM()` 读取实际绘制的地轴端点（`line[data-dx-axis]`）、地球（`circle[data-dx-earth]`）与太阳（`circle[data-dx-sun]`）世界坐标；
- **几何断言**：检查地轴穿过地球中心、四相位地轴单位向量与初始方向夹角在容差内（未随公转指向太阳），且日地连线方向确实随相位改变；
- **诚实边界**：任意 Canvas 或自定义脚本未暴露可靠几何信息时，不采信作者自报方向作为通过依据，改用平台可观测的受控 SVG/3D 组件或退回已审核的分步示意。

---

## 五、Playwright 沙箱烟测与宿主按需快照协议

### 5.1 沙箱预运行校验步骤（`media.script_sandbox_prerun`）
1. **原生 DOM 真实交互驱动**：首屏非白屏且无报错截图后，自动驱动 `<input type="range">`（至多 3 个）、`[data-draggable]` / `[data-ms-drag]`（至多 2 个）、`<input type="checkbox">`（至多 2 个）、分步/预设 `<button>`（至多 3 个）及重置按钮，断言操作后画布/读数确有变化且过程零 JS 报错；
2. **报错可定位**：捕获 `pageerror` 完整调用栈回传 `courseware.revise`；
3. **规划边界**：仅确定性 `arith` 可走快路径 `courseware.author-fast`，其余动态交互一律走强路径 `courseware.author`；历史 `board-v1`/`reactive` 产物保持只读兼容。

### 5.2 追问时由宿主按需拉取一次快照

1. **触发**：仅在互动页内按下语音追问或点击「问问当前画面」时读取一次（以按下时的画面为准）。读取与录音并行，取消录音即丢弃；拖动、播放、切换步骤**不主动上报**。
2. **读取**：平台通过 [mathstage-state.js](../../duxue-server/app/infrastructure/media/vendor/mathstage-state.js) 注入只读读取器，按不可变源码的登记清单读取输入与可见结果。字段和对照检查见[轻量实验协议](topic-mathstage-learning-reliability.md#42-stage-observation-v2)。Web 与 App 共用受控 `mathstage:read` 消息契约，生成脚本无需自行埋点，严禁开放任意 DOM 抓取。
3. **绑定与校验**：宿主绑定 `thread_id`、`artifact_id`、`version` 与容器实例 `generation`；服务端 [stage_observation.py](../../duxue-server/app/application/queries/stage_observation.py) 再次核验所有权、来源消息可见性与参数 `[min, max]` 范围。快照仅随本轮追问进入模型上下文（标为 `untrusted_view_state`），不能作为授权、科学真值或理解进步证据。
4. **失效**：切换对话、版本、作品或退出页面立即作废待处理读取；超时、无登记控件或数据异常时照常发送追问，不沿用旧值。

---

## 六、学生自学、成人授课与安全边界

### 6.1 规划前分流保护范围（`RolePolicy`）

| 场景 | 处理方式 |
| :--- | :--- |
| **自由探索** | 无相关受保护任务时，动态作品执行离线安全、首屏与基础交互烟测、独立内容审核及第四节适用的科学核验；**无需逐状态防泄题扫描** |
| **关联受保护任务** | 沿用 `Tutoring` 答案保护。优先生成抽象关系或替代数据；审核覆盖原始材料、脚本内嵌数据、静态降级、可达步骤与关键控件组合，无法排除泄露时不下发动态版本 |
| **关联不明** | 有受保护任务但引用不清时先澄清，或仅用脱离原题的安全示意；不能仅凭模型自报“自由探索”解除已有保护 |

- **等待时间**：拖动、缩放与复位等浏览器内操作不发起生成；对新建和修订按保护范围分别统计阶段耗时与重试率。
- **成人授课 vs 学生自学**：成人沿用[受众交付接口](domain-artifact-workspace.md#受众交付接口)整份复核；学生自学仅开放 `ward_approved` 且 `delivery_grade == "verified"` 的本人可访问版本，无需教师先走投屏流程。

### 6.2 容器隔离与体积预算
1. **沙箱隔离零松动**：所有 `vendor/` 脚本以**本地离线内联**方式注入，严格维持 `<iframe sandbox="allow-scripts">`（禁 `allow-same-origin`）与 CSP `default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:;`。
2. **体积预算**：维持 `MAX_RAW_HTML_BYTES` 上限保护，不注入 925KB 的重型第三方图表运行时，确保移动端 WebView 秒开。

---

## 七、圈选式精准局部修订与阅读态可视化 Diff 协议

### 7.1 已落地基线与统一修订协议（`Target × Operation × WriteBoundary`）

无论是**圈选页面块/节点**还是**纯自然语言描述**发起修订，均进入同一套两阶段协议（**严禁局部失败静默降级为整页重写 `force_full_html`**）：

1. **持久锚点**：课件首次生成入库前，由服务端 HTML 解析器注入 `data-duxue-block-id="blk-*"` 与 `data-duxue-node-id="node-*"`，圈选时携带 `target_block_id`/`target_node_id` 与 `base_version_id`。
2. **Stage 1 · 修订计划解析**：正交拆分 `target`（改哪里：`node | block | multi_block | global`）与 `operation`（做什么）及 `write_boundary`（写入区间）。定位不明或意图不完整时**保留原版并提示澄清**。
3. **Stage 2 · 最小上下文切片与 5 类 Typed Ops**：

| 补丁类型 | 适用修改要求 | LLM 返回载荷 | 服务端落盘与写入边界 |
| :--- | :--- | :--- | :--- |
| `replace_text` / `replace_formula` | 改文字、改推导表述、改单条公式 | 仅新纯文本或新 LaTeX（禁 HTML/JS） | 定位原始源码 `[start, end)` 直接切片替换，**区外字节零改动** |
| `update_css` | 改浅/深色主题、配色、局部样式 | 纯 CSS 规则或 `:root` 变量覆盖 | 注入/更新 `<style data-duxue-theme-override="1">`，不动 `<body>` 与 `<script>` |
| `insert_after_block` | 在目标区域后补充 1 问和讲解 | 新增 `<section>` HTML 片段 | 自动分配新锚点插在目标块末尾，新结论须经独立复核 |
| `replace_block_html` | 单块卡片重排或局部结构调整 | 目标块内部 HTML 片段 | 替换目标块源码区间 `[start, end)` |
| `update_block_and_script` | 改交互逻辑或跨块联动 | 目标块 HTML + 关联 `<script>` 片段 | 白名单复核后替换，**强制过 Playwright 真实交互与非全屏门禁** |

### 7.2 连续修订版本树、防冲突与阅读态可视化 Diff

1. **版本树语义（`A → B → C`）**：记录 `parent_version_id`，区分 `accepted_version_id` 与 `preview_version_id`；事务写时（`FOR UPDATE`）复核基线，挡住并发迟到写入。
2. **非全屏布局门禁**：在工作台实际非全屏面板宽度下断言题面无遮挡、模式可切换、播放与控件在视口内可达。
3. **三层阅读态 Diff**：
   - **文字**：聚焦改动块、句级删增高亮、一键切换「修订对比 / 最终效果」；
   - **公式**：旧公式与新公式完整排版对照；
   - **图形或动画**：固定到同一块、同一步、同一组滑块值并暂停对比 `v_{parent}` 与 `v_{current}`。

---

## 八、分阶段演进路线与验收目标

| 阶段 | 核心交付 | 验收目标 |
| :--- | :--- | :--- |
| **Phase 1：原生 Web 主路径 + 原生 DOM 烟测（已完成）** | 收敛为原生 SVG/Canvas 2D + HTML 控件 + Pointer Events；11 类标准交互入 Prompt；动态走强路径；沙箱 `_exercise_native_controls`、`pageerror` 堆栈回传与初版 DOM 圈选 | 固定 K12 回归集首次/修复后通过率、第 0 步无剧透、历史 `board-v1`/`reactive` 兼容全绿 |
| **Phase 2A：金标准局部修订链路 + 版本树 + 阅读态 Diff** | 持久锚点注入 + `replace_text`/`replace_formula` 区间替换 + `parent_version_id` 版本树与事务写时复核 + 三层阅读态 Diff + 非全屏门禁 | 连续 `A → B → C` 修订、撤销精确回 `B`、未选区字节零改动、记录 TTLP/TTV P50/P95 |
| **Phase 2B-1：创作解耦、分级核验与轨道独立校验（当前推进）** | 无题图请求允许生成原理演示（不触发缺题拒绝）；`ContentBaseline` 与定量/原理示意分级核验；公转地轴几何独立观测校验 | 四季演示免题干生成；北纬 40° 0° 倾角高度约 50°、23.44° 夏至约 73.44°/冬至约 26.56°；地轴方向错误或假读数必拦截 |
| **Phase 2B-2：统一作品协议、Ward 自学与按需追问（当前推进）** | 新绘本与互动作品统一走 `EduArtifact` 协议；开放 Ward 互动创作、自学交付与 Flutter `InteractiveStage`/`WardStagePage`；双端按需快照追问打通至下游导师 | Android 真机创建、拖动、复位、保存、重开；跨账号/跨角色/借动画套答案必拒；连续拖动零上报，取消/超时/切对话不带旧快照 |
| **Phase 3：高难多级隐式几何约束按需评估（远期）** | 仅在真实业务确认刚需时评估受控几何约束求解辅助，不污染原生 Web 主路径 | 高考/竞赛级多级约束动点题可控支持，不拉低常规 K12 首通率 |
