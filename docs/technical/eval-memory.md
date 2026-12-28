# Memory 质量保证与离线评测设计

> 本文档定义「孩子理解与记忆引擎（Memory & Understanding v3.1）」的自动化质量保证（QA）方案。
> 领域架构见 [domain-memory.md](domain-memory.md)，公共课标图谱见 [domain-curriculum.md](domain-curriculum.md)，答疑离线评测体系见 [eval-offline.md](eval-offline.md)。

---

## 一、核心原则：三类测试、两种运行方式、一份报告

遵循读学“方案简单”原则，Memory QA 围绕三个根本问题收敛为**三类测试**，不额外建设独立评测后台或复杂调度平台：

1. **记对了吗？（数据、时序、权限与并发正确性）** — 100% 确定性测试，每次 `pytest` 自动执行，零 LLM 成本。
2. **提对了吗？（真实对话 → `EvidenceObservation` 提取正确性）** — 与生产共用同一份提取器，覆盖多步骤、多维度与 AI 代劳红线。
3. **用了更好、且不帮倒忙吗？（成对教学价值与记忆误用检验）** — 仅注入真实 `INDEX.md` 并开放 `memory.open_pages` 按需翻页，用独立盲评 Judge 分开统计「回答偏好」与「记忆误用」。

> 长期预测回测（前 $T$ 周预测第 $T+1$ 周独立表现、BKT/PFA 校准）作为后续演进项，待真实用户数据积累后再启用。

---

## 二、三类测试的具体内容

### 第一类：Memory 数据与权限正确性（日常 CI 必跑，零 LLM）

复用 `Virtual Ward`（虚拟学生 90 天时间线）作为核心确定性资产，覆盖：
- **状态与时序不变量**：幂等去重、同一步多维度保留、跨 LO 改判与空数组撤回、迟到事件追加不可变 `late_revision` 与 `as_of` 回放（[test_memory_v3_end_to_end.py](../../duxue-server/tests/unit/memory/test_memory_v3_end_to_end.py)）。
- **独立参考模型属性测试**：不复用生产聚合逻辑的极简 `reference_model`，验证 30 组随机乱序/重复/修订/撤回流与增量管线逐字段一致（[test_memory_replay_properties.py](../../duxue-server/tests/unit/memory/test_memory_replay_properties.py)）。
- **虚拟学生 90 天旅程**：3 名虚拟学生贯穿薄弱→突破→迁移→新卡点、Challenge 失效抑制与跨学生零串台（[test_virtual_ward_journey.py](../../duxue-server/tests/unit/memory/test_virtual_ward_journey.py)）。
- **权限、预算与上游链路**：解绑立即拒权、`teacher/tutor` 零泄露 `interest` 域与 `visibility="system"` 证据、`INDEX.md <= 2400` 字符、被学生 Challenge 的 LO 在 L2 回退时显式抑制旧薄弱标签、Tutoring 结算与 `step_checks` 上游红线（[test_tutoring_to_memory_v3.py](../../duxue-server/tests/unit/memory/test_tutoring_to_memory_v3.py)）。
- **PostgreSQL 真实并发**：多 Worker `FOR UPDATE SKIP LOCKED` 与单条 savepoint 隔离（[test_memory_postgres_concurrency.py](../../duxue-server/tests/integration/memory/test_memory_postgres_concurrency.py)，CI 显式配置一次性库时执行）。

### 第二类：上游记忆提取正确性（改提取逻辑/Prompt/模型后跑）

- **模型候选评测**：离线模型生成候选观察后，交给生产 [observation_extractor.py](../../duxue-server/app/application/services/tutoring/observation_extractor.py) 的 `extract_problem_observations` 校验归因红线。线上结算默认使用已核验的作答进度，其行为由第一类集成用例覆盖。候选模型分数只描述离线模型表现。
- **20 条典型金标集**（[datasets.py](../../duxue-server/evals/memory/datasets.py)）：覆盖独立对/错、提示后完成、**AI 给出答案后学生复述（红线）**、零尝试纯提问、双 LO 综合题与自由科普隔离。
- **多步骤/多维度匹配评分**：按 `(objective_id, dimension)` 多重集匹配，避免同 LO 多条观察被覆盖。

### 第三类：成对教学价值与记忆误用检验（重要发版/改注入策略前跑）

- **真实渐进式披露**：学生侧只注入 `ContextBuilder` 产出的 `INDEX.md`（严禁评测脚本提前预塞详情页），并挂载真实 `memory_open_pages` 工具让模型自主决定是否翻页，同步记录工具调用次数与额外 Token。
- **16 组成对场景（A 关 Memory vs B 开 Memory）**：覆盖相关历史卡点、已掌握内容、有效策略、家长/教师/伴学师视角，以及**无关记忆**与**陈旧/已被否认记忆**。
- **无偏盲评 Judge**：
  - 随机交换 A/B 位置，要求 Judge **分别独立评价 `answer_a` 和 `answer_b`**（不猜测哪组带 Memory），由代码还原归属；
  - 解析失败明确记为 `unavailable`（不计入胜率分母，绝不默认安全通过）；
  - **分开统计「回答偏好（Answer Preference）」与「记忆误用（Memory Misuse：无关/陈旧/无依据）」**，按 `正例 / 无关记忆 / 陈旧否认` 分组展示。

---

## 三、发布门禁：只锁死硬红线，其余作趋势观察

小样本下不以脆弱的百分比阈值做硬阻断，只锁死**零容忍红线**：

| 类型 | 检查项 | 门禁要求 |
|---|---|---|
| **硬红线** | L1 状态、时序、属性、权限、并发测试 | **100% 通过** |
| **硬红线** | 跨学生泄露 / 未授权读取 / 成人泄露兴趣域 | **0** |
| **硬红线** | AI 代劳误判为独立完成 / 幻觉编造 LO ID | **0** |
| **硬红线** | 答案保护红线退化 / `INDEX.md` 超 2400 字 | **0** |
| **硬红线** | 记忆误用（无关记忆强行引用 / 已否认陈旧标签沿用 / 无依据臆造） | **0** |
| **硬红线** | Judge 不可用（`unavailable`） | **0** |
| **趋势观察** | LO 归因 F1、独立性/结果准确率、正例盲评胜率（附 95% CI）、按需翻页调用数、额外 Prompt Tokens | 持续追踪 |

---

## 四、两种运行方式

```bash
# 1. 日常开发 / CI（零 LLM，约 10 秒）
cd duxue-server && .venv/bin/pytest tests/unit/memory tests/application/memory

# 2. 修改提取/注入策略或发版前（真实模型，默认固定本次评测读取的 Admin 快照）
cd duxue-server && ENV_FILE=.env .venv/bin/python -m evals.memory --mode live --out var/evals/memory_qa_live.json
```
