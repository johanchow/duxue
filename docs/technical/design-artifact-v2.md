# 读学系统 — 教育产物 v2 极简正交架构设计（`design-artifact-v2`）

> 状态：目标重构方案（v2.0 · 2026-12-21）  
> 原则：**零历史兼容包袱（存量均为测试数据，不留兼容代码）· 方案简单整洁 · 验证优先 · 提升首通过率/正确率/生成速度**  
> 关联：[产品架构](../product/ARCHITECTURE.md) · [教育任务交付 PRD](../product/prd-artifacts.md) · [ArtifactWorkspace Domain](domain-artifact-workspace.md) · [MathStage v4.3 专题](topic-mathstage-interactive.md)

---

## 一、重构动机与核心目标

旧架构以单一枚举 `artifact_type`（对外 4 类 + ORM 内部 `live_talk_report`）同时承担**渲染形态、核验契约、权限控制与记忆归属**四项正交职责，带来四个结构性问题：
1. **代码与结构分裂**：成人文档（`blocks[]`）、学生绘本（`pages[]`）、对谈复盘（`live_talk_report`）维护三套平行管线；SQL 查询需靠 `coalesce(payload["owner_role"], ...)` 猜测归属角色。
2. **文档与互动互斥**：讲义与互动课件二选一，完整一堂课只能靠前端 URL 拼接临时连讲队列。
3. **核验时机过晚且内容重复求解**：仅在生成后按 Block 类型触发核验，模型漏题或改写普通段落易漏检；同一道题在讲义、课件、练习、解析中重复求解易产生答案漂移。
4. **生成慢且不稳定**：高频确定性场景仍让 LLM 从零手写大段页面与数学/几何代码。

**v2 架构的核心目标**：
- **极简正交底座**：保留 2 种纯渲染容器，全库统一一套文档与版本内核；
- **前置契约 + 内容复用**：先定轻量任务契约再生产，可复用题目/解法/科学模型一次核验、跨产物按版本引用；
- **极薄工具 + 分级生成**：拒绝重型私有 JSON 拼装 DSL，坚持“极薄原生 JS 工具函数（`StageKit`）+ 极少量高频整包母版 + G0–G3 按部分分级生成”，同步提升首通过率、正确率与生成速度。

---

## 二、一份产物的 4 层极简结构

| 层级 | 名称 | 存储位置 | 核心内容 | 唯一职责 |
| :--- | :--- | :--- | :--- | :--- |
| **第 1 层** | **身份与生命周期层**（`EduArtifact` 聚合根） | `edu_artifacts` | `artifact_id`、`owner_id`、显式非空 **`owner_role`**（`guardian` \| `ward`）、显式非空 **`container_kind`**（`block_doc` \| `interactive_stage`）、`title`、`retention_status`、`cursor`、`state_revision`、`source_thread_id` | 管归属权限、Undo/Redo 游标、并发 CAS 与保存/清理生命周期 |
| **第 2 层** | **版本契约与核验层**（`ArtifactVersion` 头部） | `edu_artifact_versions` | `version_no`、`parent_version_no`、本版 **`task_contract`**（硬约束清单：受众、必含项、禁泄答、原图瑕疵说明等）、**`verification`**（核验结论、交付成色 `verified` \| `draft_needs_review` \| `fallback_only`、待复核提示与依赖摘要） | 管“**为什么做**”与“**靠什么证明对**”，随版本不可变冻结，验收对照契约逐项核对 |
| **第 3 层** | **内容本体与引用层**（`ArtifactVersion` 主体） | `edu_artifact_versions` + `edu_contents` | • **`block_doc`**：有序 `blocks[]`（稳定 `block_id`、标准 `kind`、内联文本/素材，或 **`content_ref`** 引用独立核验内容，或 **`stage_ref`** 内嵌互动舞台）<br>• **`interactive_stage`**：`teaching_mode` + 轻量 `runtime_libs`（如 `["shell","kit","katex"]`）+ 母版参数 **或** 极简原生 JS/SVG 绘图脚本（调 `StageKit` 纯函数） | 管“**具体有什么内容**”以及按块局部修订、跨产物精确引用已核验事实 |
| **第 4 层** | **受众交付投影层**（`Delivery` 只读视图） | 运行时动态投影（不覆写版本） | 按 `audience`（教师/学生/家长）× `mode`（备课 / 授课投屏 / 自学 / 作业辅导 / 打印 PDF）动态裁剪呈现；发卷时生成只读 **`IssueRecord`**（锁定卷版、题序、分值与判据） | 管“**此刻谁在看、怎么用**”；权限只能收窄，实现同源多用与发卷批改版本强绑定 |

### 明确划在产物外部的 3 类状态
1. **生产运行态**（选档 G0–G3、调用与重试次数、耗时、取消状态）→ 归任务执行日志，不污染版本快照；
2. **真实学习证据**（学生手写作答、实验实测数据、口语对谈原话）→ 归 `Evidence`，编辑建议不反写历史事实；
3. **长期学习记忆**（学业掌握度、独立兴趣信号）→ 归 `Memory`，仅由获授权的真实事件驱动，不靠产物字段直接写。

---

## 三、双容器与双外壳交互范式

### 3.1 为什么 `container_kind` 只需 2 种？
从端侧渲染与执行的物理规律出发，K–12 教育产物本质只有两种形态：
- **`block_doc`（结构化数据驱动）**：原生组件（Web React / Flutter）确定性渲染，秒开、适配小屏、支持局部修订与双版 PDF 打印；统一承载讲义、试卷、批改诊断、成人图解、学生绘本、闪卡、探究日志、对谈复盘、家长手卡。
- **`interactive_stage`（实时程序执行）**：离线隔离沙箱（`StageShell` + `StageKit` + 原生 JS/SVG/Canvas）承载 60fps 动画、物理/几何约束联动与参数调优；既可独立全屏打开，也可通过 **`stage_ref`** 嵌入 `block_doc`。

> 边界说明：普通课堂投屏由 `block_doc` 的 `paged` 浏览模式承接；仅当未来需要自由拖拽绝对定位的独立幻灯片编辑器或非线性视频剪辑时，再按需扩展 `slide_deck` / `media_storyboard`。

### 3.2 `DocShell` 与 `StageShell` 对称交互范式

```text
interactive_stage  ──►  StageShell（2 种形态：problem_walkthrough 讲题壳 / concept_exploration 探索壳）
                        + StageKit 极薄原生 JS 工具函数（世界坐标 / 几何求交 / 时间轴 / 防 NaN）
block_doc          ──►  DocShell（3 种浏览：scroll 流式 / paged 翻页投屏 / print 打印分页）
                        + 5 种块级原子交互（reveal / interact / cross_link / target_revise / fallback）
```

**`DocShell` 3 种浏览范式**：
1. **`scroll`（流式阅读与对照）**：默认用于备课、自学、批改诊断；含 `grading_item` 时支持“原图 ↔ 诊断块”对照高亮。
2. **`paged`（分屏 / 翻页演示）**：用于授课投屏（`present`）、绘本翻页阅读、闪卡练习；投屏态强制“逐步揭示”，默认隐藏答案与 `teaching_notes`。
3. **`print`（纸张分页预览）**：严格按纸张分页、题图同页、预留作答空间；内嵌 `stage_ref` 自动降级为静态关键帧；学生卷物理剔除答案与备注。

**`block_doc` 5 种块级原子交互（全部由平台原生实现，LLM 零交互编码负担）**：
1. `reveal`：可控揭示（解析展开、分步提示、闪卡翻面；Ward 作业辅导态禁靠连点绕过答案保护）；
2. `interact`：受控输入与媒体播放（`quiz_item`、`observation_log`、`audio_asset`；作答与实测写入独立 `Evidence`，不改写产物版本）；
3. `cross_link`：跨块与舞台联动（原图定位、来源跳转、文内 `stage_ref` 原地/全屏切换）；
4. `target_revise`：按稳定 `block_id` 发起局部 Patch 修订，未选中块 100% 保留；
5. `fallback`：旧端遇未知 `kind` 优雅降级为可读文本/占位提示。

---

## 四、生产引擎：极薄能力工具 + G0–G3 按部分分级生成

### 4.1 能力建设铁律（拒绝重型私有 JSON 拼装 DSL）
- **绝不发明私有声明式组件拼装语言**：原生 HTML/SVG/Canvas/JS 与 KaTeX 是 LLM 的母语；私有 JSON 绑定协议会显著推高 LLM 幻觉率并在复杂高考题/长尾场景卡死。
- **能力库只留极薄两层**：
  1. **原生 JS 辅助原语（`StageKit`）**：几十个自解释纯函数，专治 LLM 最易翻车的确定性痛点（`StageShell` 布局、y 轴向上世界坐标、几何/解析求交、时间轴、NaN 拦截），按需渐进披露，随时允许混写原生 JS/SVG 兜底；
  2. **极少量高频整包母版**：仅对线上高频场景（如竖式、二次函数、单摆、浮力）沉淀参数化母版，5–10 秒秒出；绝不预建全学科大模板库。

### 4.2 G0–G3 按组成部分分级生成与渐进首交
* **G0 直接复用（1–3s）**：简单释义直答；已有版本切换投屏/打印视图零模型调用。
* **G1 母版参数配置（5–10s）**：命中已测高频母版，模型只填业务参数。
* **G2 能力组合（10–25s，主力路径）**：`block_doc` 积木 + `StageShell`/`StageKit` 原语组合，模型只写教学结构与少量核心绘图逻辑。
* **G3 受控开放定制（30–60s，长尾兜底）**：平台原语无法表达时允许定制代码，跑满沙箱实测 + 多态连环图 + 独立多模态科学核验。
* **渐进首交**：对高考压轴题等重型场景，内容求解与舞台渲染解耦——求解核验完成即秒展原题卡、原图瑕疵提醒与分步解析，后台并行完成动态几何舞台。

---

## 五、数据库极简模型（3 张核心写表）

1. **`edu_artifacts`**：主键 `artifact_id`；显式非空列 `owner_id`、`owner_role`、`container_kind`、`artifact_type`（过渡期语义标签）、`title`、`retention_status`、`state_revision`、`branch`、`cursor`、`source_thread_id`、`expires_at`、`updated_at`、`payload`、`photos`。
2. **`edu_artifact_versions`**：复合主键 `(artifact_id, version_no)`；不可变 JSON `payload`（含 `task_contract`、`verification`、`blocks[]` 或舞台配置）。
3. **`edu_contents`**：复合主键 `(content_id, version)`；独立可复用的已核验内容事实（`kind`、`owner_id`、`body`、`source`、`verification`、`created_at`），供 `ContentRef` 按版本精确引用。
4. **`edu_artifact_commands`**：命令幂等回执表（沿用）。

---

## 六、分阶段实施清单

- **Phase 1（底座显性化与契约收敛 — 本轮立即落地）**：
  1. `edu_artifacts` 显式增加 `owner_role`、`container_kind` 列与联合索引，新增 `edu_contents` 表与 Alembic 迁移；
  2. 彻底移除 `artifact_library.py` 中 SQL 解析 JSON 猜角色的逻辑，所有写入路径显式落 `owner_role` 与 `container_kind`；
  3. 落地领域模块 `app/contexts/artifact_workspace/domain/v2_contract.py`（`ContainerKind`、`DocLayoutMode`、`TaskContract`、`ContentRef`、`StageRef` 与前置契约核验函数）及 `edu_contents` 存取命令；
  4. 同步更新 `contracts/render/contract.json`（新增 `container_kinds` 与 `doc_layout_modes`）与契约测试。
- **Phase 2（统一文档管线与嵌套舞台）**：
  1. 学生绘本 `pages[]` 与 `live_talk_report` 彻底并入统一 `block_doc` 渲染与修订管线；
  2. `block_doc` 打通 `stage_ref` 内嵌舞台渲染与 `content_ref` 跨产物复用；
  3. 落地发卷 `IssueRecord` 与原卷版本强绑定批改。
- **Phase 3（生产提速与对照评测）**：
  1. `TaskContract` 接入主 Agent 生产前置约束；
  2. 补齐高中解析几何/力学高频 `StageKit` 纯函数原语；
  3. 以 3 类代表场景（带瑕疵高考压轴题、参数联动交互实验、双版打印+局部修订练习卷）跑盲评对照。
