# 读学系统 — Curriculum（公共课标与知识图谱）Domain 设计

> 状态：目标设计（v1.2 · 2026-12-27 · 补齐 `Subject → Concept → Learning Objective` 知识逻辑结构与核心设计决策，精简重复接口与表图）
> 归属域：`Curriculum`（Supporting Domain）
> 关联：[DDD 系统级 Overview](ddd-overview.md) · [Memory & Understanding Domain](domain-memory.md) · [ProblemSolving Domain](domain-problem-solving.md) · [Tutoring Domain](domain-tutoring.md) · [ArtifactWorkspace Domain](domain-artifact-workspace.md) · [Evaluation Domain](domain-evaluation.md)

---

## 一、边界、上下游与统一语言

### 1.1 职责与非目标

**职责**：`Curriculum` 是全系统共享的**静态公共课程知识体系（Supporting Domain）**，以中国大陆 K–12 国家课程标准（《义务教育课程方案和课程标准（2022年版）》《普通高中课程标准（2017年版2020年修订）》）为顶层依据，维护结构化的学科知识体系、可观察可评价的学习目标（Learning Objective）、先修依赖有向无环图（DAG）、教材版本映射与课标达标要求，并以稳定的只读 Query（Published Language）向上游与下游各 Core Domain 提供统一知识坐标。

**非目标**：
- 不存储任何具体学生（Ward）或教师（Educator）的个人记忆、学习证据、掌握度状态或诊断记录（归属 [Memory & Understanding](domain-memory.md)）；
- 不拥有具体题目档案、求解路线或变式题生成（归属 [ProblemSolving](domain-problem-solving.md) 与 [ArtifactWorkspace](domain-artifact-workspace.md)）；
- 不直接决定教学对话步骤、答案保护或最终诊断结论（仅提供结构化知识关系与候选先修假设依据，由消费方在业务上下文中裁决）；
- 不将教材章节顺序等同于知识本身——知识点标识不包含年级号或教材版本号，教材目录仅作为外挂视图映射。

### 1.2 上下游与集成方式

```mermaid
flowchart LR
    EDU[教研维护 / Git 课标基线] -->|PublishCurriculumRelease| CU[Curriculum / Supporting]
    CU -->|Published Language 只读 Query| PS[ProblemSolving / Core]
    CU -->|Published Language 只读 Query| TU[Tutoring / Core]
    CU -->|Published Language 只读 Query| AW[ArtifactWorkspace / Core]
    CU -->|Published Language 只读 Query| MU[Memory & Understanding / Core]
    CU -->|Published Language 只读 Query| EV[Evaluation / Core]
```

*全系统 Domain Map 唯一维护于 [ddd-overview.md](ddd-overview.md)。本域不消费任何学生运行态事件，对全系统零循环依赖。*

### 1.3 统一语言（Ubiquitous Language）

| 术语 | 本域定义 | 说明与边界 |
|---|---|---|
| **CurriculumNode** | 公共知识体系中的稳定节点 | 通过 `level` 统一表达三级结构：`subject`（学科）→ `concept`（知识概念）→ `objective`（学习目标 LO） |
| **Learning Objective (LO)** | 可观察、可评价的原子学习目标 | 拆分原则：**当两个能力可独立掌握、独立出错、且需要不同教学干预时拆分**；个人掌握状态主要挂在 LO 上 |
| **topic_key / node_key** | 语义稳定的全局唯一标识（**不含年级和教材版本**） | 如 `math.algebra.quadratic.complete_square`；支持跨学段螺旋上升与多教材复用 |
| **Prerequisite / Relation Edge** | 节点间语义关系边（`curriculum_relations`） | 支持多类关系：`requires`（先修依赖，区分 `hard` / `soft`，严格校验 DAG 无环）、`assesses`（Learning Objective 与多个 Concept 多对多关联）、`related_to`（横向知识关联） |
| **TextbookMapping** | 教材版本与学段章节视图映射 | 将 `(edition, grade, term, unit)` 映射到标准 `node_key`，换教材不影响知识节点本身 |
| **AssessmentRubric** | 源自课标学业质量标准的达标描述 | 说明“何种独立表现算达成、何种任务可验迁移、典型误区有哪些”，供教研、解题核验与诊断参考 |
| **CurriculumRelease** | 公共图谱的不可变发布版本 | 管理版本升级及节点的拆分/合并重定向（`deprecated_by / split_into`），保证历史证据可回溯 |

---

## 二、知识逻辑结构与核心设计决策

### 2.1 `Subject → Concept → Learning Objective` 三级知识结构

本域用单一节点模型 `CurriculumNode`（通过 `level` 区分）表达**三级逻辑层次**，并叠加**横向先修关系（`requires`）**、**跨概念评价关系（`assesses`）**与**外挂教材目录映射（`TextbookMapping`）**：

```text
Subject（学科）                 如：math（数学）
 └── Concept（知识概念）        如：math.quad_graph（二次函数的图像与性质）
      ├── Learning Objective    如：math.quad_graph.complete_square（会把一般式配方为顶点式）
      │    ├── assesses ──▶ Concept: math.quad_eq_solve（同时评价“配方法”概念，多对多）
      │    └── standard_ref: 义务教育数学课标 2022 · 第四学段/数与代数/函数
      ├── Learning Objective    如：math.quad_graph.vertex_axis（能由顶点式说出顶点和对称轴）
      └── Learning Objective    如：math.quad_app.max_min（结合定义域求最值与实际应用）

横向先修依赖（requires · DAG）：
  math.monomial_poly（整式与多项式） ──[hard]──▶ math.quad_graph（二次函数图像与性质）
  math.quad_function（二次函数概念） ──[hard]──▶ math.quad_graph ──[hard]──▶ math.quad_app

外挂教材视图（TextbookMapping · 不侵入节点主键）：
  人教版 · 九年级上册 · 第二十二章  ──▶ [math.quad_function, math.quad_graph, math.quad_app]
  北师大版 · 九年级下册 · 第二章    ──▶ [math.quad_function, math.quad_graph, math.quad_app]
```

* **`Subject`**：宏观学科入口，对应 Memory 中的学科总结（`_overview.md`）与权限/覆盖率统计边界；
* **`Concept`**：教研与目录组织单元（大致对应教材的一节或一个微主题），负责结构化导航与汇总；
* **`Learning Objective (LO)`**：**可观察、可评价的原子能力单元**——学生个人的客观表现、历史轨迹与错因主要挂载在 LO 上，Concept 与 Subject 级状态由下层 LO 去重汇总产生。

### 2.2 核心设计决策与理由

| 设计决策 | 为什么这样做？ |
| :--- | :--- |
| **1. 为什么要拆出 `Learning Objective` 第三级，而不是只建到 `Concept`？** | 单个 Concept 颗粒度太粗。例如学生可能“会画抛物线、懂对称轴，但不会配方法求顶点、不会带定义域求最值”，若只在 `二次函数` 上记一个状态，既无法指导下一轮精准答疑，也无法定位具体错因。**拆分原则**：当两个能力可以独立掌握、独立出错、且需要不同教学干预时拆分；若永远一起教、一起评，则不强行细分。 |
| **2. 为什么 `node_key` 不含年级，且用 `grade_start / grade_end` 区间 + 外挂 `TextbookMapping`？** | 中国大陆多版本教材（人教、北师大、苏教等）对同一知识点的安排常差 1 个学期甚至 1 个年级，且语数外存在大量跨年级螺旋上升的能力（如分数运算、修辞理解）。`node_key` 脱离年级才能保持跨学年稳定；用 `grade_start / grade_end`（`1..12`）在无教材版本时也能精准按年级切片，有教材版本时再由 `TextbookMapping` 对齐到具体册次与单元。 |
| **3. 为什么保留 `primary_parent_key` 同时引入 `curriculum_relations` 多对多？** | 仅靠单一树形 `parent_key` 无法表达“一个 LO 同时评价多个概念”（如“根据 v-t 图像求位移”同时涉及运动学、图像与面积）或跨章节关联，容易逼出重复建点。因此用 `primary_parent_key` 支撑清爽的目录导航，用 `curriculum_relations` 表达 `requires / assesses / related_to`，且**仅对 `requires` 先修子图做 DAG 无环校验**；统计覆盖率时按唯一 `node_key` 去重。 |
| **4. 为什么全表纳入 `release_version` 不可变联合主键，且拆分不继承旧掌握度？** | 课标或教研标准随年份演进，如果新版本直接覆盖旧节点，历史证据就无法还原当时依据的达标标准与教材映射。保留多版本快照可随时按原版本重放；发生 1→N 拆分时，旧目标的掌握结论不能直接复制给所有子目标，必须由下游 `Memory` 回到 L1 历史证据重新归因，防止虚假掌握。 |

---

## 三、领域模型（Domain Model）

`Curriculum` 是以只读查询为主、受控版本发布的轻量级 Supporting Domain。遵循 [DDD 规范](../../.cursor/skills/domain-driven-design/SKILL.md) 的务实原则，不为简单静态词表制造繁琐的逐节点写仪式，仅围绕真实不变量设立核心写聚合。

### 3.1 Aggregate Map

- 图源：本节 Mermaid。
- 写聚合数量：**1 个 Aggregate Root**（`CurriculumRelease`）。
- 一致性边界：每次课标图谱变更（新增/修订节点、先修边、教材映射或节点拆分/合并）作为一次版本化发布原子校验并生效；只读视图直接从已发布快照提供查询。

```mermaid
flowchart LR
    CR["CurriculumRelease<br/>(Aggregate Root)"] -->|原子校验并发布| CN["CurriculumNode<br/>(Entity · release_version+node_key)"]
    CR -->|原子校验 requires 无环性| CE["CurriculumRelation<br/>(Value Object · requires/assesses/related_to)"]
    CR -->|原子校验目标存在| TM["TextbookMapping<br/>(Value Object · release_version)"]
    CR -.->|发布后提供版本化只读查询| Q["Curriculum Query Store<br/>(Published Language)"]
```

### 3.2 Aggregate Root Summary

本域共拥有 **1 个 Aggregate Root**：

| Aggregate Root | 一致性边界 | 业务职责 |
|---|---|---|
| `CurriculumRelease` | 单次不可变课标版本发布内的全部节点、关系边、教材映射与节点演进重定向原子校验并提交 | 守卫核心不变量：① **`relation_type = requires` 的先修边集合严格构成 DAG（无环）**（不要求 `related_to` 等非先修边无环）；② 历史发布版本不可被覆盖，稳定 `node_key` 不可复用，废弃节点必须声明 `redirect_keys` 且目标有效；③ `objective` 节点须指定 `primary_parent` 供目录导航，并允许通过 `assesses` 关联多个 Concept；④ 教材映射引用的 `node_key` 必须处于同版本活跃态 |

### 3.3 Entity Inventory（域内共享）

| Object | Kind | Identity | 行为与不变量职责 |
|---|---|---|---|
| `CurriculumNode` | Entity（由 `CurriculumRelease` 管控版本快照） | `(release_version, node_key)`（`node_key` 跨版本稳定且不含年级） | 承载 `level(subject\|concept\|objective)`、`subject`、`primary_parent_key`（主目录归属）、`title`、`grade_start`/`grade_end`（建议年级区间 `1..12`，单年级取同值，跨年级或教材错位取区间）、`status(active\|deprecated)`、`aliases`、`learning_objectives`、`assessment_rubric` 与 `redirect_keys`；`deprecated` 节点不可新增先修边 |
| `CurriculumRelation` | Value Object | None（按 `(release_version, source_key, target_key, relation_type)` 比较） | 统一表达 `requires`（先修依赖，带 `strength: hard\|soft`）、`assesses`（LO 关联多个 Concept）与 `related_to`（横向关联）及 `reason`；禁止自环，`requires` 子图严禁成环 |
| `TextbookMapping` | Value Object | None（按 `(release_version, edition, grade, term, unit_code, node_key)` 比较） | 将地区/出版社教材目录（如人教版九上第二十二章）版本化映射到活跃 `CurriculumNode` |
| `StandardRef` | Value Object | None | 记录法定课标出处（如 `义务教育数学课程标准 2022 · 第四学段/数与代数/函数`），保证每条学习目标可溯源 |

### 3.4 Aggregate Internal UML

```mermaid
classDiagram
    class CurriculumRelease {
        +release_version
        +subject
        +status
        +validate_requires_dag()
        +validate_redirects()
        +publish()
    }
    class CurriculumNode {
        +release_version
        +node_key
        +level
        +primary_parent_key
        +title
        +grade_start
        +grade_end
        +status
        +aliases
        +redirect_keys
    }
    class CurriculumRelation {
        +release_version
        +source_key
        +target_key
        +relation_type
        +strength
        +reason
    }
    class TextbookMapping {
        +release_version
        +edition
        +grade
        +term
        +unit_code
        +node_key
    }
    class StandardRef {
        +standard_name
        +year
        +section_path
    }
    CurriculumRelease "1" *-- "1..*" CurriculumNode
    CurriculumRelease "1" *-- "0..*" CurriculumRelation
    CurriculumRelease "1" *-- "0..*" TextbookMapping
    CurriculumNode *-- StandardRef
```

### 3.5 节点生命周期与版本演进规则

`CurriculumNode` 仅有两态：`active → deprecated`，且**不同 `release_version` 的快照在数据库中物理共存、互不覆盖**。
- **禁止物理删除已发布版本或节点**：因下游 `Memory` 的历史证据与演化记录长期引用当时的 `(curriculum_version, objective_id)`，必须保证可按原版本恢复当时的达标标准与教材映射；
- **修订文案、增补别名、调整教材映射**：发布新版本快照，默认查询切至最新版，历史回放按原 `release_version` 查询；
- **知识点拆分或合并（重要红线）**：
  - 将旧节点在新版本置为 `deprecated` 并在 `redirect_keys` 中声明 1→N 拆分或 N→1 合并映射；
  - **拆分绝不直接继承原掌握状态**：例如旧目标 `二次函数综合应用` 拆分为 `实际建模` 与 `定义域分析` 后，下游 `Memory` 不可直接把原掌握结论复制给两个新目标，而必须回到 L1 历史证据重新归因（有充分证据的新目标更新状态，无证据的保持 `unobserved`）；
  - **覆盖率去重**：因 LO 允许通过 `assesses` 关联多个 Concept，计算学科覆盖率时必须按唯一 `node_key` 去重计数。

---

## 四、Application Commands

本域写操作仅由受控的教研发布流程（Git 源同步 CLI 或 Admin 发布入口）触发，不向学生或普通成人端开放写接口。

### 4.1 State-change Trigger Matrix

| Trigger and source | Interface / entrypoint | Receiving Command | Aggregate / domain method | Local domain event | Outbox / query | Consistency, idempotency, failure |
|---|---|---|---|---|---|---|
| 教研提交新课标包（Git manifest / Admin 发布） | CLI / Internal Admin Endpoint | `PublishCurriculumRelease` | `CurriculumRelease.validate_dag()` → `validate_redirects()` → `publish()` | `CurriculumReleasePublished` | 原子刷新只读表与别名索引；可选通知下游做离线重映射检查 | 单本地事务；按 `subject + release_version` 幂等；DAG 成环或断链直接拒绝整批发布，保持上一稳定版本不变 |

### 4.2 `PublishCurriculumRelease`

```python
class PublishCurriculumReleaseInput(BaseModel):
    actor_id: str
    subject: str
    release_version: str        # 如 "math-2026.1"
    nodes: list[dict]
    edges: list[dict]
    mappings: list[dict]
    checksum: str               # Git 源文件 SHA-256，用于幂等校验
```

- **授权**：仅允许系统发布角色 / 教研管理员；
- **事务边界**：单个本地数据库事务，验证通过后原子更新版本记录与对应学科的节点、边及映射；
- **幂等性**：相同 `(subject, release_version, checksum)` 重复发布无副作用；同版本号不同 `checksum` 返回冲突（409）；
- **失败行为**：发现环路、孤立父节点、无效 `redirect_keys` 或缺失课标出处时整批回滚，返回结构化诊断错误列表。

---

## 五、Query Side / CQRS（Published Language）

`Curriculum` 对外暴露强一致的只读 Query Port（进程内 Python Port；未来可按需暴露只读内部 API），是 `Memory`、`ProblemSolving`、`Tutoring`、`ArtifactWorkspace` 和 `Evaluation` 的统一知识查询入口：

| Query | 消费者 | 用途与返回内容 | 新鲜度 |
|---|---|---|---|
| `GetNode(node_key, release_version=None, follow_redirect=True)` | 全消费域 | 按稳定键读取指定版本（默认最新版）节点详情、达标标准、课标来源及重定向目标；支持历史证据按原版本还原当时标准 | 强一致 |
| `ListPrerequisites(node_key, release_version=None, max_depth=2, strength=None)` | `Memory`、`Tutoring` | 沿 `relation_type = requires` 向上游递归查询 1–N 跳先修依赖节点与依赖理由（`hard` / `soft`），用于生成诊断候选假设 | 强一致 |
| `GetCurriculumSlice(subject, release_version=None, grade=None, cumulative=False, edition=None, term=None)` | `Memory`、`ArtifactWorkspace`、`Evaluation` | 返回指定版本及学科/年级或教材单元下的 `Concept → Learning Objective` 树结构（含唯一 LO 去重集合）：指定 `edition` 时走 `curriculum_mappings` 精确教材单元；未指定 `edition` 时按 `grade_start <= grade AND grade_end >= grade`（或 `cumulative=True` 时 `grade_start <= grade`）精准切片 | 强一致 |
| `ResolveTopicAliases(query_text, subject=None, release_version=None, limit=5)` | `Memory`、`ProblemSolving`、`Tutoring` | 结合别名精确匹配与轻量语义相似度，将自然语言题干或口语表述归一化为候选标准 `node_key` 列表（附置信度；无高置信命中允许返回空，不强制硬匹配） | 强一致 |
| `ListObjectivesByConcept(concept_key, release_version=None)` | `Memory`、`ArtifactWorkspace` | 获取某知识概念下全部关联的活跃 `Learning Objective`（包含主目录归属与 `assesses` 多对多关联） | 强一致 |

```python
class CurriculumSliceQuery(BaseModel):
    subject: str
    release_version: str | None = None  # 默认使用该学科最新已发布版本
    grade: int | None = None            # 1..12；无 edition 时按 grade_start/grade_end 过滤
    cumulative: bool = False            # True 时返回截至 grade 的累计范围（grade_start <= grade）
    edition: str | None = None          # 如 "renjiao" / "beishida"
    term: Literal["fall", "spring"] | None = None
```

**版本兼容规则**：下游持久化记录时必须同时保存 `node_key` 与当时的 `curriculum_version`；查询已废弃节点时默认附带 `redirect_keys` 重定向信息，确保跨学年历史数据仍可读、可统计。

---

## 六、Infrastructure Mapping

### 6.1 Ports and Adapters

| Port owned by Domain/Application | Concrete adapter | Protocol / dependency | Configuration / secret boundary | Resilience / fallback |
|---|---|---|---|---|
| `CurriculumReleaseRepository` | SQLAlchemy / PostgreSQL adapter | PostgreSQL 16 | Git 仓库静态课标文件经发布 CLI 导入，无外部密钥 | 本地事务原子提交；校验失败整批回滚 |
| `CurriculumQueryPort` | SQLAlchemy 只读查询 + 进程内版本号缓存 | PostgreSQL 16（含 `WITH RECURSIVE` DAG 查询） | 只读公共数据，按 `release_version` 失效缓存 | 节点数千级规模，单次递归查询毫秒级；无需独立图数据库 |

### 6.2 持久化映射、安全与可观测性

- **持久化表映射**（与 §3.4 模型 1:1 对应，目标共 4 张表，待迁移落地后物理 Schema 同步至 [design-server.md](design-server.md)）：
  - `curriculum_releases`（PK: `release_version, subject`）
  - `curriculum_nodes`（PK: `release_version, node_key`；含 `level`、`primary_parent_key`、`grade_start`、`grade_end`、`status`、`aliases`、`standard_ref`、`assessment_rubric`、`redirect_keys`）
  - `curriculum_relations`（PK: `release_version, source_key, target_key, relation_type`；含 `strength`、`reason`）
  - `curriculum_mappings`（PK: `id`，索引 `(release_version, edition, grade, term, unit_code)` → `node_key`）
  - 本域无跨表外键指向其他域；所有历史版本快照物理共存、不可覆盖。
- **异步投递**：课标发布为低频同步命令，第一阶段不引入 Outbox 异步总线；版本更新后由受控维护脚本按需触发历史证据重映射检查。
- **安全与数据治理**：本域全部为公开教学标准与教研知识，不含任何 PII 或未成年人个人数据；写入口仅限内部教研发布权限，全系统业务模块只读。
- **可观测性**：记录 `curriculum.release.published`、`curriculum.alias.unmapped_rate`（未命中标准节点的比例，用于持续反哺图谱补齐与别名优化）。

---

## 七、分阶段建设策略与验收场景

### 7.1 分阶段建设原则（避免大而全空转）

1. **P0（验证闭环）**：以 2022 版数学课标为依据，先精修**初中数学 1 个完整单元（如「二次函数」及其直接先修链，约 30～50 个 Learning Objective）**，配齐 `hard/soft` 先修边、常见误区与课标依据，跑通 `ProblemSolving` 映射 → `Memory` 状态更新 → 诊断假设验证全链路；
2. **P1（核心学科主干）**：扩展至初中/高中数学主干（300～500 个核心 LO），同步验证人教版与北师大版映射；
3. **P2（多学科扩展）**：按真实用户频次依次扩充物理、化学、英语、语文等学科主干，参考开源结构化课标数据（如 `china-skill-taxonomy`）经教研审核后版本化入库。

### 7.2 验收场景

```gherkin
Given 教研提交了一份包含先修环路（A -> B -> A）的数学课标发布包
When 调用 PublishCurriculumRelease
Then 系统在领域校验阶段拒绝整批发布并返回环路路径
And 线上已有版本的只读查询不受影响

Given 旧版本 math-2026.1 的学习目标 math.quadratic.vertex_and_min 在 math-2027.1 中被拆分为两个独立目标
When 发布新版本 math-2027.1 将旧节点置为 deprecated 并配置 redirect_keys
Then math-2026.1 的原节点定义与教材映射仍完整保留，可通过 GetNode(old_key, release_version="math-2026.1") 还原
And 下游不会直接把旧掌握状态复制继承给两个新目标，而是按历史证据重新归因

Given 一位未绑定任何学生的教师在工作台按“人教版九年级上·二次函数”备课
When ArtifactWorkspace 调用 CurriculumQueryPort.get_curriculum_slice
Then 无需访问 Memory 域即可获得该单元全部标准 Learning Objective 与达标要求
```
