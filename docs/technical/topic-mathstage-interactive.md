# 读学系统 — MathStage 全学科交互引擎与协议专题设计

> 状态：目标演进设计（v1.0 · 2026-12-07）  
> 归属域：`ArtifactWorkspace` 渲染与沙箱基础设施子域（`Duxue MathStage Runtime`）  
> 关联：[ArtifactWorkspace Domain 设计](domain-artifact-workspace.md) · [前端统一架构设计](ARCHITECTURE-frontend.md) · [Agent 与 Workflow 配置](design-agent.md) · [沙箱与原语注入实现](../../duxue-server/app/infrastructure/media/html_sandbox.py)

> **命名说明**：沿用历史代码与容器标识 `MathStage`（`MathStageHost`、`mathstage-*.js`、`runtime_libs`）保持兼容，但本专题面向 **K12 全学科（数学、物理、化学、生物等）** 互动课件与原理探索演示。

---

## 一、背景与四层产品架构定位

### 1.1 现状与核心痛点
当前 `MathStage` 已打通「离线 `runtime_libs` 按需注入 + 方式 A 渐进披露 + 隔离沙箱预运行」闭环（见 [domain-artifact-workspace.md §六](domain-artifact-workspace.md#六端侧交互渲染底座离线-web-数理舞台duxue-mathstage-runtime) 与 [html_sandbox.py](../../duxue-server/app/infrastructure/media/html_sandbox.py#L15-L84)）。

但既有学科原语（如 [mathstage-geom.js](../../duxue-server/app/infrastructure/media/vendor/mathstage-geom.js)、`mathstage-physics.js`、`mathstage-chem.js`）目前均为**一次性命令式静态绘制函数**（传入静态参数 → `el.innerHTML = ""` 重画 SVG → 返回静态结果），缺少：
- 声明式对象依赖图（DAG）与实时重算；
- 屏幕像素 ↔ 数学/物理世界坐标的双向映射；
- 受约束的直接拖拽（自由点、路径动点 Glider、滑片/物体拖动）与移动端触摸适配；
- 标准化交互控件协议与自动化交互验收探针。

导致一旦需要拖拽动点、实时联动公式或跨视图同步，LLM 必须在单次 24K 输出上限内手写大量原生 Pointer 事件、坐标换算与重绘循环——**易超长截断、易写错数学约束、移动端易误触、且沙箱只能验首屏不白屏而难以验交互行为本身**。

### 1.2 四层产品模型与职责切分（借鉴 GeoGebra & PhET）

| 层次 | 建设方 | 职责定位 | 读学落点 |
| :--- | :--- | :--- | :--- |
| **① 底层能力引擎** | 平台方（离线内置） | 确定性数学/科学计算、对象依赖图（DAG）、坐标映射、受约束拖拽与实时渲染 | `vendor/` 双轨离线内核 + 学科原语库（`runtime_libs`） |
| **② 内容创作工具** | 平台方（AI Agent） | 将底层能力封装为声明式组件与原语；**由 LLM Agent 替代传统人工复杂编辑器**，结合 `VerificationBaseline` 生成与局部 Patch 修订 | `EduAgentOrchestrator` + `interactive-courseware` Workflow + 方式 A 渐进披露 |
| **③ 学科原语与教学模板** | 平台方持续沉淀 | 高频 K12 学科模型与典型交互模式（动点、光具座、电路、滴定、遗传等） | `PRIMITIVE_CATALOG` / `PRIMITIVE_DOCS` 与标准交互原语协议 |
| **④ 教学消费与探索** | Guardian / Ward 双端 | 成人全屏授课与现场改数演示；学生防泄题边界下的原理动手探索 | Web `MathStageHost`（`iframe sandbox`）+ App `webview_flutter` |

**核心架构原则**：把**对象约束、实时重算、触控交互与状态管理**下沉到①层引擎；②层 LLM 只负责“声明对象关系、教学步骤与口语化讲解”，不再手写底层交互脚手架。

---

## 二、①层引擎选型：双轨离线内核架构

### 2.1 为什么不直接嵌入 GeoGebra 源码引擎？
`github.com/geogebra/geogebra` 虽覆盖数学全场景，但与读学离线沙箱架构存在三项硬冲突：
1. **商用协议限制**：GeoGebra 完整包与 Web 服务仅对非商业用途免费，商业产品集成须单独签署商业授权；
2. **体积与加载模式冲突**：基于 Java + GWT 编译，全量包达数 MB 且依赖外部 CDN 动态分片加载，违背 `MathStage` 的 `default-src 'none'` 零外网离线单文件约束；
3. **职责重叠**：客户端符号计算（CAS）与重型手工编辑器 UI 在读学已分别由服务端 `ProblemSolving`（确定性求解核验）和 AI Agent 承担。

**结论**：借鉴 GeoGebra 的 **DAG 依赖图（`Construction` / `GeoElement` / `AlgoElement`）** 与 **PhET SceneryStack（`Axon` 反应式属性图）** 思想，采用**全 MIT 商用友好、零外网依赖的双轨离线内核**。

### 2.2 双轨离线内核拓扑

```mermaid
flowchart TB
    subgraph L2["② 内容创作层 · LLM Author / Revise"]
        A1["声明对象关系、教学步骤与标准交互原语"]
    end

    subgraph L1["① 底层能力引擎 · vendor/ 按需离线注入 (runtime_libs)"]
        direction LR
        subgraph T1["轨 A：动态几何约束内核"]
            G1["JSXGraph (MIT, 925129 bytes)<br/>点/线/圆/交点/垂足/切线/Glider/轨迹"]
            G2["MathStageBoard 薄封装<br/>极简声明式 API + 控件注册"]
            G1 --> G2
        end
        subgraph T2["轨 B：全理科通用反应式内核"]
            R1["mathstage-reactive (~200行零依赖)<br/>Property / DerivedProperty / TimeLoop / DragConstraint"]
            R2["学科原语库<br/>arith / physics / chem / bio"]
            R3["按需扩展内核<br/>Matter.js (MIT 2D刚体) · Three.js (3D) · KaTeX"]
            R1 --> R2
            R3 -.-> R2
        end
    end

    subgraph VERIFY["统一协议与沙箱门禁"]
        C1["标准交互原语注册表<br/>window.__MATHSTAGE_CONTROLS__"]
        C2["Playwright 交互行为自动验收<br/>遍历控件 → 断言更新 → 校验确定性真值"]
        C1 --> C2
    end

    A1 --> G2
    A1 --> R2
    G2 --> C1
    R2 --> C1
```

| 轨道 | 负责场景 | 选型与协议 | 离线体量预算 | 核心职责 |
| :--- | :--- | :--- | :--- | :--- |
| **轨 A：几何约束内核** | 平面几何、解析几何、动点问题、函数变换、轨迹与圆锥曲线 | **JSXGraph**（MIT/LGPL 双协议，选用 MIT）+ 薄封装 `MathStageBoard` | 当前 vendored JS 为 925,129 字节（与现有 `three.min.js` 608KB 同量级） | 现成几何 DAG 依赖图、交点/垂足/中点/切线求解、Glider 路径动点、自动坐标缩放与触摸拖拽 |
| **轨 B：全理科通用反应式内核** | 算术竖式、物理（光学/电路/力学）、化学（滴定/平衡/装置）、生物（种群/代谢/结构/遗传） | 自研 **`mathstage-reactive.js`**（参考 PhET Axon，零依赖） | <15KB | `createStore` / `derived` 依赖重算、`rAF` 节流渲染、时间步进器（`Play/Pause/Step`）、`bindDrag` 受约束拖拽与临界点吸附 |
| **按需物理/3D/公式扩展** | 刚体碰撞/斜面滑块/抛体、立体几何/分子 3D、数学与化学公式 | **Matter.js**（MIT，按需新增）、既有 `three.min.js`、`katex` + `mhchem` | Matter.js ~90KB；其余已内置 | 仅在 `courseware.plan` 语义命中时注入，零无谓负载 |

---

## 三、标准交互原语协议（80% 标准化枚举 + 20% 受控扩展）

为兼顾**生成稳定性、局部 Patch 命中率、跨端触控体验与 Playwright 自动验收**，将 K12 高频交互收口为标准枚举原语；同时保留逃生舱（Escape Hatch），允许未覆盖的长尾场景编写受控原生 JS/Canvas 交互（仍受静态安全扫描与沙箱预运行约束）。

### 3.1 交互原语闭集枚举（v1）

| `kind` 枚举值 | 交互形态 | 典型 K12 场景 | 引擎兜底能力 |
| :--- | :--- | :--- | :--- |
| `slider` | 连续/离散参数滑块 | 二次函数 $a,b,c$、焦距 $f$、电阻 $R$、滴定体积 | 范围/步长校验、临界点刻度吸附（`snapPoints`）、防抖更新 |
| `toggle` | 布尔图层/开关 | 辅助线显隐、受力正交分解、光路虚像、动点轨迹 Trace | 声明式 `visibleWhen` 显隐联动 |
| `stepper` | 教学分步控制 | 竖式计算分步、几何证明推演、减数分裂/DNA 复制步骤 | 上一步/下一步/跳步，第 0 步默认不剧透 |
| `playback` | 时间轴播放控制 | 动点运动、抛体/碰撞、种群波动、函数扫参动画 | `play` / `pause` / `step` / `speed` / 循环控制 |
| `drag_point` | 平面自由拖拽点 | 拖动三角形顶点观察内角和不变性、拖动向量终点 | 像素↔世界坐标逆映射、边界裁剪、移动端热区放大 |
| `drag_on_path` | 路径约束动点（Glider） | 初中压轴动点问题（沿线段/圆/抛物线滑动）、圆周角定理 | 拖动实时投影回合法路径 + 可选 Trace 轨迹与联动函数图 |
| `drag_handle` | 1D 轴/角度/滑片拖拽 | 光具座拖蜡烛改物距 $u$、拖滑动变阻器滑片、调斜面倾角 $\theta$ | 轴向/角度约束 + 临界点吸附（如 $u=2f$）+ 物理定律重算 |
| `hotspot_select` | 分层结构点击探索 | 细胞器解剖、化学实验仪器说明、电路元件高亮 | 点击/聚焦高亮、详情卡片联动、无障碍键盘可达 |
| `predict_verify` | 猜测—验证微交互 | 先拖出预测像的位置/顶点坐标，点击验证后比较预测与观察 | 课堂提问利器；天然契合 Ward 端防泄题的启发探索 |
| `preset_state` | 教学关键帧预设 | 一键切至“$u=2f$ 等大实像”“$\Delta=0$ 相切”“等腰直角三角形” | 教师授课免手抖调参，瞬间切换典型临界案例 |
| `reset_all` | 一键状态重置 | 所有交互课件标配 | 恢复初始 `VerificationBaseline` 对应状态并清空 Trace |

### 3.2 通用状态、触控与多视图规范
1. **多表征同步联动（Single Source of Truth）**：所有控件与画布对象读写同一 Reactive Store；拖动图形实时更新公式/数值读数，调滑块/点击预设实时更新图形，禁止两套状态各自维护。
2. **世界坐标与像素解耦**：一切几何/物理计算只在世界坐标系执行；渲染层自动适配 Guardian Web 宽屏/全屏授课与 App 竖屏容器，文字标签由引擎统一沿外法线偏移避让防重叠。
3. **移动端触控友好**：所有可拖拽元素统一设置 `touch-action: none` 防页面滚动冲突，并叠加不小于 `36×36px` 的透明命中热区（Hit Target）。
4. **状态序列化**：Store 支持 `getState()` / `setState(snapshot)`，同时支撑 `preset_state`、`reset_all` 与后续按状态截帧。

---

## 四、跨学科原语库演进与渐进披露对接

沿用现有 [html_sandbox.py](../../duxue-server/app/infrastructure/media/html_sandbox.py#L15-L84) 的 `SUPPORTED_RUNTIME_LIBS` 与方式 A 渐进披露机制（`courseware.plan` 语义输出 `recommended_primitives[]`，仅向生成上下文注入命中原语的精简 API 卡片）：

| `runtime_libs` ID | 状态 | 核心能力（升级后） |
| :--- | :--- | :--- |
| `reactive` | **新增（基础依赖）** | `window.MathStageReactive`：通用状态容器、派生计算、控件渲染与注册、时间轴、`bindDrag`；`geom`/`physics`/`chem`/`bio` 均可复用 |
| `geom` / `board-v1` | **分别按需加载** | `geom` 保留静态 `coordPlane`/`triangle`/`circleGeometry`；`board-v1` 加载离线 JSXGraph、reactive 和 `window.MathStageBoard`（声明式自由点、Glider 动点、交点/垂足/切线/轨迹、滑块与联动读数） |
| `arith` | **保留并增强** | 既有竖式（`longDivision`/`verticalMul`/`verticalAddSub`）、分数条、数轴；接入 `reactive` 统一 `stepper`/`preset_state` 与“教师改数确定性重算” |
| `physics` | **升级** | 受力分解、电路、透镜成像接入 `reactive` + `drag_handle`（直接拖蜡烛/滑片/倾角）与临界点吸附；复杂动力学场景按需叠加 `matter` |
| `matter` | **新增（按需）** | 离线 `Matter.js` 薄封装，承载斜面滑块、碰撞、弹簧/抛体等 2D 实时动力学实验 |
| `chem` | **升级** | 滴定曲线、实验装置、原子结构接入 `reactive` 滑块/开关/状态机（如拖滴定体积实时变色与指示剂判色、化学平衡条件扰动） |
| `bio` | **新增（P2）** | 种群/代谢动态曲线（时间步进）、分层可点击解剖/细胞结构图（`hotspot_select`）、孟德尔遗传概率模拟 |
| `katex` / `three` | **既有保留** | 数学/化学公式（含 `mhchem`）与 3D 立体几何/分子模型 |

---

## 五、Playwright 沙箱交互行为自动验收协议

承接 [domain-artifact-workspace.md §7.3](domain-artifact-workspace.md#L652-L660) 的“技术可用与交互行为 + 客观真值”验收要求，解决当前沙箱仅验首屏不白屏的盲区：

### 5.1 统一控制注册表契约（`window.__MATHSTAGE_CONTROLS__`）
所有通过 `MathStageReactive` 或 `MathStageBoard` 创建的标准交互原语，自动向全局只读注册表登记元数据与确定性驱动句柄：

```ts
interface MathStageControlDescriptor {
  id: string;
  kind:
    | "slider" | "toggle" | "stepper" | "playback"
    | "drag_point" | "drag_on_path" | "drag_handle"
    | "hotspot_select" | "predict_verify" | "preset_state" | "reset_all";
  label: string;
  readValue: () => unknown;
  /** 内核单测调用：将控件驱动到合法测试态（例如中值、下一步或路径 0.5 处） */
  applyTestStep: () => void;
  /** 可选：返回当前画面暴露的关键计算读数，供与确定性算子比对 */
  readDerivedMetrics?: () => Record<string, number | string>;
}
```

### 5.2 沙箱预运行增量校验步骤（`media.script_sandbox_prerun`）
在现有首屏无报错 + 非白屏 + 截首屏图之后，读取必需控件清单与实际注册表，执行**有界交互烟测**（单次总时长受既有沙箱墙钟预算约束）：
1. **界面驱动**：首屏截图在操作前采集。沙箱通过控件注册的真实 DOM 目标执行键盘、点击和连续指针移动，先核验并执行 `window.MathStageRequiredControls` 声明的必需操作，再用其他控件补足六项抽查，另查复位按钮。`applyTestStep` 仅供内核测试。
2. **观察结果**：原生参数滑块可以用 `outputSelector` 指定联动画布或读数；截图比较屏蔽控件自身的徽标。凸透镜支持拖至 2F 时，核验物距、像距与画面中的等大倒立实像。
3. **整页复位**：同一个入口恢复 Store、画板自由量、播放、预测反馈与预设选择；沙箱点击按钮并比对抽查控件的初值。
4. **兼容**：Admin 的 v1 输出契约继续校验旧快照。v2 允许显式声明 `reactive`、`board-v1`；初期通过 `geom` 直接引用 MathStageBoard 的草稿仍会补齐依赖。预运行和历史版本读取走同一组装函数。
5. **预测反馈**：标准组件默认只反馈预测与观察是否一致。经 Guardian 身份校验的课件可显式提供格式化函数展示真值；Ward 端的完整生成内容仍受原有答案保护策略约束。

---

## 六、安全边界与双端容器兼容

1. **沙箱隔离零松动**：所有新增 `vendor/` 脚本（`mathstage-reactive.js`、JSXGraph、Matter.js）均以**本地离线内联**方式注入，严格维持 `<iframe sandbox="allow-scripts">`（禁 `allow-same-origin`）与 CSP `default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:;`。
2. **前端 L1–L4 零侵入**：纯沙箱内部引擎与原语升级对 Guardian Web `MathStageHost` 和 Flutter `webview_flutter` 透明，无需改动双端业务层。
3. **L0 Bridge 增量扩展预留**：仅当后续需要在 Ward 端将 `predict_verify` 的探索结果回传给宿主对话上下文时，再按 [ARCHITECTURE-frontend.md](ARCHITECTURE-frontend.md#L93-L125) 规范在 `contracts/render/` 增量登记新 `mathstage_bridge_events` 事件。
4. **单文件体积预算**：维持 `MAX_RAW_HTML_BYTES` 上限保护；由于离线库由服务端 `assemble_sandbox_html` 在发送端侧前按 `runtime_libs` 精确拼接，LLM 自身生成代码更短，端侧仅按需加载命中的库（原始 HTML 与注库后体积分开计量，含画板的页面仅引擎 JS 即超过 900KB）。

---

## 七、分阶段演进路线与验收目标

| 阶段 | 核心交付 | 验收目标 |
| :--- | :--- | :--- |
| **Phase 1：反应式基座 + 交互验收协议** | 落地 `mathstage-reactive.js`（`reactive`）、`window.__MATHSTAGE_CONTROLS__` 协议；升级 `physics`（光具座拖蜡烛、电路拖滑片）与 `arith`（统一 `stepper`/`preset_state`）；升级 `html_sandbox.py` 支持 Playwright 控件自动烟测 | 物理/算术交互课件零手写拖拽脚手架；沙箱自动驱动滑块/拖拽并断言画面更新且无报错；旧课件 100% 回归兼容 |
| **Phase 2：动态几何约束内核（JSXGraph）** | `vendor/` 引入 JSXGraph（MIT）并封装 `MathStageBoard` 纳入 `board-v1`；开放 `drag_point` / `drag_on_path`（动点）/ 轨迹 Trace / 联动函数图；同步更新 `courseware.plan` 原语目录 | 典型初中动点题、三角形三线关系、二次函数变换课件端到端生成通过，拖拽过程几何约束零漂移，Web 与 App 触控流畅 |
| **Phase 3：跨理科扩展与课堂微交互** | 接入 `matter`（2D 动力学）、升级 `chem`（滴定/平衡状态机）、新增 `bio`（种群曲线/分层解剖/遗传模拟）；落地 `predict_verify` 猜测—验证原语与教学关键帧预设 | 理化生高频实验均可通过标准原语声明式生成，Ward 端探索模式守住防泄题红线 |
