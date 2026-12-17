# 读学前端架构设计（Web & App 统一分层规范）

> 本文档是 `duxue-web`（Next.js / React / TypeScript）与 `duxue-app`（Flutter / Riverpod / Dart）共享的前端架构唯一事实源，用于统一双端心智模型、防止 Web/App 渲染能力漂移，并作为 AI Agent 生成与重构前端代码的硬约束。
>
> - 服务端分层规范见 [`duxue-server/AGENTS.md`](../../duxue-server/AGENTS.md)
> - App 端详细技术设计见 [`docs/technical/design-app.md`](design-app.md)
> - 产物工作台与 MathStage 协议见 [`docs/technical/domain-artifact-workspace.md`](domain-artifact-workspace.md)

---

## 一、核心方法论

服务端的核心复杂度在于**业务不变量与 AI 编排**（因此采用轻量级 DDD + 六边形分层 + 控制面/数据面分离）；而 AI 伴学/工作台前端的核心复杂度在于**多态内容渲染 + 流式/异步状态机 + Web/App 双端协议对齐**。

因此，读学前端统一采用 **「契约驱动的区块注册表 + 单向状态机分层（Contract-Driven Block Registry + Unidirectional State Layers）」**：

1. **契约先行（Contract-First）**：所有服务端输出的展示型枚举与内容块结构收敛到跨端共享契约，由自动化契约覆盖单测防止 Web/App 隐性漂移。
2. **强类型边界（Typed Transport）**：原始 JSON 只允许存在于 `api/` 层，离开 `api/` 必须转换为强类型判别联合（TypeScript Discriminated Union / Dart 3 `sealed class`）。
3. **渲染器注册表（Registry-Based Renderers）**：多态内容块与配图通过查表/穷举分发，无业务状态、不发请求，新增一种产物块只需新增一个独立渲染器文件并注册一行，永不因未知块崩溃。
4. **状态与视图解耦（Unidirectional State）**：全局共享状态归 `stores/`，特性内流式/重试/修订状态机归 `features/*/hooks`（或 `controllers/`），业务组件只组合状态与渲染器。

---

## 二、五层前端架构总览

为了让开发者和 AI Agent 一眼看清每一层“管什么、不管什么”，整个前端按数据从后端流向屏幕的路径拆成 **L0–L4 五层**。可以用**「连锁餐厅运作」**来类比理解（Web 和 App 相当于两家不同形态的分店，共用同一个中央厨房 `duxue-server`）：

- **L0 跨端渲染契约层（`contracts/render/`）** —— **「统一菜单与菜品规格书」**：定义服务端会产出哪些产物类型、内容块、阶段状态与失败码。Web 和 App 两家分店都对照同一份规格书跑单测，确保新菜上线不会出现某家分店不认识而崩溃。
- **L1 协议与传输层（`api/`）** —— **「后厨收货与验货台」**：负责 HTTP/SSE 通信、断线重捞与幂等重试，并把后端送来的弱类型 JSON 验货转换成本地强类型模型；不合规或未知格式在此拦截封装，绝不把脏数据放进业务层。
- **L2 状态与变更层（`stores/` + `features/*/hooks|controllers`）** —— **「订单调度中心」**：管理全局会话/当前孩子与每个特性的复杂状态机（流式进度、草稿暂存、修订撤销重做、防迟到响应串台），只驱动数据变更，不关心画面怎么摆盘。
- **L3 无状态原子渲染层（`ui/` + `renderers/`）** —— **「标准餐具与摆盘流水线」**：`ui/` 提供与业务无关的基础组件，`renderers/` 按契约 `kind` 查表把强类型内容块渲染成富文本、配图、批改题或 MathStage 沙盒；纯数据驱动、不发请求，遇到未知块自动走安全兜底。
- **L4 业务组件与页面壳（`features/*/components|widgets` + `pages/`）** —— **「前厅装修与桌位排布」**：把 L2 的状态调度和 L3 的标准渲染器组装成具体业务区域（输入框、消息气泡、原卷批改对照、晚报卡片），再按端形态排布为 Web 三栏分屏或 App 底部 Tab / 平板双栏。

```mermaid
flowchart TB
    subgraph L0["L0 跨端渲染契约层 · /contracts/render/"]
        C1["SSE Stage / FailureReason 枚举"]
        C2["ArtifactType / Block.kind / Status Schema"]
        C3["Visual.kind / MathStage Bridge 协议"]
    end

    subgraph L1["L1 协议与传输层 · api/"]
        T1["HTTP & SSE 消费 · 弱类型 JSON → 强类型模型 · 幂等重试 · 轮询降级"]
    end

    subgraph L2["L2 状态与变更层 · stores/ + features/*/hooks(controllers)"]
        S1["全局 Store (登录态 / 当前孩子 / 偏好 / 对话缓存)"]
        S2["特性状态机 (对话 Turn+SSE / 产物版本+修订+Media SSE)"]
    end

    subgraph L3["L3 无状态原子渲染层 · ui/ + renderers/"]
        R1["ui/: 通用基础组件 (Button / Dialog / Lightbox / ProgressBanner)"]
        R2["renderers/: 唯一 RichText + BlockRegistry + VisualBlock + MathStageHost"]
    end

    subgraph L4["L4 业务组件与页面壳 · features/*/components(widgets) + pages/"]
        U1["业务封装组件 (ChatComposer / MessageBubble / GradingSplitView / EveningReportCard)"]
        U2["薄路由与响应式布局壳 (Web 三栏分屏 / App 底部 Tab 与平板分屏)"]
    end

    L0 -. "枚举对齐 & 契约覆盖单测" .-> L1
    L0 -. "编译期穷举 (sealed class / Record)" .-> R2
    L1 --> L2
    L2 --> L4
    L4 --> L3
```

---

## 三、双端目录映射与各层职责

### 3.1 Web / App 目录对照表

| 架构层 | Next.js Web (`duxue-web/src/`) | Flutter App (`duxue-app/lib/`) | 一句话硬规则（Agent 必守） |
| :--- | :--- | :--- | :--- |
| **L0 共享契约** | 仓库根 `contracts/render/` | 仓库根 `contracts/render/` | 展示枚举与 Block 类型的唯一事实源；双端跑契约覆盖单测 |
| **L1 协议与传输** | `api/`（client, sse, types） | `core/api/`（client, sse, models） | 负责请求/流式/幂等重试 + 弱类型 JSON 转强类型模型 |
| **L2 状态与变更** | `stores/`（Zustand）<br>`features/*/hooks/` | `core/stores/`（全局 Riverpod）<br>`features/*/controllers/` | 只调 `api/`，管理状态流转与异步动作，不依赖具体 UI |
| **L3 原子渲染** | `ui/`（通用基础组件）<br>`renderers/`（Rich/Blocks/MathStage） | `shared/ui/`<br>`shared/renderers/` | 无业务状态、不调 `api/`；按 `kind` 查表注册并内置未知块兜底 |
| **L4 业务组装 & 页面壳** | `features/*/components/`<br>`pages/`（薄路由壳） | `features/*/widgets/`<br>`features/*/pages/` | 组合 L2 状态与 L3 渲染器，不直接发请求或解析原始 JSON |

---

### 3.2 各层详细边界

#### L0：跨端渲染契约层（`contracts/render/`）
- 收敛服务端输出给客户端的 6 类稳定展示契约：
  1. `sse_stages`（如 `route`、`draft`、`check`、`read`、`solve`、`explain`、`verify_grading`、`author_lesson`、`verify_variants`、`author_creative` 等）
  2. `artifact_types`（`interactive_courseware`、`grading_report`、`lesson_pack`、`creative_work`）
  3. `artifact_blocks`（`teaching_notes`、`variant_question`、`grading_item`、`diagram`、`markdown`、`photo`、`illustration`、`image_asset`、`audio_asset`）
  4. `grading_statuses`（`correct`、`partial`、`incorrect`、`needs_manual_review`、`verified`、`not_applicable`）
  5. `courseware_failure_reasons`（当前终态失败码及对应恢复策略）与 `legacy_courseware_failure_reasons`（历史产物失败码，客户端保留展示）
  6. `visual_kinds`（`steps`、`compare`、`segment`、`number_line`、`svg`、`web_photo`）与 `mathstage_bridge_events`（`mathstage:ready`、`mathstage:size`、`mathstage:heartbeat`、`mathstage:error`）
- **契约覆盖单测（Contract Parity Test）**：Web 与 App 各自维护轻量单测，读取 `contracts/render/` 并断言本端渲染注册表/文案映射表覆盖全部枚举项（暂未实现的项必须显式登记在 `unsupported_allowlist` 中并确认走安全降级）。

#### L1：协议与传输层（`api/`）
- 封装 HTTP、SSE 事件流（`/v1/agent/turns`、`/v1/artifacts/{id}/media-events`）、轮询降级、幂等 `command_id` 与断线结果重捞（`/v1/agent/threads/{id}/results/{command_id}`）。
- 强制在此层完成反序列化与字段校验：
  - **Web**：使用 TypeScript Discriminated Union（如 `type ArtifactBlock = GradingItemBlock | DiagramBlock | ImageAssetBlock | UnknownBlock`）。
  - **App**：使用 Dart 3 `sealed class ArtifactBlock` + 工厂解析函数，无法识别的 `kind` 显式落入 `UnknownBlock`，杜绝运行时 `TypeError`。
- **并发认证刷新与错误语义（跨端统一）**：
  - 并发请求同时遇到 `401` 时必须串行刷新 Token（App 端用 `Completer` 互斥锁，Web BFF 端用服务端会话串行刷新），避免重复消费 Refresh Token 导致踢出登录。
  - 状态码语义统一：`409`（状态/会话过期）提示显式重新开始；`429`（频控超限）提示稍后再试；**严禁将加载失败伪装成“无数据空态”**。

#### L2：状态与变更层（`stores/` & `features/*/hooks|controllers`）
- **`stores/`（全局状态）**：仅放跨页面共享的全局状态（登录会话、当前选中的 `wardId`、朗读偏好、侧边栏对话列表缓存）。Web 使用 Zustand Store，App 使用全局 Riverpod `Notifier`。
- **`features/<domain>/hooks/`（Web） / `controllers/`（App）**：承载特性内复杂状态机与数据变更，例如：
  - `chat`：回合发送、SSE 阶段日志、草稿按 `thread_id` 暂存、断线幂等重试。
  - `artifact`：产物加载、历史版本切换（`?version=N`）、乐观锁 `undo`/`redo`/`revise`、课件精简版重试（Compact Retry）、异步插画 SSE 监听与轮询降级。
  - `sprint` / `family`：专注挑战倒计时状态同步、晚间报告与解题凭证加载。
- **跨端状态隔离与容错铁律**：
  - **防串台**：切换 `thread_id`、清空对话或推进视角 `generation` 时，必须丢弃旧请求的迟到响应/上传/语音回调，绝不能写回新会话。
  - **失败保现场**：发送失败时保留用户输入文本与已上传附件 `oss_key`，重试复用同一 `command_id`；只有确认成功后才将本轮对话追加进历史。
  - **切号清缓存**：切换或退出账号时，必须清空所有资源库列表、产物详情与对话缓存。
- 本层纯逻辑可独立单测，不依赖 DOM 或 Flutter `BuildContext`。

#### L3：无状态原子渲染层（`ui/` & `renderers/`）
显式拆分为两个互不混淆的子层：
- **`ui/`（纯通用组件）**：按钮、模态框、图片放大 Lightbox、进度条 `ProgressBanner`、空状态、徽标。**不包含任何教育业务语义**。
- **`renderers/`（契约驱动的内容渲染器）**：
  - **唯一 `RichText` 引擎**：Web 统一走 `Rich`（Markdown + KaTeX），App 统一走 `ChatMarkdownBody`（GFM + `flutter_math_fork`）。跨端统一红线：**禁用外链跳转与外部图片自动拉取**（`[text](url)` 与 `![alt](url)` 降级纯文本）、块级公式支持横向滚动、解析异常回退原始源码不白屏。
  - **`BlockRendererRegistry`**：按 `block.kind` 查表/穷举分发渲染每个独立块组件（`GradingItemRenderer`、`VariantQuestionRenderer`、`TeachingNotesRenderer`、`DiagramRenderer`、`PhotoRenderer`、`IllustrationRenderer`、`ImageAssetRenderer`、`UnknownBlockFallback`）。
  - **`VisualBlock`**：统一渲染 6 种结构化教学配图与安全 SVG。跨端统一红线：**不信任输入先复核节点与文本预算**、SVG 严禁 `<script>`/`<foreignObject>`/`<style>`/外链/事件属性、未知 `kind` 或超预算时**静默降级不报错**（正文照常展示）；通过校验的 `visual` 随消息 journal 持久展示，但不回注后续大模型上下文。
  - HTML 课件和独立 SVG 的主题由[服务端产物表现层](design-server.md#产物表现层)在展示副本上处理。两端使用已组装的内容，不在授课复核后重写沙箱样式。
  - **`MathStageHost`**：把隔离容器（Web `<iframe sandbox="allow-scripts">`，App WebView 沙盒）、Bridge 通信、心跳看门狗、静态截图降级与全屏授课模式封装成黑盒组件。

#### L4：业务组件与页面壳（`features/*/components|widgets` & `pages/`）
- **`features/<domain>/components/`（Web） / `widgets/`（App）**：业务封装自定义组件（如 `ChatComposer`、`QuickStarters`、`MessageBubble`、`ArtifactToolbar`、`GradingSplitView`、`EveningReportCard`、`PronunciationLessonCard`）。它们从 L2 读取状态与回调，将强类型数据交给 L3 渲染。
- **`pages/`（路由壳）**：只负责路由参数接收、权限守卫与响应式布局拼装（Web 桌面三栏分屏 vs 移动端切换；App 手机底部 3 Tab 单栏 vs 平板双栏）。

---

## 四、单向依赖铁律（防代码腐化）

```mermaid
flowchart LR
    Pages["pages/ (路由壳)"] --> FeatUI["features/*/components (业务组件)"]
    FeatUI --> State["stores/ & features/*/hooks (状态变更)"]
    FeatUI --> Renderers["renderers/ (契约渲染器)"]
    FeatUI --> BaseUI["ui/ (通用基础组件)"]
    Renderers --> BaseUI
    State --> Api["api/ (协议与强类型模型)"]
    Api --> Contracts["contracts/render/ (共享契约)"]
    Renderers -. "仅引用强类型定义" .-> Contracts
```

**不可违反的 5 条红线**：
1. **`renderers/` 严禁依赖 `api/` 或 `stores/`**：渲染器必须是纯数据驱动（输入强类型 Props + 输出意图回调），确保可独立预览、独立单测与跨页面复用。
2. **业务组件严禁裸写 JSON 字段读取或直接 `fetch`**：网络请求与异步状态机全部收口到 L1/L2；UI 层禁止出现 `block['stem'] as String` 之类的弱类型强转。
3. **AI 文本渲染必须走唯一 `RichText` 入口**：严禁在产物页、批改页、报告页用裸 `Text` / `SelectableText` 渲染可能包含 Markdown 或 LaTeX 的 AI 内容。
4. **任何多态分发必须有 `UnknownFallback`**：未识别的 `block.kind`、`visual.kind`、`stage` 或 `status` 必须优雅降级，严禁抛出异常导致白屏。
5. **标注 `LEGACY / DO NOT EXTEND` 的旧前端适配路径禁止继续叠加新特性**：新产物与新回合能力统一走 `/v1/agent/turns` 与 `/v1/artifacts`。
6. **跨端隐私与未成年人保护底线**：
   - **无监控直播**：Web 与 App 界面均彻底屏蔽实时摄像头拉流播放，杜绝监工式偷看。
   - **遥测与错误脱敏**：客户端异常上报与性能埋点仅携带 `trace_id`、错误堆栈、路由与设备型号，**绝不上报任何学生图像或私密对话文本**。

---

### 成人文档局部修订

[服务端契约](domain-artifact-workspace.md#第四阶段实现边界)决定哪些块可以选中。Web 工作台与 Flutter 文档页在这些块旁提供“只改第 N 段”。选中后，输入区显示可取消的选区，允许追加已有材料。修订目标和参考来源分别传递，重试标识同时区分两者。切换文档或版本清空选区，历史稿可以作为新创作的参考。旧响应缺少选区信息时仅保留原有整稿入口。

### 多端交付与权限切换

产物字段与受众上限由[材料与交付查询](domain-artifact-workspace.md#材料与交付查询目标设计)定义。Web 与 Flutter 复用相同的交付 DTO 和契约样本。即时回答沿用对话信封，晚报沿用 Evaluation Query，无需将所有内容包装为产物。

| 层次 | 职责与错误处理 |
|---|---|
| 共享契约与 API | 请求指定版本、受众和用途，拒绝返回标识不一致的结果。旧服务端缺少安全视图时提示不可用，禁止降级到完整编辑详情 |
| 状态与交互 | 以当前身份、学生上下文、产物、版本、受众和用途隔离缓存。切换前清空旧视图并作废旧请求，解绑或退出清理受限内容。迟到响应不能覆盖当前选择 |
| 渲染与页面 | 投屏和打印使用独立受众视图，仅加载获准的块与媒体。未知块拒绝渲染，关键内容缺失时禁用导出。浏览器打印排除编辑与复核页面 |

[Web](../../duxue-web/src/features/artifact/DeliveryView.tsx) 在工作台根部切换独立视图，卸载编辑器与舞台。[Flutter](../../duxue-app/lib/features/artifact/delivery_page.dart) 使用独立全屏路由。两端都只接受[交付契约](domain-artifact-workspace.md#受众交付接口)允许的内容。切换时清空旧结果，返回复核需重新选择。页面隐藏或应用退到后台时清空视图，恢复后重新查询。Web 另监听断网事件。前台每 30 秒复查，读取失败即关闭内容。撤权到本地清屏之间仍存在检查间隔和请求耗时，已下载的文件无法撤回。

**回归样本**。同一版材料含教师备注、正文中的解析、带姓名的手写图和动态演示。对照接口、页面可访问文本、媒体请求、打印预览和最终 PDF。教师版保留判据，学生版不含受限内容。验证从教师视图切到学生视图时旧请求迟到、离线、撤权和旧客户端均不能恢复受限信息。

## 五、前后端对称模型与新增能力 SOP

### 5.1 前后端心智对称

| 维度 | 服务端（`duxue-server`） | 前端（`duxue-web` / `duxue-app`） |
| :--- | :--- | :--- |
| **单一事实源** | `docs/technical/domain-*.md` + Admin Spec | `contracts/render/` + 本文档 |
| **纵向切片** | `app/contexts/<domain>/` | `features/<domain>/` |
| **横向分层** | `api` → `application` → `domain` → `infrastructure` | `api` → `stores/hooks` → `renderers/ui` → `features/pages` |
| **防 Agent 偏航护栏** | `contracts.json` + Domain 不变量 + pytest | 强类型 Union/`sealed class` + 契约覆盖单测 |

### 5.2 新增渲染能力的标准动作（4 步闭环）

当服务端新增一种产物块（`block.kind`）、SSE 阶段（`stage`）、批改状态或失败原因时，按以下顺序推进：

1. **更新 L0 契约**：在 `contracts/render/` 注册新枚举/字段定义（此时 Web/App 契约单测立即变红，显式暴露缺口）。
2. **更新 L1 强类型模型**：在 Web `api/types` 与 App `core/api/models` 增加对应的联合分支/解析逻辑。
3. **新增 L3 原子渲染器**：在 `renderers/` 新增独立渲染组件并挂入 `BlockRendererRegistry`（或在契约单测的 `unsupported_allowlist` 显式登记暂缓端并验证降级视图）。
4. **跑通契约单测与状态机单测**：确认 Web/App 均无未处理分支、无崩溃路径后提交。

---

## 六、渐进式演进路线（不推倒重来）

新能力从[共享展示契约](../../contracts/render/contract.json)开始注册，测试覆盖服务端实际输出和客户端分发。Web 的阶段映射、文档块、Bridge、消息配图文字降级由[契约测试](../../duxue-web/tests/render-contract.test.ts)检查。

App 的首个纵向切片由[产物路由](../../duxue-app/lib/features/artifact_destination.dart)、[状态控制器](../../duxue-app/lib/features/artifact/controllers/artifact_controller.dart)、[文档块渲染器](../../duxue-app/lib/shared/renderers/block_registry.dart)和[互动舞台](../../duxue-app/lib/shared/renderers/math_stage_host.dart)组成。角色参与资源详情分发，旧版分步课件保留原生视图。

Web 的[回合提交与重试](../../duxue-web/src/features/chat/hooks/useChatTurn.ts)、[产物加载和媒体更新](../../duxue-web/src/features/artifact/hooks/useArtifactWorkbench.ts)、[内容块](../../duxue-web/src/renderers/blocks/BlockRenderer.tsx)与[互动舞台](../../duxue-web/src/renderers/MathStageHost.tsx)已独立。后续改动沿同一方向逐步收敛存量页面。

## 暖白靛蓝浅色主题

Web 的语义变量由 [style.css](../../duxue-web/src/style.css) 定义，官网沿用同一套变量。Flutter 的 [buildAppTheme](../../duxue-app/lib/shared/app_ui.dart) 统一生成配色、卡片、导航和输入样式。页面按用途取色。

| 用途 | Web | Flutter |
|---|---|---|
| 暖白底与正文 | `--paper` / `--ink` | `appSurface` / `appInk` |
| 次要信息与分隔线 | `--muted` / `--line` | `appMuted` / `appLine` |
| 主操作与选中态 | `--brand` | `brandPrimary` |
| 浅色气泡与其前景 | `--brand-soft` / `--on-brand-soft` | `brandSoft` / `brandDeep` |
| 插图点缀 | `--accent-warm` | `brandWarm` |

正文和公式保留实体底，横向滚动限于过宽的公式区。学生回答与讲解按角色区分字号和气泡，底部输入区按实际高度参与布局。官网导航与学生端专注挑战入口使用局部折射，详见下节。课件内的学科色彩、核验状态和告警语义独立于品牌色。

### 液态玻璃与降级

- 官网首屏使用 [Sunrise](../../duxue-web/src/features/landing/Sunrise.tsx) 绘制分层山景。两枚入口和角色导航按需加载 [Liquid Glass UI](https://liquidglass.onemorethink.dev/) 的 [GlassLayer](../../duxue-web/src/ui/liquid-glass/glass-layer.tsx)，采样范围限定在首屏。引擎、DOM 采样和渲染层取自官方 [registry](https://liquidglass.onemorethink.dev/r/liquid-glass.json)，保留 MIT 许可。为兼容 ES2017，采样器的两处 dotAll 改用等价字符集。顶栏继续使用 [GlassRim](../../duxue-web/src/ui/GlassRim.tsx) 的 SVG 位移贴图。关闭玻璃或系统要求减少动效、降低透明度时不挂载渲染层。无 WebGL2 时控件保留 CSS 外观。样例来源见[官网样例](../../duxue-web/README.md#官网样例)。
- Flutter [StudyIllustration](../../duxue-app/lib/shared/study_illustration.dart) 把专注挑战按钮叠在山间日出插画上。入场动画仅播放一次，关闭动画或高对比度时直接绘制终帧。使用 liquid_glass_renderer 1.0.0-dev.3，Android 与 iOS 显式启用 Flutter GPU。关闭动画、高对比度、缺少着色器支持或设置 `--dart-define=DUXUE_GLASS=false` 时用实体按钮。Flutter GPU 不可用时渲染库另有 FakeGlass 回退。玻璃不覆盖原生 WebView。
