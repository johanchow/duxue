# 读学App — 端侧详细技术设计 (design-app.md)

> 版本：v3.2（2026-12-04 · 对齐前端统一五层架构，清理已退场旧计划/盲评/双轨设计）  
> 适用平台：iOS & Android（Flutter 3.x / Dart 3.x）  
> 核心技术栈：Flutter 3.x · Dart 3.x · Riverpod 2.x · go_router · Dio · fl_chart · flutter_secure_storage · markdown · flutter_math_fork · flutter_svg · record · just_audio · audioplayers · flutter_tts  
> 系统定位：读学系统的移动端单安装包双角色客户端，承载 **Ward（学生模式：安静首页 + 可选 Sprint + 语音/拍照启发答疑与「我的作品」）** 与 **Guardian / Teacher / Coach（成人模式：晚间客观汇总报告 + 独立问答与「我的资源库」）** 严格隔离的双角色平滑切换。
>
> **跨端通用规范（单一事实源）**：前端 L0–L4 五层分层、单向依赖铁律、SSE 容错与防串台、Markdown/`VisualBlock` 安全红线及隐私脱敏底线统一归属 [`docs/technical/ARCHITECTURE-frontend.md`](ARCHITECTURE-frontend.md)，本文仅描述 **App / Flutter 端专属实现**。

---

## 一、Flutter 技术栈与端侧分层映射

### 1.1 核心技术选型矩阵

| 模块分类 | 选型组件 / 库 | 场景与职责 |
| :--- | :--- | :--- |
| **核心框架** | Flutter SDK (Dart 3.x) | iOS / Android 统一代码库，60fps 声明式 UI 渲染 |
| **状态管理** | `flutter_riverpod` | 强类型依赖注入、全局状态与特性 Controller（对应统一架构 L2） |
| **声明式路由** | `go_router` | 双角色重定向守卫、深链接与底部导航壳 |
| **网络与流式** | `dio` | JWT 并发刷新拦截器、附件直传与 `/v1/agent/turns` SSE 消费（对应 L1） |
| **安全存储** | `flutter_secure_storage` | iOS Keychain / Android Keystore 加密存储 Access & Refresh Token |
| **轻量键值存储** | `shared_preferences` | 设备级偏好（如自动朗读开关、角色记忆） |
| **公式与文本** | `markdown` + `flutter_math_fork` | `ChatMarkdownBody` 原生 AST 与 TeX 渲染（无 WebView） |
| **矢量配图** | `flutter_svg` + `xml` + `path_parsing` | `VisualBlock` 安全 SVG 与 `<marker>` 切线箭头展开 |
| **实时语音与朗读** | `record` + `web_socket_channel` + `just_audio` + `audioplayers` + `flutter_tts` | 实时 ASR 转写、本地 loopback HTTP 流式 MP3 边下边播与系统 TTS 兜底 |
| **图表可视化** | `fl_chart` | 晚间/日报告与周趋势统计可视化 |
| **图片采集与缩放** | `image_picker` + `InteractiveViewer` | 拍照采集与 `ChatImageViewer` 全屏手势缩放查看 |
| **互动课件沙盒** | [MathStageHost](../../duxue-app/lib/shared/renderers/math_stage_host.dart) + webview_flutter | 承载 `MathStage` 离线 HTML 互动课件与 Bridge 通信 |

### 1.2 App 端目录分层

App 端目录演进严格服从 [`ARCHITECTURE-frontend.md §三`](ARCHITECTURE-frontend.md#三双端目录映射与各层职责)：
- `lib/core/`：L1 协议与传输（`api_client.dart`、强类型模型、SSE/重试）、Token 存储、语音转写与朗读基础设施、遥测。
- `lib/shared/`：L3 通用基础组件（`app_ui.dart`、`reply_progress.dart`、`voice_composer.dart`）与内容渲染引擎（[`renderers/`](../../duxue-app/lib/shared/renderers)）。
- `lib/features/`：L4 按业务域组织的页面与组件（Ward 安静首页与 Sprint、Ward 作品库、Guardian 孩子报告与晚报、Guardian 独立问答、资源库与 `EduArtifact`/课件、多对话切换、共管成员、设备管理）。

---

## 二、单 App 双角色架构与路由守卫

学生与家长共用一个安装包，冷启动按登录态与角色严格物理隔离，禁止越权跨角色访问。

```mermaid
graph TD
    START((App 启动)) --> CHECK_TOKEN{本地是否存在<br/>有效 Token?}
    CHECK_TOKEN -- 否 --> AUTH[角色选择与登录<br/>Guardian 邮箱/短信 · Ward 绑定码]
    AUTH --> CHECK_ROLE
    CHECK_TOKEN -- 是 --> CHECK_ROLE{获取当前 Role}

    CHECK_ROLE -- Role = ward --> WARD_SHELL[Ward 底部 3 Tab<br/>首页 / 作品 / 我的]
    CHECK_ROLE -- Role = guardian --> GUARDIAN_SHELL[Guardian 底部 3 Tab<br/>孩子 / 问答 / 我的]
```

### 角色入口与导航约束

| 角色 | 底部导航（3 Tab） | 核心入口与隔离约束 |
| :--- | :--- | :--- |
| **Ward（学生）** | `首页` / `作品` / `我的` | `WardDayPage` 默认安静首页，按需展开同色全屏对话与可选 Sprint；仅 `role == ward` 可访问 |
| **Guardian（成人）** | `孩子` / `问答` / `我的` | `/wards` 的 `WardListPage` 使用 `IndexedStack` 保持 3 Tab 状态；单孩子直达 `GuardianReportView`，多孩子点选进入并支持顶部返回；仅 `role == guardian` 可访问 |

- 路由守卫在 `authState.isLoading` 时停留闪屏页；未登录统一重定向至登录入口；已登录访问登录页或跨角色路由自动重定向至对应角色首页。

---

## 三、App 端核心功能实现设计

### 3.1 Ward 安静首页与口述专注挑战（Sprint）

产品规则归 [首页 PRD §六](../product/prd-user.md#六ward-首页与导航架构默认安静首页--按需对话--可选专注挑战)，协议归 [Study](domain-study.md#24-sprint主动专注挑战已实现待验收)。

- **安静首页与按需对话**：`WardDayPage` 以 `planChatOpen` 显式控制对话展开，默认仅展示安静首页；恢复线程只恢复数据，不自动弹出对话。对话以同色页面内展开（不使用深色遮罩或悬浮弹窗外圈），底部输入组件保持独立。收起时保留未完成请求与草稿，迟到回复写回原线程。
- **口述挑战与预览**：宿主按本轮模式路由 `VoiceComposer` 语音，绑定录音时的设置代次。口述预览独立于 Companion（主题/时长只读确认，无弹窗表单）；取消、拍照转求助或重新进入均使旧预览失效；确认开始重试复用 `command_id`。
- **`SprintPanel` 与唯一计时器**：
  - 准备、确认与运行共用 `SprintPanel`（青绿色渐变底、12dp 内边距、18dp 圆角、标题/状态/24sp 等宽倒计时同行、6dp 进度条按服务端 `remaining_seconds / target_seconds` 递减，暂停时冻结减淡；标准 350dp 宽短标题高度 ≤ 150dp）。
  - `WardDayPage` 持有唯一 `SprintCountdown`（由服务端当前轮次校准），顶部时钟与卡片监听同一剩余秒数；收起卡片仅在顶栏显示 11sp 等宽倒计时，展开即隐藏顶栏数字，避免同时挂载两份计时器。
  - `hiddenSprintId` 仅作当前临时隐藏，切回首页 Tab 或前台恢复时清空并重新校准当前轮次。

### 3.2 语音转写（ASR）、流式朗读（TTS）与图片查看

- **实时转写与朗读**：
  - Ward 普通对话收到转写终稿后提交原话与可选整理稿（对话气泡优先展示整理稿，缺失时展示原始转写）；专注挑战专用录音使用原始转写。接口见 [服务端语音设计](design-server.md#ward-实时转写与正式答复朗读)。
  - 可点读的 Agent 回复气泡提供「朗读 / 停止朗读」，支持设备级「自动朗读 Agent 回复」（按 Ward 存储，默认关闭，按本次 `command_id` 触发，翻历史不触发）。录音、收起对话、退出或切后台立即打断播放并作废未完成请求。
  - 音频流走本地 loopback HTTP + `just_audio` 边下边播（Android 初始缓冲目标 200ms），失败自动降级 `flutter_tts`；页内最多缓存 4 条、每条 ≤ 2 MiB，切号/清空历史/退页清理缓存。遥测记录 `app.asr.final_latency` 与 `app.tts.playback_latency`（毫秒）。
- **历史图片查看（`ChatImageViewer`）**：
  - Ward 消息按 `attachment_refs` 顺序展示，仅对进入视口的气泡加载图片；缩略图按 72dp 解码，点击进入黑底全屏页按原图字节解码，支持双指 1–4x 缩放、拖动与左右翻页，返回后保留列表滚动位置。

### 3.3 Flutter 端内容渲染实现细节

> 跨端安全红线、块注册表分发与未知块降级原则见 [`ARCHITECTURE-frontend.md §三`](ARCHITECTURE-frontend.md#l3无状态原子渲染层ui--renderers)。

- **`ChatMarkdownBody`（`lib/shared/chat_markdown.dart`）**：
  - 基于纯 Dart `package:markdown` AST + `flutter_math_fork`（`Math.tex`）原生渲染。
  - 支持行内 `$...$` / `\(...\)`（`MathStyle.text` + `WidgetSpan`）与块级 `$$...$$` / `\[...\]`（`MathStyle.display` + 横向 `SingleChildScrollView`）。
  - 内置 4 项生成式容错扩展：单换行 `\n` 保真换行（`softLineBreak`）、`<br>`/`<br/>` 转换行、严格双波浪线 `~~` 删除线（避免 `1~10` 误判）、宽松 `**粗体**`（兼容中文标点与尾部空格）；标题压平为加粗，管道表格支持横向滚动。
- **`VisualBlock`（`lib/features/visual_block.dart` + `svg_markers.dart`）**：
  - 第一层原生 Flutter Widget 渲染 `steps`、`compare`、`segment`、`number_line`；第二层 `flutter_svg` 渲染受限静态 `svg`（渲染前通过 `materializeSvgTheme` 展开 `var(--color-*)` 语义色板，并通过 `svg_markers.dart` 将 `<marker>` 按路径切线方向展开为普通图形）。
  - 无障碍：`Semantics` 使用 `alt`，`steps` 线性化朗读，`svg` 拼接内部 `<text>` 供读屏。
- **`ReplyProgress`（`lib/shared/reply_progress.dart`）**：
  - 等待超过 250ms 后在对话末尾靠左展示最近 3 条阶段文案，新阶段从底行进入、旧阶段上移淡出，长等待时当前行轻微呼吸；开启系统“减少动态效果”时退化为静态单行，读屏仅播报当前状态。Ward 长对话使用末尾锚点校正惰性列表滚动范围，用户离开末尾时保持阅读位置。

### 3.4 Guardian 孩子首页、独立问答与多孩共管

产品规则归 [首页 PRD §七](../product/prd-user.md#七guardian--coach-首页导航)。

- **孩子报告与解题凭证（`GuardianReportView`）**：
  - 消费晚间客观汇总报告（`GET /evaluation/evening-reports`）及存量兼容日报（`/reports/daily`），展示客观观察、创作足迹与独立解题凭证，不在客户端自行生成因果或掌握结论。
  - 解题凭证列表与单题展开详情使用独立 `autoDispose` Provider，按 `wardId/date/problemId` 隔离，展开时按需拉取原文；日期按上海日历归一，前台每分钟、切回前台与下拉刷新重读（跨日仅推进“今天”视图，历史日期选择保持）。
- **独立问答双视角（`GuardianQuestionPage`）**：
  - 复用 `VoiceComposer`、`ChatMarkdownBody`、`VisualBlock` 与发音课卡片，严格隔离于 Ward Thread。
  - 内存中维护隔离的双视角状态（`student_guide` 学生分步启发 / `guardian_explain` 导师完整解析），各自独立保存消息、待发照片、未发草稿、签名 `stateToken` 与本地 `generation`；支持从学生视角一键带原题与照片切入导师视角展开完整讲解，不污染原 `stateToken`。离开页面停止播放并卸载录音，销毁后的迟到 ASR 回调直接丢弃。
- **多 Ward 切换与家庭共管**：
  - 全局 `currentWardProvider` 切换孩子时级联刷新下游报告与设备 Provider；1–3 名孩子横向切换，4 名以上降级为可搜索抽屉。
  - 「我的」入口进入 `GuardianMembersPage`（`GET /guardian-members`），接受邀请、退出或移除成员后刷新成员列表与 `wardsProvider`；档案编辑走 `PATCH /wards/{ward_id}`。

---

## 四、App 端认证并发刷新机制（Dio + Completer）

> 并发 401 串行刷新原则见 [`ARCHITECTURE-frontend.md §三`](ARCHITECTURE-frontend.md#l1协议与传输层api)。

App 端在 `Dio AuthInterceptor` 中通过 Dart `Completer<String>` 实现单飞互斥锁：首个 401 请求创建 `Completer` 并调用 `POST /api/v1/auth/refresh`，其余并发 401 请求挂起等待同一 `Completer.future`，刷新成功后统一用新 Access Token 重试；刷新失败则清空 `flutter_secure_storage` 并触发退出登录。

```mermaid
sequenceDiagram
    autonumber
    actor UI as 页面 / Controller
    participant Dio as Dio Client
    participant AuthInt as AuthInterceptor
    participant API as FastAPI Server
    participant Storage as SecureStorage

    UI->>Dio: 并发发送请求 A & B
    Dio->>API: 携带过期 Access Token
    API-->>Dio: 返回 401 Unauthorized
    Dio->>AuthInt: 触发 onError
    AuthInt->>AuthInt: 请求 A 获取 Completer 锁（请求 B 挂起等待）
    AuthInt->>Storage: 读取 Refresh Token
    AuthInt->>API: POST /api/v1/auth/refresh
    API-->>AuthInt: 返回新 Access & Refresh Token
    AuthInt->>Storage: 加密持久化新 Tokens
    AuthInt->>AuthInt: Completer.complete(newToken)
    AuthInt->>API: 请求 A & B 使用新 Token 重试
    API-->>UI: 正常返回业务数据
```

---

## 五、App 端状态管理图谱（Riverpod）

```mermaid
graph TD
    subgraph GLOBAL["全局基础状态 (core/stores)"]
        AUTH[authProvider<br/>Role, Tokens, LoginState]
        STORAGE[tokenStorageProvider]
        API[apiProvider]
    end

    subgraph WARD["Ward 学生状态"]
        SPRINT[currentSprintProvider<br/>主动专注挑战与倒计时]
        WARD_CHAT[wardConversationController<br/>多对话 / SSE 阶段 / 朗读缓存]
        WARD_WORKS[wardWorksLibraryProvider<br/>我的作品与绘本修订]
    end

    subgraph GUARDIAN["Guardian 成人状态"]
        WARDS[wardsProvider<br/>绑定孩子列表]
        CUR_WARD[currentWardProvider<br/>当前选中孩子]
        EVENING[eveningReportProvider(wardId, date)<br/>晚间客观汇总报告]
        EVIDENCE[tutoringEvidenceProvider(wardId, date)<br/>独立解题凭证]
        DEVICES[wardDevicesProvider(wardId)<br/>采集设备与网关状态]
        ARTIFACTS[artifactLibraryProvider<br/>资源库与产物工作台]
        MEMBERS[guardianMembersProvider<br/>家庭共管成员]
    end

    AUTH --> API
    API --> SPRINT & WARD_CHAT & WARD_WORKS
    API --> WARDS & ARTIFACTS & MEMBERS
    WARDS --> CUR_WARD
    CUR_WARD --> EVENING & EVIDENCE & DEVICES
```

---

## 六、移动端性能基线与端侧安全

### 6.1 性能指标基线（SLO）

| 场景 / 交互环节 | 目标指标 | 端侧保障手段 |
| :--- | :--- | :--- |
| **冷启动至首页渲染** | P90 < 1.2s | 按需懒加载路由与 Provider，启动期异步预热存储与网络客户端 |
| **Tab 与页面切换** | 60 fps | `IndexedStack` / `StatefulShellRoute` 保持 Tab 状态，避免重复重建 |
| **流式朗读首包缓冲** | Android ≤ 200ms | 本地 loopback HTTP + `just_audio` 流式喂帧，页内复用缓存 |
| **App 内存占用基线** | 峰值 < 120 MB | 列表缩略图按 72dp 解码，音频缓存硬上限 4 条 / 每条 ≤ 2 MiB |

### 6.2 移动端异常捕获与隐私安全

> 跨端无直播与遥测脱敏底线见 [`ARCHITECTURE-frontend.md §四`](ARCHITECTURE-frontend.md#四单向依赖铁律防代码腐化)。

- **异常捕获**：统一接入 `FlutterError.onError` 与 `PlatformDispatcher.instance.onError`，仅上报脱敏诊断信息（`trace_id`、堆栈、路由、设备型号）。
- **凭证加密**：长效 Token 强制使用 `flutter_secure_storage`（Keychain / Keystore），禁止明文写入 `SharedPreferences` 或 SQLite。
- **防截屏保护**：敏感学习/作业视图按需启用 Android `FLAG_SECURE` 保护未成年人隐私。

---

## 七、相关文档索引

- **前端统一架构设计（Web & App）**：[`docs/technical/ARCHITECTURE-frontend.md`](ARCHITECTURE-frontend.md)
- **全系统技术架构概览**：[`docs/technical/ARCHITECTURE.md`](ARCHITECTURE.md)
- **Conversation 与通用 Agent 编排**：[`docs/technical/domain-conversation.md`](domain-conversation.md)
- **ArtifactWorkspace 与 MathStage**：[`docs/technical/domain-artifact-workspace.md`](domain-artifact-workspace.md)
- **学习执行与 Sprint 设计**：[`docs/technical/domain-study.md`](domain-study.md)
- **服务端详细设计**：[`docs/technical/design-server.md`](design-server.md)
- **App CI/CD 方案**：[`duxue-app/docs/ci_cd.md`](../../duxue-app/docs/ci_cd.md)
