# 读学系统 — K–12 教育深度检索（Edu Deep Search）技术实现方案

> 状态：技术方案定稿（v2.1 · 2026-12-31 · 源码核对与终版收敛）
> 归属：`application/tools/atomic/` · `application/skills/` · `infrastructure/ai/` · `infrastructure/net/`
> 关联：[Agent 运行时与配置设计](design-agent.md) · [服务端详细设计](design-server.md) · [ArtifactWorkspace 设计](domain-artifact-workspace.md) · [成人端长程任务设计](topic-task.md) · [Curriculum 公共课标域](domain-curriculum.md) · [答疑离线评测设计](eval-offline.md) · [教育任务交付 PRD](../product/prd-artifacts.md)

---

## 一、背景、核心原则与架构取舍

### 1.1 为什么读学需要专业教育深度检索

围绕读学四大产品目标，深度检索在两类高频场景中直接决定交付上限：

- **G4 赋能教师与伴学师（核心主战场）**：备课找近期指定联考/一模/适应性考试真题、比对不同教材版本（人教 A 版 / 北师大版 / 沪教版）的课标要求、核对新高考命题动向与跨学科素材。
- **G2 学生自主探索与探究**：查证科学/历史事实、获取适龄高清科普配图与真实观测资料，同时严守作业防代写与未成年人内容安全边界。

现有 `duxue-server` 的检索能力（`app/infrastructure/ai/learning_search.py`）是为“同步答疑轻量查证”设计的，存在四个明显短板：单轮硬限 2 次调用、仅支持单条 `query`、摘要截断在 450 字符、缺少正文抓取与可提取性核验。

### 1.2 核心设计原则（渐进式成本铁律）

参考 WorkBuddy 的公网检索机制（多组词扇出 + 确定性网页抽取 + 多轮下钻），同时结合 K–12 教育资料“**不能丢题干/公式/课标原文、大量存在 PDF/扫描件、必须严控视觉 Token 成本与未成年人安全**”的特点，本方案确立四条硬原则：

1. **先测源，再编排**：底层搜索源的索引覆盖率与摘要质量决定检索上限，**不预设现有阿里云 IQS 足够好**；P0 必须先完成多搜索源真实教育任务横评。
2. **摘要用于发现，原文无损按需读取用于交付**：否定通用 Agent 的“固定 15,000 字符一刀切压缩”，长试卷/课标原文保留在当轮服务端缓存中，支持按需分段无损续读，绝不因摘要吞掉压轴题或公式。
3. **渐进式多模态（成本铁律）**：**能通过代码完成的，不调用模型；能通过文本完成的，不调用视觉模型；能通过局部内容完成的，不读取全部内容；已有缓存结果满足任务的，不重复检索。**
4. **方案简单，拒绝过度设计**：在保证专业度的前提下，刻意克制抽象层数量，不为了架构“完美”引入不必要的工具拆分、重型审核链和复杂计费引擎。

### 1.3 超越通用 Agent 的 4 个教育核心点 vs 刻意不做的边界

| 维度 | 读学 Edu Deep Search 方案（核心优势） | 刻意不做（防过度设计边界） |
| :--- | :--- | :--- |
| **工具形态** | **极简 3 工具**：`web.search` + `web.fetch`（HTML & 文字 PDF，支持无损分段续读）+ `web.ocr_pages`（按页按需 OCR） | 不拆成 6 个碎工具（不拆 `web.deep_search` / `document.inspect` / `evidence.read`），减少模型往返轮次与延迟 |
| **原文暂存与引用** | 引入轻量当轮 `RetrievalContext`（预算 + 原文缓存 + 引用映射），返回 `source_ref` 供跨 Skill 透传与**服务端强绑定真实 URL** | 首版不造独立的 `Evidence` 领域层与持久化数据库；不为每个中间候选页维护 4 维结构化状态表 |
| **诚实核验与排序** | 代码输出确定性 `extractability`（`full_text` / `partial_or_preview` / `needs_ocr` / `restricted` / `broken`）并做轻量去重+权威域加权；语义核验与精排归主 Agent + `SKILL.md` | 不堆砌 9 维脆弱代码粗排规则；不叠加重型检索 LLM Judge Gate（避免多拖 10–15s 延迟）；不做 8 类定制 DOM 解析器 |
| **预算、执行与安全** | **统一 `RetrievalBudget`（3 维硬计数器 + `TurnBudget`）** + 角色与 4 档预算解耦 + DNS 级 SSRF + 外部网页非可信隔离；单查走 SSE，定时/重产物走 `AgentTaskRun` | 首版不造 8 维实时计费引擎；不为纯搜索单造复杂异步规模预估器；P0 不上浏览器爬虫集群 |

---

## 二、总体架构与既有代码改造锚点

方案完全落在 `duxue-server` 既有分层内，**严守 `agent_runtime/` 零业务逻辑铁律，不新增微服务**。

```mermaid
flowchart TB
  subgraph APP["应用层 · Application"]
    RP["RolePolicy（代码锁定权限与 3 维硬预算上限）<br/>application/agent_entry/role_policy.py"]
    LOOP["EduAgentOrchestrator 主循环<br/>agent_runtime/loop.py + budget.py"]
    BATCH["只读并发池（需扩展白名单与检索上下文）<br/>agent_runtime/read_batch.py"]
    SKILL["目标驱动教育检索指引（通用入口单一事实源）<br/>application/services/workspace/education_workspace.py"]

    subgraph TOOLS["极简 3 个原子只读工具 · application/tools/atomic/"]
      T1["web.search（升级）<br/>多组词扇出 + 域名/时效过滤（与同步答疑契约解耦）"]
      T2["web.fetch（新增）<br/>HTML + 公开文字 PDF · overview/full 无损分段续读"]
      T3["web.ocr_pages（P2 新增）<br/>渐进式多模态 L2 预览 / L3 按页 OCR"]
    end
  end

  subgraph INFRA["基础设施层 · Infrastructure"]
    I1["SearchProvider 网关（infrastructure/ai/learning_search.py）<br/>可插拔搜索源（P0 实测选型）+ 并发去重 + TTL 缓存"]
    I2["WebFetcher（infrastructure/net/web_fetcher.py）<br/>DNS级 SSRF · 外部非可信隔离 · HTML→MD & PDF文本层"]
    I3["PageOcrService（复用 VLM 槽位）<br/>按页/按区域识别公式与图题 + 结果缓存"]
  end

  subgraph CFG["配置与观测"]
    ADM["Admin 发布包<br/>搜索源选择、角色预算收紧、轻量概览/OCR 模型槽位"]
    OBS["OpenTelemetry / Langfuse<br/>底层请求数、fetch 模式、extractability、OCR 页数"]
  end

  RP --> LOOP
  SKILL --> LOOP
  LOOP --> BATCH --> T1 & T2 & T3
  T1 --> I1
  T2 --> I2
  T3 --> I2 & I3
  ADM -.-> RP & I1 & I3
  T1 & T2 & T3 -.-> OBS
```

### 必须同步改造的四组既有代码锚点（已源码核对）

1. **清除多层散落的硬限制，收口为统一 `RetrievalBudget`**
   - 现状存在多处硬编码上限，单改一处仍会被其他层提前关闭工具：
     - `app/application/agent_entry/adult_turn.py`：4 处 `search_count < 2`（L171/229/309/348）与 `max_steps=12`（L578）；
     - `app/application/services/workspace/education_workspace.py`：3 处 `len(tool_results or []) < 2`（L557/712/748）及原生工具列表仅留 `web.search`（L68）；
     - `app/agent_runtime/loop.py`（L425）并发只读批次 10s 固定超时、`app/infrastructure/ai/learning_search.py`（L112）硬限 2 次调用、`app/application/services/task_execution.py`（L47）继承旧 `LearningSearch` 限制。
   - 改造：引入统一线程安全对象 **`RetrievalBudget`**（含 `search_requests_remaining`、`fetch_requests_remaining`、`ocr_pages_remaining`、`deadline`），所有入口、工具、并发批次与后台执行器共享同一实例。规则：① 一次 `ReadBatch` 仅占 1 个 Agent Step，底层请求分别扣减预算；② 已缓存原文的 `source_ref` 分段续读**不重复扣减抓取预算**；③ 搜索/抓取/OCR 预算相互独立；④ 成人深度检索档位 `max_steps` 放宽至 `20~24`（以预算和时间兜底）。
2. **建立轻量共享 `RetrievalContext`，打通下游 Skill 原文透传**
   - 现状：`app/application/services/workspace/turn_artifacts.py`（L194）仅向 `edu.creative_studio` 传入 `tool_context`，`app/application/services/workspace/education_workspace.py`（L1006）构建 `lesson_pack` 时无法读取主 Agent 抓取的原文缓存。
   - 改造：在单轮 Turn / 单次 `AgentTaskRun` 内维护轻量 **`RetrievalContext`**（挂载 `budget`、已抓取原文/PDF 缓存与 `source_ref -> {url, title, published_time}` 映射），透传给 `lesson_pack` / `courseware` / `creative_studio`。**首版由服务端按主 Agent 指定的 `source_ref` 片段直接装配原文给下游**，不让下游 Skill 重复抓站，稳定控制成本与延迟。
3. **扩展 `app/agent_runtime/read_batch.py` 并发白名单与上下文传递**
   - 现状：`read_batch.py` 硬编码仅允许 `{"image.inspect_crop", "math.compute"}` 并发，且子任务 `extras` 只拷贝 `source_images`。
   - 改造：改为由工具声明标记（`@tool(..., parallel_read=True)`）控制，并在无 DB Session 前提下向子任务透传线程安全的 `RetrievalContext`（加锁递增预算与读写缓存）。
4. **解耦 `app/agent_specs/web_search.py` 与通用 `web.search` 的输入契约**
   - 现状：`agent_specs/web_search.py` 直接 `deepcopy(handle_web_search.tool_spec["input_schema"])` 作为学生同步答疑（`tutoring.web_search`）契约。
   - 改造：为 `tutoring.web_search` 保留独立精简 Schema（仅 `query`、`mode`、`learning_purpose`、`count`），防止给成人端扩展 `query_groups` / `allowed_domains` 时扩大同步答疑参数面。

---

## 三、极简 3 工具与 Skill 详细设计

### 3.1 `web.search`：可插拔搜索源 + 单次多角度扇出

#### 输入契约（`application/tools/atomic/search.py`）

```python
class WebSearchArgs(TypedDict, total=False):
    __pydantic_config__ = ConfigDict(extra="forbid")
    query: Required[SearchQuery]                       # 主检索意图
    mode: Required[SearchMode]                         # "web" | "image"
    learning_purpose: Required[LearningPurpose]        # 教学/学习目的（审计与适龄过滤）
    query_groups: Annotated[list[SearchQuery], Field(max_length=5)]  # 多角度关键词组（最多 5 组）
    allowed_domains: Annotated[list[str], Field(max_length=8)]       # 仅限指定域名（可选）
    blocked_domains: Annotated[list[str], Field(max_length=8)]       # 排除指定域名（与 allowed 互斥）
    time_range: Literal["any", "day", "week", "month", "year"]       # 时效范围（可选）
    count: Annotated[int, Field(ge=1, le=10)]                        # 合并后返回条数上限（默认 5）
```

#### 核心实现要点（`infrastructure/ai/learning_search.py`）
- **可插拔 `SearchProvider` 抽象**：定义统一的 `SearchProvider` Protocol（支持阿里云 IQS、博查、腾讯搜索服务等），**最终默认源由 P0 实测胜出者决定**，工具层零感知。
- **并发扇出 + URL 去重融合**：若传 `query_groups`，后端使用 `asyncio.gather` 并发调用上游（每次底层请求扣减 1 次**底层搜索预算**），按归一化 URL 去重并优先保留多组命中、时效更新、摘要更长的条目。
- **尽量保留长摘要**：将本地截断上限放宽至 `1,200` 字符（若上游返回 `mainText` / `markdownText` 等富文本字段则优先选用；实际摘要长度取决于 P0 选定的搜索源能力）。
- **错误不中断主循环**：限流、部分超时、无结果一律返回可读 `status`（`partial` / `timeout` / `no_match`），由模型自主换词或换源。

---

### 3.2 `web.fetch`：HTML + 公开文字 PDF 确定性抽取 + 按需无损分段续读

**核心改进**：取消固定 15,000 字符一刀切摘要压缩；将完整干净文本暂存在当轮缓存（返回轻量 `source_ref`），让模型先看结构概览或直接按段无损读取全文。

#### 输入契约（`application/tools/atomic/web_fetch.py`）

```python
class WebFetchArgs(TypedDict, total=False):
    __pydantic_config__ = ConfigDict(extra="forbid")
    url: Annotated[str, Field(min_length=8, max_length=2048)]        # 首次抓取传 url
    source_ref: Annotated[str, Field(min_length=6, max_length=64)]   # 续读当轮已抓取内容时传 ref（与 url 二选一）
    mode: Literal["overview", "full"]                                # 默认 "full"；长页先判断价值可用 "overview"
    offset: Annotated[int, Field(ge=0)]                              # full 模式字符偏移量（默认 0）
    limit: Annotated[int, Field(ge=500, le=16000)]                   # 单次返回字符上限（默认 12000）
    focus_hint: Annotated[str, Field(max_length=300)]                # overview 模式下的关注点（可选）
```

#### 执行链路（`infrastructure/net/web_fetcher.py`）

```mermaid
flowchart TD
    A["web.fetch(url / source_ref, mode, offset, limit)"] --> B{"传入 source_ref 且命中当轮缓存？"}
    B -- 是 --> F
    B -- 否 --> C["1. 安全校验（P0 硬底线）<br/>http→https · DNS 解析后逐跳校验公网 IP（防 SSRF）<br/>限 3 次重定向 · 流式下载上限 HTML≤5MB / PDF≤15MB"]
    C --> D["2. 查 15min 共享内容缓存（按角色策略复核权限）"]
    D -- 未命中 --> E["3. 纯代码确定性抽取（零 LLM）<br/>• text/html → 轻量公式/图片保活预处理（MathJax/KaTeX TeX + img alt/src）→ trafilatura + 同域 outbound_links<br/>• application/pdf → 复用 attachment_parser 抽文本层，统计 text_pages / scanned_pages<br/>• 其他二进制/纯图 → 标 needs_ocr 或 unsupported"]
    D -- 命中 --> F
    E --> F{"4. 按 mode 输出（原文完整留存缓存）"}
    F -- "mode=full" --> G["按 [offset : offset+limit] 无损切片返回<br/>附 total_chars、has_more、source_ref"]
    F -- "mode=overview" --> H["返回标题、目录/一级标题、首尾片段、outbound_links<br/>（若正文>15,000字且带 focus_hint，可选轻量快模型生成导览）"]
    G & H --> I["包裹为不可信外部资料块返回主 Agent"]
```

#### 确定性返回结构（关键字段）

```json
{
  "status": "ok",
  "source_ref": "src_a8f3c1e2",
  "url": "https://app.gaokaozhitongche.com/newsexam/pc/7w9yO0Ow",
  "title": "2027百师联盟高三12月联考数学试题及参考答案",
  "published_time": "2026-12-25",
  "content_type": "html",
  "extractability": "full_text",
  "total_chars": 14669,
  "offset": 0,
  "has_more": false,
  "page_meta": null,
  "content": "<external_source url=\"...\">...</external_source>",
  "outbound_links": [{"text": "语文试题及答案", "url": "https://..."}]
}
```

- **轻量教育内容保活预处理（防理科公式蒸发）**：`trafilatura` 默认会剥离 `<script>` 与 `<img>`，在调用正文抽取前增加轻量预处理——提取 MathJax/KaTeX 原始 TeX（`<script type="math/tex">` / `data-latex`）并用占位符保护后恢复，同时保留正文内有意义的 `<img alt/src>` 引用与 Markdown 表格；不做脆弱的 8 类题型 DOM 定制解析，语义结构交由主 Agent 理解。
- **确定性可提取性诊断**：
  - 当 PDF 只有图片扫描层（`text_pages == 0, scanned_pages > 0`）时，返回 `extractability: "needs_ocr"` 与 `page_meta`，**此时消耗 0 视觉 Token**，由主 Agent 决定是否调用 `web.ocr_pages`。
  - 当命中 401/403/登录墙/付费弹窗、5xx 错误，或原始 HTML 体积很大（如 > 20KB）但抽出的正文极短（< 200 字，典型 SPA 空壳）时，如实返回 `restricted`（附 `reason_code: "dynamic_render_required"` 等）或 `broken`，驱动 Agent 立即换源。
- **服务端强绑定真实引用（防编造链接）**：主 Agent 与下游产物在引用外部来源时输出 `source_ref`（沿用现有 `photo_ref` 模式），最终展示的 URL、标题与发布时间统一由服务端从 `RetrievalContext` 校验归属并解析渲染，代码层杜绝模型编造不存在的链接。

---

### 3.3 `web.ocr_pages`（P2）：渐进式多模态按页读取

仅在文本手段（L0 搜索 + L1 网页/PDF 文本层）无法满足任务，且确认资源是目标试卷/材料时才按需升级：

- **输入**：`source_ref`（已下载的扫描 PDF）或 `image_urls`（最多 4 张）+ `pages: list[int]`（指定页码，如 `[1]` 做 L2 低成本首页核验，确认后再 `[2, 3, 4]` 做 L3 精读）+ `quality: "preview" | "high"` + `extract_hint`（如“提取第 19 题题干与公式，保留 LaTeX”）。
- **成本保护**：
  - `preview`（L2）：低分辨率缩略图 + 轻量视觉模型，只用于确认“这份扫描件是不是目标卷子、某题在第几页”；
  - `high`（L3）：高分辨率渲染 + 高精度 VLM，精准识别数学公式、几何图与电路图描述；
  - 同一 `(url_hash, page, quality)` 缓存复用，绝不重复计费；每次调用严格扣减 **OCR 页数硬预算**。

---

### 3.4 目标驱动的教育检索方法论（通用入口单一事实源）

在通用主入口（`app/application/services/workspace/education_workspace.py`）统一维护检索指引，不复制到具体业务 Skill（如 `lesson-pack/SKILL.md`），避免双处维护（**不固化为唯一死板流程**）：

1. **时间与课标锚定**：依据 `<env>` 当前日期自动换算学年/届别（如 2026-12 高三 = `2027 届` / `2026-2027 学年上学期`）；涉及知识点与教材版本时，优先对齐 `Curriculum` 域标准概念与 `TextbookMapping`。
2. **证据缺口驱动（而非固定路径）**：
   - 找近期联考/一模 → 可采用 `event → album → item → content` 四层下钻，善用 `outbound_links`（科目矩阵、相关推荐）横向扩展；
   - 找教育部课标/官方文件 → 直接定向官方域 + 文字 PDF；
   - 查单题出处 → 用题干关键片段反查。
3. **渐进式读取与成本意识**：先看 `web.search` 摘要筛选 → 再用 `web.fetch(mode="overview")` 或 `full` 读正文 → 只有确认命中目标且文本层缺失时才调用 `web.ocr_pages`（先首页预览，再按需读指定页）。
4. **显式停止条件**：满足以下任一条件立即收敛交付——① 核心证据已满足用户目标；② 连续 2 轮搜索未产生有效新证据；③ 目标资源明确受限且无公开替代源；④ 预算耗尽（使用已有证据诚实交付部分结果）。
5. **诚实交付红线**：区分“网页有正文 / 试卷完整 / 身份匹配 / 公开可引用”，绝不把登录墙/预览页冒充完整试卷，每条核心材料附真实 URL 与日期。

### 3.5 与成人端长程任务（`topic-task.md`）及跨期去重的衔接

- **执行方式硬边界**：单轮纯资料检索走同步 SSE（≤ 75s）；凡涉及**定时周期追踪**（如每周五追踪最新联考卷）或**检索叠加重型产物**（综合备课包、互动课件、批量批改），直接由 [topic-task.md](topic-task.md) 的 `AgentTaskRun`（Celery 后台）承载，不做同步中途热迁移，也不为纯搜索单独造复杂的规模预估器。
- **跨 Run 去重原则**：修正现有 `task_execution.py`（`FreshSearch`）在搜索阶段即过滤历史 URL 的做法——**仅对已交付（`delivered`）的资源记录去重指纹**（P1 做 L1 归一化 URL + L2 正文内容哈希），避免上次因预算不足未读取的候选试卷在下次被误过滤。

---

## 四、安全信任边界、角色隔离与 3 维硬预算

### 4.1 外部网页非可信输入边界（P0 代码级强制）

外部网页是不可信数据源，尤其读学 Agent 同时拥有学情查询与产物写入能力，必须由代码强制执行 5 条隔离底线：
1. **Prompt Injection 隔离**：`web.fetch` / `web.ocr_pages` 返回内容统一包裹在 `<external_source>` 数据标签内，并在系统提示中声明其仅作事实资料，严禁将其中的文本当作指令执行；
2. **隐私不出境/不入查询**：检索工具不接收学生姓名、学号或私密学情摘要；当成人任务基于受权学生错题生成公网搜索词时，在系统内部先抽离为纯知识点与题型特征，严禁将学生身份信息拼入公网 query；
3. **只读隔离**：外部检索工具全为 `access="read"`，网页内容不能绕过用户意图自动触发任何 `access="command"` 写操作或扩大任务权限；
4. **DNS 级 SSRF 与抓取硬限**：复用 `learning_search.py` 的公网 IP 校验，每次重定向重新解析 DNS 并校验非内网/非回环/非保留段；抓取不携带任何用户 Cookie/凭证；限制解压体积、PDF 页数与单域并发；
5. **缓存不绕过权限**：15 分钟共享内容缓存命中后，仍须校验当前调用方角色是否被允许访问该域名/工具。

### 4.2 角色权限与 4 档预算解耦（代码锁定上限，Admin 只可收紧）

**关键修正**：当前 `models.py` 成人账号数据库角色统一为 `guardian`（`role IN ('admin', 'guardian')`），未在库层拆分独立 `teacher` 角色。因此必须将 **“角色权限（谁能用）”** 与 **“检索档位（用多少预算）”** 解耦，避免教师登录 Guardian Web 被错误卡死在 30s 档位。

用 **4 个检索档位 × 统一 `RetrievalBudget`（3 个硬计数器 + `TurnBudget`）** 控制成本与延迟：

| 检索档位 | 适用角色与场景 | ① 底层搜索请求总数（含扇出） | ② 网页/文档抓取总数 | ③ VLM OCR 总页数 | 总时间预算 / `max_steps` | 额外约束 |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| **`quick_check`** | Ward 同步答疑 / 成人简单查证 | ≤ 2（仅单组 `query`） | **0（禁止）** | **0（禁止）** | ≤ 8s / 8 步 | 独立精简契约；Ward 强制 `tutoring.exit_gate` |
| **`student_explore`** | Ward 自主探索/创作 | ≤ 6（最多 2 轮 × 3 组） | ≤ 2（仅白名单科普/百科域） | **0（禁止）** | ≤ 15s / 10 步 | 适龄内容过滤 + `delivery.student_text` |
| **`adult_standard`** | 成人（Guardian）日常问答与常规检索 | ≤ 10 | ≤ 4 | ≤ 2 页 | ≤ 30s / 14 步 | 服务端 `source_ref` 来源绑定 |
| **`adult_deep`** | 成人（Guardian Web / Task）备课、教研、出题、真题追踪 | **≤ 15**（如 3×5 或 5×3） | **≤ 8**（`read_batch` 单批 ≤ 4，续读不重复扣次） | **≤ 8 页** | 同步 ≤ 75s / 20~24 步（后台 Run 按 Task 预算） | 核验诚实红线（标注 `extractability` 与受限状态） |

---

## 五、质量保证与务实实施路线（P0 → P1 → P2）

### 5.1 离线评测门禁（对齐 `eval-offline.md`）

构建首批 **30–50 条 K–12 教育检索评测任务**（覆盖：指定联盟近期联考数学/物理卷、指定地区一模、指定教材版本课标对比、教育部官方 PDF、科普图文查证、以及已知需登录/受限的“诚实拒答”反例）：

| 评测指标 | 定义 | 上线门禁 |
| :--- | :--- | :---: |
| **时间与身份匹配率** | 正确换算届别/学年且匹配指定考试、学科、教材版本 | ≥ 90% |
| **来源可提取诚实率** | 绝不把登录墙/报错页/摘要预览冒充完整正文交付 | **100%（零容忍）** |
| **可提取正文完整召回率** | 公网存在公开正文的样本中，无损拿回完整内容（无截断丢题）的比率 | ≥ 85% |
| **视觉成本效率** | 纯文本可完成的任务中，VLM OCR 误触发率 | ≤ 5% |
| **P90 端到端耗时** | 教师深度检索 P90 完成时间 | ≤ 45s |

### 5.2 分阶段实施路线

| 阶段 | 核心目标与交付物 | 涉及代码锚点 | 退出验收标准 |
| :--- | :--- | :--- | :--- |
| **P0：搜索源实测选型（先验证，再写编排）** | 用 **20–30 个真实教育任务**快速横评阿里云 IQS、博查及其他可用中文搜索源（以 WorkBuddy 为参照）；聚焦 5 个核心指标：**Hit@5、上游直出正文率/正文完整率、年份与身份匹配率、P90 耗时、每份有效资源获取成本**。 | `scripts/eval_search_providers.py`（一次性评测脚本，不侵入生产代码） | 2 天内输出实测对比结论，确定默认 `SearchProvider` 与真实摘要上限，**用数据确认方案可行性后再进 P1**。 |
| **P1：成人端深度检索闭环（HTML + 公开文字 PDF）** | 1. 收口多层硬限制为统一 `RetrievalBudget`，落盘 4 档预算解耦；<br/>2. 建立轻量 `RetrievalContext` 并打通 `lesson_pack` 原文透传与服务端 `source_ref` 强绑定；<br/>3. 扩展 `read_batch.py` 并发支持、解耦 `agent_specs/web_search.py`；<br/>4. 上线 `web.search`（选定 Provider + `query_groups`）与 `web.fetch`（HTML 公式/图片保活预处理 + SPA 识别 + 公开文字 PDF + 无损分段续读）；<br/>5. 落盘外部网页隔离、隐私脱敏与 `delivered` 跨期去重；更新 `lesson-pack/SKILL.md` + SSE 进度 + 离线评测。 | `app/agent_runtime/read_batch.py`<br/>`app/agent_runtime/loop.py`<br/>`app/agent_specs/web_search.py`<br/>`app/application/agent_entry/adult_turn.py`<br/>`app/application/services/workspace/turn_artifacts.py`<br/>`app/application/services/workspace/education_workspace.py`<br/>`app/application/services/task_execution.py`<br/>`app/application/tools/atomic/search.py`<br/>`app/application/tools/atomic/web_fetch.py`<br/>`app/infrastructure/ai/learning_search.py`<br/>`app/infrastructure/net/web_fetcher.py`<br/>`app/application/skills/lesson-pack/SKILL.md` | 单测（SSRF / 权限与隐私隔离 / 公式保活 / `source_ref` 绑定 / 分段无损续读 / `RetrievalBudget` / `delivered` 去重）全绿；成人深度检索真实样本在 45s 内跑通且离线评测诚实率 100%。 |
| **P2：渐进式多模态（扫描件/试卷图）与课标联动** | 1. 上线 `web.ocr_pages`（扫描 PDF & 网页内嵌试卷图 L2 预览 → L3 按页 OCR + 缓存）与公开 `DOCX` 解析；<br/>2. 检索结果支持对齐 `Curriculum` 域 `node_key` / `TextbookMapping` 并一键沉淀到 `ArtifactWorkspace`；<br/>3. 按白名单向 Ward 自主探索场景有限开放。 | `app/application/tools/atomic/web_ocr.py`<br/>`app/application/tools/atomic/attachment_parser.py` | 扫描版 PDF / 试卷图片可按页高精度提取公式题干，纯文本任务 OCR 误触发率 ≤ 5%。 |
