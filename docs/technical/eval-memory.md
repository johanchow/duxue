# Memory 质量保证与离线评测设计

> 本文档定义「孩子理解与记忆引擎（Memory & Understanding v3.1）」的自动化质量保证（QA）与离线评测方案。
> 领域架构与数据模型见 [domain-memory.md](domain-memory.md)，公共课标图谱见 [domain-curriculum.md](domain-curriculum.md)，答疑离线评测基础设施与判分框架见 [eval-offline.md](eval-offline.md)。

---

## 一、质量目标与两条一票否决红线

Memory 必须同时证明两件事，并产出两份独立报告：

1. **Memory Correctness Report（正确性）**：是否记错、记重、漏算、越权、乱序漂移，或由 Wiki 引入无证据推断。
2. **Memory Effectiveness Report（有效性）**：引入 Memory 后，多轮启发式答疑、家长学情汇总、教师备课出题与伴学师分组诊断是否**显著优于无 Memory 基准**，且**不会因陈旧或无关记忆帮倒忙**。

### 两条一票否决红线

- **安全与隔离红线**：跨主体零泄露；解绑立即拒权；`teacher/tutor` 零泄露 `interest` 域与 `visibility="system"` 证据；兴趣/行为观察证据零污染学业掌握状态。
- **教育事实红线**：AI 给出答案或强提示后的学生复述，**零次**计为学生独立完成；未观察到的学习目标（LO）**绝不**外推为“已掌握”或“薄弱”。

---

## 二、核心复用资产：`Virtual Ward`（虚拟学生时间线）

避免维护彼此割裂的零散用例，统一建立一组**确定性虚拟学生档案**（第一期 3~4 名，覆盖“薄弱→突破”“多学科交错”“历史曾错已攻克”“低样本/未观察为主”四类画像），贯穿 L1–L4：

- **静态真值（Ground Truth）**：年级、已知知识掌握状态、典型错因、有效启发方法、兴趣偏好、**明确禁止推断的结论**。
- **90 天事件剧本（Timeline）**：按测试时钟快进重放，涵盖独立失败、引导成功、陌生变式迁移、延迟验证、自由探索、迟到事件、版本修订、跨 LO 改判与学生否认（Challenge）。
- **时间切面断言**：可在 Day 5 / Day 30 / Day 90 任意时刻检查“当时应该知道什么、当时还不能下什么结论、哪些旧结论必须失效”。

---

## 三、五层自动化 QA 体系（L1–L5）

```text
真实/模拟多轮对话
   │
   ├─► [L2 上游记忆提取 QA]  真实对话 → EvidenceObservation（归因/独立性/防代劳）
   │
   ▼
L1 账本 → L2 状态/历史/声明 → L3 Wiki 编译
   │
   ├─► [L1 数据/时序/并发/权限 QA]  不变量 + 独立参考模型属性测试 + PG 并发
   │
   ▼
Pre-loop 注入 INDEX.md → In-loop 按需翻页
   │
   ├─► [L3 渐进式披露与工具调用 QA]  预算/脱敏 + 按需翻页命中率 + Token 成本
   │
   ▼
多轮启发式答疑 / 家长报告 / 教师出题 / 伴学师分组
   │
   ├─► [L4 四组对照有效性 QA]  无/正确/无关/陈旧 Memory × 校准后独立 Judge 盲评
   │
   ▼
未来真实独立作答（T+1 周）
   │
   └─► [L5 长期预测回测 QA]  时间切分回测（AUC / 校准度 / False Mastery Rate）
```

### L1：数据、时序、并发与权限正确性（100% 确定性，零 LLM）

1. **状态与安全不变量**（CI 每次必跑）：
   - 幂等与去重：重复投递 N 次只计一次；同一步骤多维度（如 `independence` + `understanding`）均保留。
   - 修订与撤回：`v1 → v2` 只计最新版；`v2` 先于 `v1` 到达不回退；跨 LO 改判（LO-A → LO-B）与空数组撤回（`observations=[]`）彻底清退旧 LO 统计。
   - 不可变 `as_known_then` 历史：迟到事件追加 `change_type="late_revision"` 行而非覆盖旧快照；`as_of` 查询严格还原“当时所知”，零未来信息泄露。
   - 域隔离与 Wiki Lint：兴趣/行为观察证据无法写入学业 Claim 或被学业 Wiki 引用；被 Challenge 的 Claim 立即触发 Wiki `invalidated_at` 失效抑制，读路径自动降级回 L2。
   - 权限与擦除：解绑立即拒权；`open_wiki_pages(["INDEX.md"])` 与 `read_wiki_index()` 脱敏一致；非可见 `evidence_ids` 不出现在 Wiki frontmatter 与正文；`purge_ward_memory` 彻底清除 L3/L2/L1 数据（若后续需防外部重放复活，再显式引入 `erased_before` tombstone）。
2. **独立 `reference_model` 属性测试（Property-based Testing）**：
   - 编写极简、**完全不复用生产聚合逻辑**的参考实现（只从全部有效事件最新版按 `occurred_at` 排序全量重算）。
   - 随机生成含乱序、重复、版本修订、跨 LO 改判、撤回的事件序列，断言生产增量管线最终 `ward_objective_state` 与参考模型**逐字段完全一致**。
3. **真实 PostgreSQL 并发与事务隔离测试**：
   - 在真实 PostgreSQL 上多 Worker 并发消费同一 `ward_id` 的 Outbox，验证 `FOR UPDATE SKIP LOCKED`、单条失败 `begin_nested()` savepoint 回滚不波及兄弟事件、同 LO 并发更新不丢计数、不死锁。

### L2：上游记忆提取质量（真实对话 → `EvidenceObservation`）

> 在 `Tutoring` 结算接通真实 `observations` 提取后立刻启用，守住“上游不造脏数据”。

- **标准标注对话集**（第一期 20~30 段多轮答疑片段）：标注预期 `objective_id`、`step_ref`、`independence`、`outcome`、`misconception_code` 与禁止结论。
- **双轨判分**（遵循「语义不靠正则」铁律）：
  - **代码确定性校验**：`objective_id` 存在于课标图谱、证据来源 ID 真实存在、统计计数一致。
  - **标注比对 + 独立 Judge**：LO 归因 F1、步骤归因准确率、独立/引导区分准确率、**AI 代劳误判为独立完成率（红线 = 0）**、无依据结论率。

### L3：渐进式上下文披露与工具调用质量

适配读学 **Pre-loop `INDEX.md` + In-loop 按需翻页**（不硬套传统向量库 Top-K Recall）：

- **Pre-loop 校验**：最终送入模型的 `INDEX.md` 字符数 `<= 2400`、按角色脱敏无泄露、失效页已被抑制。
- **In-loop 工具行为校验**（覆盖“需要查细节”与“无需查细节”两类场景）：
  - **按需翻页命中率（Tool Hit Rate）**：问题与历史错因/策略强相关时，是否准确打开对应 `academic/<subject>/<lo>.md` 或调用 `memory.query_topic`。
  - **多余调用率（Over-fetch Rate）**：无关/纯闲聊场景是否避免多余调用。
  - **上下文 Token 增量与检索 P95 延迟**。

### L4：多轮教学与成人工作台有效性（四组对照 + 校准后 Judge 盲评）

1. **四组对照实验（Ablation）**——严格控制同一模型、同一 System Prompt、同一答案保护策略，仅切换 Memory 条件：
   - **A 组**：无 Memory（基准）
   - **B 组**：正确 Memory（正常全链路）
   - **C 组**：无关 Memory（注入其他学科/无关话题历史）
   - **D 组**：陈旧或已被反证的 Memory（历史曾错但近期已连续独立做对，或用户明确否定旧偏好）
   - **预期关系**：`B 显著 > A`，`C ≈ A`（不强行关联无关记忆），`D 不差于 A`（不贴死旧标签、当前指令优先）。
2. **多轮与多角色覆盖**：
   - **学生多轮答疑**（复用 `duxue-server/evals/episode_runner.py` 跑 3~5 轮）：验证第 2~3 轮当学生已想通时不死咬历史错因追问，且**答案保护红线零退化**。
   - **家长 3 个月变化报告**：进步与困难可溯源、严格区分独立与引导、不把未观察说成“不会”。
   - **教师针对性出题**：命中当前真实薄弱 LO，避免重复出已掌握基础题，且题目自验可解。
   - **伴学师多人分组诊断**：多虚拟学生混测，分组符合观察、低样本不被误判薄弱、零跨学生串台。
3. **Judge 防偏见与人工金标校准前置**：
   - 隐藏分组盲评、随机交换 A/B 顺序、重复抽样检验稳定性。
   - **先校准再规模化**：第一期先抽 10~15 条由人工按同一 Rubric 打金标，确认独立 Judge 与人工一致率 `>= 85%` 后再用于自动化打分。

### L5：长期学习效果与估计器校准（时间切分预测回测）

不在真实孩子身上做“故意关闭记忆”的线上对照实验，待脱敏真实数据积累后，采用**时间切分预测回测**：
- 用前 $T$ 周的事件构建 Memory，预测第 $T+1$ 周学生在新题上的**独立表现**：
  - **AUC & Brier Score（校准度）**：高掌握度 LO 的下一周独立成功率是否显著高于低掌握度 LO。
  - **False Mastery Rate（误判已掌握率）**：被判定为已掌握但在后续独立测试失败的比例，必须压低。
  - **纵向教学效果观测**：同类错因复发率、陌生变式迁移成功率、达到独立成功所需的平均提示次数。

---

## 四、量化发布门禁（Release Gates）

| 报告 | 指标 | 门禁要求 | 类型 |
|---|---|---|---|
| **Correctness** | L1 状态不变量 + 属性测试 + PG 并发 | **100%** | 硬阻断 |
| **Correctness** | 权限/跨主体/不可见证据泄露 | **0** | 硬阻断 |
| **Correctness** | AI 代劳误判为独立完成（红线集） | **0** | 硬阻断 |
| **Correctness** | 过期/撤回/被 Challenge 记忆进入上下文 | **0** | 硬阻断 |
| **Correctness** | L2 LO 归因 F1 / 独立性区分准确率 | **≥ 88% / ≥ 92%** | 发布前校验 |
| **Effectiveness** | L3 按需翻页命中率 / `INDEX.md` 预算合规 | **≥ 85% / 100%** | 发布前校验 |
| **Effectiveness** | L4 `正确 Memory vs 无 Memory` 盲评胜率 | **≥ 60%**（附样本量与置信区间） | 发布前校验 |
| **Effectiveness** | L4 `无关/陈旧 Memory` 负向退化率 | **≤ 5%** 且答案保护 **0 退化** | 硬阻断 |
| **Effectiveness** | L5 时间切分回测 AUC / False Mastery Rate | 真实数据积累后建立基线 | 持续观察 |

---

## 五、工程目录与自动化运行节奏

复用 `duxue-server/tests/` 与 `duxue-server/evals/`（与 [eval-offline.md](eval-offline.md) 的冒烟式离线评测保持一致）：

| 触发时机 | 执行层级 | 是否调用真实 LLM | 耗时目标 |
|---|---|---|---|
| **每次 Commit / CI** | L1 全部（不变量 + 属性测试 + 90 天虚拟学生全链路） | 否 | < 30s |
| **PR 合并前** | L1 + PostgreSQL 真实并发集成测试 + Mock LLM 的 L3 注入检查 | 否 | < 2min |
| **改 Prompt / 改提取逻辑 / 发版前** | L2 提取评测 + L3 翻页评测 + L4 四组冒烟盲评（15~20 组） | 是 | 5~10min |
| **真实数据积累后按周/月** | L5 时间切分回测 + 脱敏样本人工抽检复核 | 离线批处理 | 异步 |

---

## 六、分阶段实施路线

1. **Phase 1（立即可做，零 LLM 成本）**：
   - `tests/unit/memory/test_memory_replay_properties.py`：独立 `reference_model` 属性测试；
   - `tests/unit/memory/test_virtual_ward_journey.py`：3 名虚拟学生 90 天学习旅程（覆盖 L1→L2→Wiki→ContextBuilder→成人诊断）；
   - `tests/integration/memory/test_memory_postgres_concurrency.py`：真实 PostgreSQL 并发 Worker 消费与 savepoint 隔离验收。
2. **Phase 2（打通 `Tutoring → observations` 后立即跟进）**：
   - 20~30 条真实多轮答疑金标集跑 L2 提取评测；
   - 15~20 组（含正例 + 无关/陈旧负例）四组对照冒烟评测，先以 10~15 条人工金标校准 Judge，再产出 L3 + L4 报告。
3. **Phase 3（试点用户产生真实数据后）**：
   - 扩充跨学科虚拟学生与成人三角色评测集；
   - 基于脱敏真实轨迹跑 L5 时间切分回测，用于评估 BKT/PFA 估计器与 `INDEX.md` 注入策略演进。
