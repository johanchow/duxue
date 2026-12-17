# 读学系统 — MathStage 全学科交互引擎与协议专题设计

> 状态：演进收敛设计（v2.3 · 2026-12-12）  
> 归属域：`ArtifactWorkspace` 渲染与沙箱基础设施子域（`Duxue MathStage Runtime`）  
> 关联：[ArtifactWorkspace Domain 设计](domain-artifact-workspace.md) · [前端统一架构设计](ARCHITECTURE-frontend.md) · [Agent 与 Workflow 配置](design-agent.md) · [沙箱与原语注入实现](../../duxue-server/app/infrastructure/media/html_sandbox.py)

> 创作与交付演进见[通用教育互动创作能力及差异对照](topic-mathstage-interactive-v2.md#二与原版的差异)。本文继续维护运行时、交互协议与局部修订规范。

> [!IMPORTANT]
> **【必读 · 核心需求目标】**
> 1. **K12 讲解与解题过程清晰**：分步演播从第 0 步初始条件出发（绝不初始态剧透），每步粒度清晰、有因果动效（如割补平移、旋转 180° 拼合、辅助线渐显），口语化讲解与公式/数值严格服从核验基线。
> 2. **真正可交互（类 GeoGebra 实时体验）**：支持在画布上直接操作（如拖动几何顶点/动点、移动物理图中的物体/滑片）以及按知识点从标准交互枚举中选用实时控件，操作后图形、几何/物理关系与公式读数**立刻同步实时生效**，并配备一键复位。
> 3. **可假设变换（通过 LLM 进行改题与迭代修订）**：教师/家长可通过自然语言对话要求 LLM 改题、改条件、改数字或变换图形假设，经 `ProblemSolving` 独立复核与局部修订后生成可追溯的新版本课件继续演示。
> 4. **高首通率与工程简洁（标准 Web 生态唯一主路径）**：优先使用 LLM 预训练最熟练的**标准 Web 生态（原生 SVG / Canvas 2D + 原生 HTML 控件 + Pointer Events + Three.js + KaTeX）**，不再维护双套实现路径，**严禁为了小众场景强迫模型编写冷门库（如 JSXGraph）或重型私有 DSL** 导致生成失败率飙升；动态交互课件默认走强模型路径。
> 5. **真实交互可用性门禁**：沙箱不仅验“首屏不报错 + 非白屏 + 零外网 CSP”，还须**直接驱动真实 DOM 控件**（原生滑块/开关/按钮/`[data-draggable]` 拖点等）验证“零 JS 运行时错误（报错带函数堆栈）+ 操作后画面或读数确有变化 + 复位无异常”。
> 6. **精准局部修订、防冲突与阅读态可视化对比（类 Cursor 迭代体验）**：**圈选元素与纯自然语言描述共用同一套修订协议**——系统先正交确定「目标 `target`」「操作 `operation`」与「写入范围 `write_boundary`」，再基于当前版本应用类型化补丁（Typed Ops）并执行原始源码区间 `[start, end)` 替换（严禁局部失败静默降级整页重写），保证区外字节零改动；定位不明或意图不完整时保留原版并澄清；通过 `parent_version_id` 版本树、写时事务基线复核与非全屏布局可见性门禁，支持 `A → B → C` 连续迭代与精确撤销；并在阅读态提供文字内联修订、公式完整新旧对照与图形/动画同状态暂停对比。
> 7. **视图清晰与结构去冗余**：课件主体不再重复堆砌对话侧已有的概括标题，直接从完整题面与演示开始；同时提供“分步动画演示”与“完整解析直铺”两种形态时，必须通过显式模式切换栏切换（而非易误解为先后关系的双栏并排），且未全屏态下保持默认动画视图与播放控制栏清晰可达。

> **命名说明**：沿用历史代码与容器标识 `MathStage`（`MathStageHost`、`mathstage-*.js`、`runtime_libs`）保持兼容，但本专题面向 **K12 全学科（数学、物理、化学、生物等）** 互动课件与原理探索演示。

---

## 一、背景与 v2.0 架构收敛结论

### 1.1 实践复盘（为什么放弃 v1.0 双轨私有内核）
v1.0 阶段曾尝试引入双轨私有内核——**轨 A（JSXGraph + `board-v1` + 声明式私有 DSL `BoardSceneSpec`）** 与 **轨 B（`mathstage-reactive` 强制私有控件工厂）**，并由上游 `courseware.plan` 提前编造跨阶段 `learning_actions`。真实端到端调试暴露出三个结构性问题：
1. **冷门库与私有 DSL 语法摩擦**：JSXGraph 在 LLM 预训练中远不如原生 SVG / Canvas 2D / Three.js 熟悉，且 API 反直觉（如 `setPosition(JXG.COORDS_BY_USER, [x, y])`、`board.select()` 返回 `ElementsGroup`），导致高频率运行时报错；
2. **跨阶段 ID 死绑导致乒乓修复**：由轻量规划模型（`qwen3.8-flash`）提前凭空编造 `control_id` 与中文结论 `expected_text`，与下游作者反复冲突，耗尽 2 次修复额度降级为静态草稿；
3. **复杂交互误走快路径**：动态几何交互课件被分流到快路径小模型，与 Three.js 走强路径形成鲜明反差。

### 1.2 v2.0 收敛后的四层产品模型（单一主路径）

| 层次 | 建设方 | 职责定位 | 读学落点 |
| :--- | :--- | :--- | :--- |
| **① 底层运行底座** | 平台方（离线内置） | 离线安全沙箱 CSP、标准 Web 能力（原生 SVG / Canvas 2D / Pointer Events）+ 高价值确定性扩展（`katex` / `three` / `arith` / `physics` / `chem` / 静态 `geom`） | `vendor/` 按需离线注入（`runtime_libs`） |
| **② 内容创作与改题修订** | 平台方（AI Agent） | 结合 `VerificationBaseline` 生成自包含交互 HTML 课件，并承接教师/家长对话**改题与假设变换**（局部 Patch 修订 + 复核） | `EduAgentOrchestrator` + `interactive-courseware` Workflow（动态交互走强路径 `courseware.author`） |
| **③ 标准交互枚举选单** | 平台方规范 | 用 11 类标准 K12 交互枚举统一规范交互形态与触控体验，避免课件退化为静态 PPT 或出现非标手势 | `PRIMITIVE_CATALOG` + `interaction_guidelines`（11 类标准交互枚举） |
| **④ 教学消费与探索** | Guardian / Ward 双端 | 成人全屏授课与现场互动演示；学生防泄题边界下的原理动手探索 | Web `MathStageHost`（`iframe sandbox`）+ App `webview_flutter` |

---

## 二、①层技术选型结论（单一标准 Web 主路径）

### 2.1 为什么不直接嵌入 GeoGebra 源码引擎，也不再作为主路径使用 JSXGraph？
1. **不嵌入 GeoGebra（`github.com/geogebra/geogebra`）**：商用协议限制、Java/GWT 全量包达数 MB 且依赖外部 CDN 动态分片加载（违背零外网单文件约束）、且客户端 CAS 与重型编辑器在读学已由服务端 `ProblemSolving` 和 AI Agent 承担。
2. **v2.0 结论——不再以 JSXGraph（原轨 A）和强制私有控件（原轨 B）作为新生成主路径**：
   - 常规 K12 讲解与互动（图形面积割补平移/旋转拼合、等底等高拖顶点、函数参数变换、动点、光具座拖蜡烛、电路滑片、滴定曲线）均可通过**原生 SVG / Canvas 2D + 原生 HTML 控件 + Pointer Events**流畅实现，代码直观、视觉清爽、LLM 预训练熟练度高，减少冷门库语法摩擦。
   - **新生成收敛为单一主路径**，不再维护“JSXGraph 轨 A vs 原生 Web”双套实现路径。此前本分支已落地的 `board-v1`、`reactive` 与 `scene_spec.py` 仅作为只读兼容能力保留在 `SUPPORTED_RUNTIME_LIBS` 中，确保历史产物与已有回归测试可正常打开，**不再进入 `PRIMITIVE_CATALOG` 参与新课件规划**。

### 2.2 v2.0 渲染与验收拓扑

```mermaid
flowchart TB
    subgraph L2["② 内容创作与改题修订 · LLM Author / Revise"]
        A1["强路径 courseware.author<br/>按 11 类标准交互枚举生成原生 SVG/Canvas 2D 或 Three.js 互动课件"]
        A2["圈选局部修订 / 对话改题<br/>锚点切片 · Typed Ops（5类补丁）· ProblemSolving 复核"]
    end

    subgraph L1["① 离线运行底座 · vendor/ 按需注入 (runtime_libs)"]
        W1["标准原生 Web 能力（默认主路径）<br/>原生 SVG / Canvas 2D · 原生 HTML 控件 · Pointer Events"]
        W2["按需离线扩展库<br/>katex (含 mhchem) · three (3D) · arith (竖式) · physics · chem · 静态 geom"]
    end

    subgraph VERIFY["Playwright 真实交互沙箱与独立审核"]
        V1["静态安全门禁 + 首屏零报错/非白屏 + 截首屏图"]
        V2["原生 DOM 真实交互烟测<br/>自动驱动 range/checkbox/button/[data-draggable] + 复位 + pageerror 堆栈"]
        V3["独立异构教研审核 (courseware.review)"]
        V1 --> V2 --> V3
    end

    A1 --> W1
    A1 --> W2
    A2 --> W1
    W1 --> V1
    W2 --> V1
```

---

## 三、11 类标准 K12 交互枚举选单

为避免课件退化为“只有上一步/下一步的静态翻页 PPT”，也避免出现移动端不可用的怪异手势（如右键菜单、隐蔽快捷键），所有动态交互课件均按知识点特点，从以下 **11 类标准交互枚举**中选用恰当组合，使用标准原生 HTML/SVG/Canvas + Pointer Events 实现（可拖动手柄统一标注 `data-draggable="true"`）：

| `kind` 枚举值 | 交互形态 | 典型 K12 场景 | 实现与触控规范 |
| :--- | :--- | :--- | :--- |
| `slider` | 连续/离散参数滑块 | 函数系数 $a,b,c$、图形底/高、焦距 $f$、电阻 $R$、滴定体积 | 原生 `<input type="range">`，`input` 事件实时重绘图形与读数 |
| `toggle` | 布尔图层/开关 | 辅助线显隐、受力正交分解、光路虚像、动点轨迹 Trace | 原生 `<input type="checkbox">` 或切换按钮，实时显隐图层 |
| `stepper` | 教学分步控制 | 竖式计算分步、割补推导、几何证明推演、生物过程步骤 | 上一步/下一步/步骤指示，**第 0 步默认不剧透** |
| `playback` | 时间轴播放控制 | 割补平移/旋转 180°、动点运动、抛体/碰撞、函数扫参动画 | `play` / `pause` / `step` / `requestAnimationFrame` 平滑过渡 |
| `drag_point` | 平面自由拖拽点 | 拖动三角形/多边形顶点、拖动向量终点 | Pointer Events + `setPointerCapture` + `touch-action: none` + `data-draggable="true"` |
| `drag_on_path` | 路径约束动点 | 沿平行线/线段/圆/抛物线滑动观察变与不变（如等底等高面积不变） | 拖动实时投影回合法路径 + `data-draggable="true"` |
| `drag_handle` | 1D 轴/角度/滑片拖拽 | 光具座拖蜡烛改物距 $u$、拖滑动变阻器滑片、调斜面倾角 $\theta$ | 轴向/角度约束 + 临界点吸附（如 $u=2f$）+ `data-draggable="true"` |
| `hotspot_select` | 分层结构点击探索 | 细胞器解剖、化学实验仪器说明、电路元件高亮 | 点击/聚焦高亮 + 详情卡片联动 |
| `predict_verify` | 猜测—验证微交互 | 先拖出预测位置或输入预测值，点击验证后比较预测与观察 | 课堂提问与 Ward 端防泄题启发探索 |
| `preset_state` | 教学关键帧预设 | 一键切至“$u=2f$ 等大实像”“$\Delta=0$ 相切”“等腰直角三角形” | 一键切换典型临界状态，免手抖调参 |
| `reset_all` | 一键状态重置 | **所有交互课件标配** | 恢复初始参数、顶点位置、步骤与清空轨迹 |

### 3.2 通用状态、触控与多视图规范
1. **单一数据源同步联动**：画布拖动与参数控件读写同一状态对象；拖动图形实时更新公式/数值读数，调滑块/点击预设实时更新图形，禁止两套状态各自维护。
2. **世界坐标与像素解耦**：几何/物理计算在清晰坐标系执行；SVG `viewBox` 或 Canvas DPR 缩放自动适配 Guardian Web 宽屏/全屏授课与 App 竖屏容器。
3. **移动端触控友好**：所有可拖拽元素设置 `touch-action: none` 防页面滚动冲突，并保证足够的命中热区（建议不小于 `36×36px`）。

---

## 四、跨学科原语库与渐进披露对接

沿用 [html_sandbox.py](../../duxue-server/app/infrastructure/media/html_sandbox.py#L15-L50) 的 `SUPPORTED_RUNTIME_LIBS` 与渐进披露机制（`courseware.plan` 仅从活跃 `PRIMITIVE_CATALOG` 挑选原语，不再规划 `board-v1`/`reactive`）：

| `runtime_libs` ID | 状态 | 核心定位 |
| :--- | :--- | :--- |
| **原生 Web（空库或仅 `katex`）** | **默认主路径** | 2D 动态几何/面积推导/函数变换/动点/跨学科动画：直接用原生 SVG/Canvas 2D + 原生 HTML 控件 + Pointer Events 实现，零冷门库摩擦 |
| `katex` | **活跃** | 数学公式与化学方程式（内置 `mhchem` 扩展 `\ce{...}`） |
| `three` | **活跃** | 立体几何、3D 截面、空间向量或 3D 分子/天体交互模型（走强路径） |
| `arith` | **活跃** | 确定性算术竖式（`longDivision`/`verticalMul`/`verticalAddSub`）、分数条、数轴（唯一可走快路径的确定性模板） |
| `physics` | **活跃** | 受力分析图、串并联电路与欧姆定律仪表、凸/凹透镜光路图（支持拖动物体与 $F/2F$ 吸附） |
| `chem` | **活跃** | 化学发生与集气装置、1–20 号原子/离子结构、酸碱中和滴定 pH 曲线 |
| `geom` | **活跃（仅静态）** | 条件完全固定的纯静态 2D 几何/函数参考配图；动态 2D 交互无需选此项 |
| `board-v1` / `reactive` | **历史只读兼容** | 保留在 `SUPPORTED_RUNTIME_LIBS` 与 `vendor/` 供历史产物回放与兼容测试，不进入 `PRIMITIVE_CATALOG`，不再用于新课件生成 |

---

## 五、Playwright 沙箱交互行为自动验收协议

承接 [domain-artifact-workspace.md §7.3](domain-artifact-workspace.md#L652-L660) 的“技术可用与交互行为 + 客观真值”验收要求，解决仅验首屏不白屏的盲区：

### 5.1 沙箱预运行校验步骤（`media.script_sandbox_prerun`）
在首屏无报错 + 非白屏 + 截首屏图之后，执行**有界真实交互烟测**（单次总时长受既有沙箱墙钟预算约束）：
1. **原生 DOM 真实交互驱动（主路径）**：首屏截图在操作前采集。对标准原生 HTML/SVG/Canvas 课件，沙箱自动探测页面可见的：
   - `<input type="range">` 滑块（至多 3 个）：执行 `Home`/`End` 键盘移动、失焦去除焦点环后，断言滑块值变化且画布/页面确有视觉或文本变化（拦截无事件监听的“死滑块”）；
   - `[data-draggable]` / `[data-ms-drag]` 拖动手柄（至多 2 个）：执行连续指针拖动（`move → down → move → up`），断言过程零 JS 报错；
   - `<input type="checkbox">`（至多 2 个）、分步/预设 `<button>`（至多 3 个）及重置按钮（`重置`/`复位`/`重播`/`Reset`）：执行真实点击，断言过程零 JS 报错。
2. **报错可定位（`pageerror` 堆栈回传）**：捕获任意 JS 运行时错误时附带函数调用栈，使 `courseware.revise` 能够精准定位修复，不再盲猜。
3. **规划与路由边界**：`courseware.plan` 仅负责原语多选与复杂度分级；仅确定性 `arith` 允许走快路径 `courseware.author-fast`，其余动态 2D/3D 交互课件一律走强路径 `courseware.author`。不再由上游轻量规划模型提前编造具体 DOM/控件 ID 或中文结论 `expected_text` 跨阶段死绑下游作者。
4. **历史与扩展兼容**：既有通过 `window.__MATHSTAGE_CONTROLS__` / `learning_actions` / `window.__MATHSTAGE_SCENE_STATE__()` 登记的产物仍完整兼容原有控件驱动与独立几何状态校验（路径垂距、垂足垂直度、渲染顶点鞋带公式面积比对与复位恢复）。

---

## 六、圈选式精准局部修订与阅读态可视化 Diff 协议

### 6.1 已落地基线与实测暴露的根因（2026-12-12）
当前已落地第一版圈选追问与版本确认闭环：
- **沙箱 DOM 块圈选器**：[html_sandbox.py](../../duxue-server/app/infrastructure/media/html_sandbox.py) 注入块级拾取脚本，通过 `contracts/render/contract.json` 登记的 Bridge 事件回传选中区域给 `MathStageHost` 与 `Workspace`，与当前对话共用 Thread 追问；
- **版本确认与去冗余**：`Artifact.tsx` 提供新版确认条（接受 / 回退上一版），同步生成短标题给对话与课件（课件内不再重复输出冗余 `header/h1`），并约束动画/直铺以显式模式切换栏呈现；
- **流式防卡死**：模型流式调用具备墙钟总超时兜底（[components.py](../../duxue-server/app/infrastructure/ai/components.py)）。

实测暴露出三项必须收口的结构性短板：
1. **圈选未映射到可写源，且失败会静默整页重写**：圈选内容仅以自然语言前缀拼入 `instruction`，后端仍将整份 `current_html`（15–30KB）喂给 `courseware.revise`；一旦纯字符串 `patches` 因空格/缩进未命中，自动触发 `force_full_html` 二次整页重写——既慢，又顺手改坏未圈选区域；
2. **缺少版本树与布局可见性门禁**：现有 `acceptedVersion` + `version - 1` 无法表达 `A → B → C` 连续迭代与迟到写入防护；且两次修改后页面变乱既可能是版本错位，也可能是串行整页重写破坏布局——仅验“标签闭合 + 零 JS 报错”拦不住“解析盖住动画、播放键被挤出视口”；
3. **缺少阅读态可视化 Diff**：纯版本切换难以直接看出文字、公式、图形或动画的具体变化。

### 6.2 统一修订协议：`Target × Operation × WriteBoundary` 与类型化补丁（Typed Ops）

底层资产依然保持**标准自包含 HTML / CSS / JS**（不造重型私有 DSL）。无论用户通过**圈选元素**还是**纯自然语言描述**发起修订，均进入同一套两阶段协议：**先定计划（定位到哪里 × 要做什么 × 允许写哪里），再打补丁**。

1. **所见即所写（持久锚点与粒度透明）**：
   - 课件首次生成入库前，由服务端 HTML 解析器（而非模型手写）为语义块及细粒度可编辑节点注入持久锚点：`data-duxue-block-id="blk-*"`（顶层块）与 `data-duxue-node-id="node-*"`（文字段落、单条 KaTeX 公式、独立 SVG 标注元素）；锚点在插入、重排与后续修订中继承；
   - 圈选时前端**立刻高亮真实可编辑范围**（Canvas 位图舞台或历史未标注课件若只能定位到整座舞台，提交前即明示该粒度），提交时携带 `target_block_id`/`target_node_id` 与 `base_version_id`。
2. **Stage 1 · 修订计划解析（正交拆分 `target` 与 `operation`，严禁混成单一路由枚举）**：
   - **`target`（改哪里）**：`{ scope: "node" | "block" | "multi_block" | "global", anchor_ids: [...], status: "resolved" | "ambiguous" | "not_found" }`。圈选请求直接 `resolved`（0 定位耗时）；纯描述请求由模型读取 1–2KB 的块/节点索引表做语义定位（不靠关键词正则）；
   - **`operation`（做什么）**：`{ op: "replace_text" | "replace_formula" | "update_css" | "insert_after_block" | "replace_block_html" | "update_block_and_script", intent_status: "clear" | "needs_clarification", clarification_question?: string }`。例如：「把步骤 2 改成深色」解析为 `target=blk-2` × `op=update_css`（局部样式而非全局）；「把步骤 2 那个公式改一下」即使 `target=node-7` 已命中，因 `intent_status=needs_clarification` 也不会过早动手乱改；
   - **`write_boundary`（写入边界）**：服务端根据 `target` + `operation` 锁定本轮允许写入的源码区间 / CSS 作用域 / 插入点。只要 `target.status != "resolved"` 或 `intent_status == "needs_clarification"`，**直接保留原版并提示澄清或引导点选，绝不过早动手**。
3. **Stage 2 · 最小上下文切片与 5 类类型化补丁（Typed Ops）**：
   - 仅将 `write_boundary` 对应的目标源码片段 + 整页大纲 + 按需依赖（`:root` CSS 变量表 / 关联 `<script>` / 新问独立求解基线）发给修订模型，**不传整页 HTML**；

| 补丁类型 | 适用修改要求 | LLM 返回载荷 | 服务端落盘与写入边界 |
| :--- | :--- | :--- | :--- |
| `replace_text` / `replace_formula` | 改文字、改推导表述、改单条公式 | 仅新纯文本或新 LaTeX（禁 HTML/JS） | 解析器定位原始源码 `[start, end)` 区间直接切片替换，**区外字节零改动** |
| `update_css` | 改全局或指定块的浅/深色主题、配色、浮动样式 | 纯 CSS 规则或 `:root` 变量覆盖（可按 `[data-duxue-block-id]` 限定局部） | 注入/更新 `<style data-duxue-theme-override="1">`，不动 `<body>` 与 `<script>` |
| `insert_after_block` | 在选中或定位到的区域后补充 1 问和讲解 | 新增单个 `<section>` HTML 片段（禁 script/style/on*） | 自动分配不冲突的新锚点并原子插在目标块源码末尾，原有块字节零改动；涉及新结论须先经独立复核 |
| `replace_block_html` | 单块卡片重排或局部结构调整 | 目标块内部 HTML 片段（禁 `<style>`/`<script>`/`on*`） | 替换目标块源码区间 `[start, end)`，不整页重序列化 |
| `update_block_and_script` | 改交互逻辑（如增加点击效果、滑块联动）或跨块联动 | 目标块 HTML + 关联 `<script>` 片段（及显式 `linked_blocks` 与理由） | 服务端复核可写白名单后替换，**强制过 Playwright 真实交互与非全屏布局门禁** |

4. **硬禁止规则**：定位失败、意图不明、补丁不合法或依赖不明时**保留原版并显式提示**，**严禁局部请求静默降级为整页生成（`force_full_html`）**。

### 6.3 连续修订版本树、防冲突与非全屏布局门禁

1. **版本树语义（`A → B → C` 产品验收）**：
   - 每个候选版本持久化记录真实 `parent_version_id`，前端区分 `accepted_version_id` 与 `preview_version_id`；
   - **验收闭环**：从 `A` 改出 `B` → 预览 `B` 时继续改出 `C` → 对比 `C` 时看到相对 `B` 的差异 → 撤销 `C` 精确回到 `B`；另一标签页基于 `A` 的迟到请求不得覆盖 `B` 或 `C`；
   - **事务写时复核**：不仅在修订开始时校验，必须在**生成完成、推进版本指针的数据库事务内（`FOR UPDATE`）再次校验基线**，挡住并发迟到结果。
2. **非全屏布局可读性门禁**：
   - 仅校验“标签闭合 + 节点存在 + 零 JS 报错”不足以防止排版崩坏；
   - 须在**非全屏工作台实际面板宽度**下，对真实课件连续执行两次局部修订，断言：题面可读无遮挡、动画与直铺模式可切换、播放/步进键在视口内可见且可点击、交互控件驱动后关键读数仍更新。

### 6.4 耗时拆解与渲染态可视化 Diff 协议

1. **三段耗时实测指标（按改动类型分层验收，不空设静态秒数）**：
   - **简单字段与主题样式修改**（`replace_text` / `replace_formula` / `update_css`）：以秒级可见预览为目标；仅对零脚本风险的纯文本/纯公式开放原位即时预览，后台并行完成完整候选版校验后再开放「接受」；
   - **创作、联动或求解复核类修改**（`insert_after_block` / `update_block_and_script` / 改题重算）：分别衡量 **定位耗时（Locate）**、**预览生成耗时（TTLP）** 与 **沙箱/复核验证耗时（TTV）**，同步统计**意外升级为联动修改的比例**，用真实课件集记录 P50/P95。
2. **三层阅读态可视化 Diff（无需引入通用富文本 Diff 引擎）**：

| 修改对象 | 老师在阅读态看到的对比体验 |
| :--- | :--- |
| **文字** | 自动滚动聚焦改动块并声明触达范围（如`仅修改 1 个区域，其余 N 个区域未改动`）；原位高亮改动句，展开看词/句级删增标记；一键切换「修订对比 / 最终效果」 |
| **公式** | **旧公式与新公式均完整排版对照**（例如直接看出分母从 $n$ 变为 $n+1$），而非仅标“已更新”让老师自找差异 |
| **图形或动画** | 对比旧版时**固定到同一块、同一步、同一组滑块值并暂停**，再按住切换新旧画面（`v_{parent}` / `v_current`）；旧课件无法恢复交互状态时退化为同一预设下的静态快照对比，避免动画时间差被误认成修改 |

---

## 七、安全边界与双端容器兼容

1. **沙箱隔离零松动**：所有 `vendor/` 脚本均以**本地离线内联**方式注入，严格维持 `<iframe sandbox="allow-scripts">`（禁 `allow-same-origin`）与 CSP `default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:;`。
2. **前端 L1–L4 零侵入**：纯沙箱内部渲染与验收升级对 Guardian Web `MathStageHost` 和 Flutter `webview_flutter` 透明，无需改动双端业务层。
3. **L0 Bridge 增量扩展预留**：仅当后续需要在 Ward 端将 `predict_verify` 的探索结果回传给宿主对话上下文时，再按 [ARCHITECTURE-frontend.md](ARCHITECTURE-frontend.md#L93-L125) 规范在 `contracts/render/` 增量登记新 `mathstage_bridge_events` 事件。
4. **单文件体积预算**：维持 `MAX_RAW_HTML_BYTES` 上限保护；主路径采用原生 SVG/Canvas 2D 后，不再注入 925KB 的 JSXGraph 运行时，端侧加载更轻量、响应更快。

---

## 八、分阶段演进路线与验收目标

| 阶段 | 核心交付 | 验收目标 |
| :--- | :--- | :--- |
| **Phase 1：原生 Web 主路径 + 原生 DOM 真交互烟测（已完成）** | 收敛为原生 SVG/Canvas 2D + 原生 HTML 控件 + Pointer Events 单一主路径；11 类标准 K12 交互枚举选单入 Prompt；动态交互默认走强路径（仅纯确定性算术 `arith` 可附 `katex` 走快路径）；修订硬失败保留原可用版本；沙箱落地 `_exercise_native_controls`、`pageerror` 堆栈回传与初版 DOM 圈选/版本确认条 | 固定 K12 回归样例集记录首次通过率、修复后通过率、第 0 步无剧透检查、核心交互与复位效果，以及历史 `board-v1`/`reactive` 回归用例全绿 |
| **Phase 2A：金标准局部修订链路 + 版本树 + 阅读态 Diff（当前优先）** | 跑通端到端最小闭环：持久 `data-duxue-block-id`/`node-id` 锚点注入 + `replace_text`/`replace_formula` 原始源码区间替换（严禁静默整页降级）+ `parent_version_id` 版本树与事务写时复核 + 阅读态文字内联/公式完整对照 Diff + 非全屏布局可见性回归 | 选中步骤 2 一句话 → 改出 B → 在 B 上再改出 C → 阅读态看清 C 相对 B 的差异 → 撤销精确回 B；未选区源码字节零改动、迟到写入不覆盖、非全屏播放与模式切换可见可点，记录 TTLP/TTV 的 P50/P95 |
| **Phase 2B：样式/插问/交互逻辑 Typed Ops + 对话改题扩展** | 放开 `update_css`、`insert_after_block`（含新问独立求解复核）、`replace_block_html`、`update_block_and_script` 及独立 SVG 标注/动画同状态暂停对比；完善移动触控与 Ward 端防泄题探索边界 | 浅/深色切换、补充 1 问、增加点击交互及对话改题均受控通过 Playwright 真实交互与非全屏门禁，历史交互不丢失，移动触控热区与 Ward 端边界通过验收 |
| **Phase 3：高难多级隐式几何约束按需评估（远期）** | 仅在真实业务中确认存在多级隐式几何压轴题刚需时，再按需评估受控几何约束求解辅助能力，不污染原生 Web 主路径 | 高考/竞赛级多级约束动点题可控支持，且不拉低常规 K12 课件首通率 |
