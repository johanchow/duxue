# 读学系统 — 项目导航（AGENTS.md）

> AI 阅读本文档可快速定位各端架构、技术决策和关键文档，无需遍历全仓库。

---

## 一、项目目标与设计原则

读学系统是一款面向 K–12 的通用教育 AI 伴学与教学工作台（批改、启发式答疑、自学讲解、找题、备课与互动课件）。答疑难度目标达到高考级综合题，覆盖范围与验收目标见[产品架构](docs/product/ARCHITECTURE.md#k12-答疑覆盖与难度目标)。（注：原摄像头观察与 `duxue-gateway/` 采集网关方向已退役下线。）产品和技术方案遵循以下三个原则。

### 用户简单

- 家长、教师与学生无需任何技术背景，打开 App 或 Web 即可直接使用启发答疑、作业批改与互动课件
- 所有分析与教学配置有合理默认值，不配置也能正常工作

### 方案简单

- 每一层只做一件事：服务端负责领域编排与 AI 推理、Web 负责教师工作台、App 负责学生与家长端体验
- 不引入过度设计：无微服务拆分、无复杂消息总线、无第三方 Auth 服务
- 技术选型优先选生态成熟、文档完整的主流方案，降低维护成本

### 智能自动化

- CI/CD 全自动构建、测试、发布，代码合并后自动推测试版
- 可观测性完整覆盖各端，问题定位不依赖人工排查

---

## 二、系统组成与目录结构

```
duxue/                          # 项目根目录
├── docs/                       # 全系统级文档
├── duxue-app/                  # 读学App：学生与家长端（Flutter）
│   └── docs/
├── duxue-web/                  # Guardian 教师工作台（Next.js）
├── duxue-admin/                # Admin Web：Agent 配置与发布管理台（Next.js）
└── duxue-server/               # 服务端：FastAPI + Celery + OSS
    └── docs/
```

| 端 | 目录 | 角色 | 技术栈 |
|----|------|------|--------|
| 读学App | `duxue-app/` | 学生与家长端 | Flutter · Riverpod · fl_chart |
| Guardian Web | `duxue-web/` | 教师备课、批改与授课 | Next.js · React · TypeScript |
| Admin Web | `duxue-admin/` | Agent 配置、模型槽位与发布管理 | Next.js · TypeScript |
| Server | `duxue-server/` | REST API · AI 推理编排 · 数据存储 | FastAPI · PostgreSQL · Celery · OSS |

---

## 三、关键文档索引

### 产品与系统全局

| 文档 | 路径 | 内容摘要 |
|------|------|---------|
| 产品架构（模块地图 + 领域路由） | [`docs/product/ARCHITECTURE.md`](docs/product/ARCHITECTURE.md) | 四大核心目标（G1专注/G2独立思考与探索/G3解放家长/G4赋能教师）、L0 静默感知 + 双端统一教育通用 Agent + 晚间客观汇总交付（`planning`/`reflection` 已退场） |
| 用户、首页与晚间汇总报告 PRD | [`docs/product/prd-user.md`](docs/product/prd-user.md) | 角色选择、登录、共管绑定、Ward 安静首页+统一 Agent+可选 Sprint、成人端晚间分口径汇总报告（含解题凭证与创作足迹）与教育 Agent 工作台 |
| 主动专注挑战（Sprint）PRD | [`docs/product/prd-schedule.md`](docs/product/prd-schedule.md) | 原线上计划与任务池已退场；保留 Ward 端自愿开启的轻量限时专注挑战（Sprint）及与专注态软边界的联动 |
| 教育通用 Agent PRD | [`docs/product/prd-edu-agent.md`](docs/product/prd-edu-agent.md) | 双端统一教育通用 Agent + Role Policy（教师/伴学师/家长批改·课件·备课自验出题 + 学生作业启发方法论与自由画图故事探索） |
| 教育任务交付与学习体验体系 PRD | [`docs/product/prd-artifacts.md`](docs/product/prd-artifacts.md) | 用户诉求、交付方式、九类典型教育需求与未预设场景验证；资源基线、使用状态和积木演进 |
| 学习观察与行为采集 PRD | [`docs/product/prd-supervise.md`](docs/product/prd-supervise.md) | L0 零操作感知底座、标准摄像头与共享网关、稀疏帧直传 OSS、持久队列补传、健康心跳与 45° 机位隐私防护 |
| 孩子理解引擎与记忆系统 PRD | [`docs/product/prd-memory.md`](docs/product/prd-memory.md) | 纯后端智能底座、只收客观事实与独立兴趣信号、时间衰减演进、成人工作台显式受权只读边界 |
| 用户核心价值与故事 | [`docs/product/user-story.md`](docs/product/user-story.md) | 四类角色（学生/家长/教师/伴学师）JTBD 与核心旅程 |
| 摄像设备接入与操作手册 | [`docs/camera-setup-guide.md`](docs/camera-setup-guide.md) | 标准摄像头采购、机位指引、家庭单机实验步骤与验收 |
| 全系统技术架构概览 | [`docs/technical/ARCHITECTURE.md`](docs/technical/ARCHITECTURE.md) | 四端分工、领域模型（限界上下文）、会话即时分析管线、Guardian-Ward 绑定与权限模型 |
| 前端统一架构设计（Web & App） | [`docs/technical/ARCHITECTURE-frontend.md`](docs/technical/ARCHITECTURE-frontend.md) | L0–L4 五层前端分层（共享渲染契约、`api/`、`stores/`+`hooks/`、`ui/`+`renderers/`、`features/`+`pages/`）、单向依赖铁律与新增渲染能力 SOP |
| 可观测性方案 | [`docs/observability.md`](docs/observability.md) | 三端日志/链路/指标统一方案，Grafana + Loki + Tempo |

### Guardian Web

教师工作台的启动、会话部署与浏览器验收见 [Web README](duxue-web/README.md)。

### 服务端（duxue-server）

在 `duxue-server/` 内开工先读 [`duxue-server/AGENTS.md`](duxue-server/AGENTS.md)：流程与可编辑配置以 [Agent 设计](docs/technical/design-agent.md) 为准，并标明代码契约、领域设计和验收各自的归属。

| 文档 | 路径 | 内容摘要 |
|------|------|---------|
| 服务端 Agent 导航 | [`duxue-server/AGENTS.md`](duxue-server/AGENTS.md) | 服务端改动该读哪份设计、配置与代码的边界、测试和联调验收 |
| Agent 运行时与配置设计 | [`docs/technical/design-agent.md`](docs/technical/design-agent.md) | 统一主循环、Git `SKILL.md`、`@tool` 单源声明、2 个代码定义专业流程、显式业务审核、预算控制与本地调试；Admin 负责模型槽位与可调策略 |
| 服务端详细设计 (No-Tenant) | [`docs/technical/design-server.md`](docs/technical/design-server.md) | 分层实现、无租户模型与直连绑定、数据库 ER 图、会话即时分析与伴学记忆引擎 |
| 学习执行 Domain 设计 | [`docs/technical/domain-study.md`](docs/technical/domain-study.md) | StudySession 计时与完成、Sprint 主动专注挑战、`GetWardFocusState` 与 `HelpOffer` |
| 辅导答疑 Domain 设计 | [`docs/technical/domain-tutoring.md`](docs/technical/domain-tutoring.md) | Ward 作业强护栏：答案状态红线、TutoringTurnLoop、发音 act、表达与结构化 `visual` 配图、联网检索及解题凭证 |
| Conversation 与通用 Agent 编排设计 | [`docs/technical/domain-conversation.md`](docs/technical/domain-conversation.md) | `1:N` 多对话 `ConversationThread`、`EduAgentOrchestrator`、代码级 `RolePolicy`、Skills/Tools 四层归属与受权只读学情 |
| ArtifactWorkspace Domain 设计 | [`docs/technical/domain-artifact-workspace.md`](docs/technical/domain-artifact-workspace.md) | `EduArtifact` 多形态可修订产物（泛化既有 `MentorCourseware` 基线）、不可变版本链、核验诚实红线、保存与 `MathStage` 隔离渲染 |
| MathStage 全学科交互引擎专题 | [`docs/technical/topic-mathstage-interactive.md`](docs/technical/topic-mathstage-interactive.md) | ①层单一标准 Web 主路径（原生 SVG/Canvas 2D + HTML 控件 + Pointer Events + 按需离线扩展库）、11 类标准交互枚举与 Playwright 原生交互烟测 |
| 答疑离线评测设计 | [`docs/technical/eval-offline.md`](docs/technical/eval-offline.md) | 冒烟式离线评测、与生产同源的重放判分、数据集构造与复核、三级指标与不确定性、variant 与发布阈值 |
| Memory 质量保证与评测设计 | [`docs/technical/eval-memory.md`](docs/technical/eval-memory.md) | 五层自动化 QA（L1 不变量/属性/并发、L2 上游提取、L3 渐进式翻页、L4 四组对照盲评、L5 时间切分回测）、Virtual Ward 与发布门禁 |
| 评估与复盘 Domain 设计 | [`docs/technical/domain-evaluation.md`](docs/technical/domain-evaluation.md) | 即时自评、证据版本化复盘、报告与行动采纳 |
| 公共课标与知识图谱 Domain 设计 | [`docs/technical/domain-curriculum.md`](docs/technical/domain-curriculum.md) | 公共 K–12 课标 `Subject → Concept → Learning Objective`、先修 DAG、教材映射与版本演进（独立 Supporting Domain） |
| 孩子理解与记忆 Domain 设计 | [`docs/technical/domain-memory.md`](docs/technical/domain-memory.md) | L1 双通道事实账本、L2 目标状态与演化历史、L3 Knowledge Wiki 读模型、L4 导航查询与诊断假设、受权只读与被遗忘权 |
| VLM 分析指南 | [`duxue-server/docs/qwen3vl-student-behavior-guide.md`](duxue-server/docs/qwen3vl-student-behavior-guide.md) | Qwen3-VL 行为分析 Prompt 设计与字段定义 |

### 读学Eye（标准摄像头 + 采集网关）

| 文档 | 路径 | 内容摘要 |
|------|------|---------|
| 采集网关技术架构 | [`docs/technical/design-gateway.md`](docs/technical/design-gateway.md) | 标准摄像头接入、共享网关、OSS 直传、持久队列与实验验收；网关已实现，待家庭现场验收 |

### 读学App（duxue-app）

| 文档 | 路径 | 内容摘要 |
|------|------|---------|
| App 端详细技术设计 (v3.2) | [`docs/technical/design-app.md`](docs/technical/design-app.md) | Flutter 技术栈、单 App 双角色 3 Tab 隔离、Ward 安静首页与 Sprint、ASR/流式朗读、`ChatMarkdownBody`/`VisualBlock` 实现、Dio 并发刷新与 Riverpod 状态图谱 |
| CI/CD 方案 | [`duxue-app/docs/ci_cd.md`](duxue-app/docs/ci_cd.md) | Codemagic 双端流水线、iOS/Android 证书管理、TestFlight 与 Google Play 自动发布、接入准备步骤 |

---

## 四、开发规范
> 每个 AI 会话开工前必读的最高约定。本文只放**铁律**与**导航**。

## 铁律（不可违反）

1. **先读后写**：动手前先读 [`.agent/notes/00-index.md`](.agent/notes/00-index.md) 里对应的领域笔记；进行中的验收清单在 `.agent/specs/`。设计全文以 `docs/` 为准，笔记不复述。
2. **测试是退出条件**：改行为必带测试；测试全绿才算完，不许自评「我觉得做完了」。
   服务端持久化变更还须按 [数据库与联调验收](duxue-server/README.md#数据库与联调验收) 检查 `.env` 对应的 PostgreSQL 业务库；SQLite 或一次性 PostgreSQL 测试通过不能作为该库已迁移的证据。
3. **单一事实源**：一类知识只在唯一归属处写一份，别处只**链接**、不 copy。
4. **收工必沉淀**：loop 结束前把决策 / 坑记进 `.agent/notes/`，否则不算收工。
5. **commit 前必 review**：`git diff` 确认设计合理、无调试残留、无遗漏文件；文档与代码同一 commit，**不许 commit 后补文档**。
6. **环境不绕过**：版本 / 包管理器以本仓库约定为准（如 `.nvmrc` / `pnpm` / `npm`），严禁绕过引擎严格模式的直调。
7. **语义不靠正则**：不要靠关键词列表、数字检测或正则表达式去检查语义化内容（如答案泄露、意图理解、未知量文本描述），不可靠且极易误杀正常表达；正则与结构化校验只用于确定性的语法/协议格式，开放语义一律交由模型或独立 Judge 裁决。
8. **测试期只维护当前契约**：接口、配置、消息和数据库结构可同步升级，不为旧版本增加别名、双读双写或静默降级。上线前重新评估旧客户端兼容需求。上线后仍允许计划内短暂停机，按[部署规范](docs/deployment.md)执行单版本发布。破坏性变更不等于授权删除数据；不可逆操作须事先确认。
9. **绝不空手且必须有下一步**：不接受任何功能在超时、异常或降级路径下，向用户返回看不懂、不知道如何进行下一步、又没有任何实质交付的内容（严禁仅回复“请稍后再试”“处理失败”等无指引空话）。凡已有部分核验或生成成果的必须优先保留并部分交付；耗时长任务必须平滑转异步并提供可见进度；确因外部或物理条件（如照片模糊、信息缺失）无法交付时，必须用直白语言说明原因并给出明确可执行的下一步动作（如局部重拍哪几题、补充什么条件或指定具体题号）。

## 导航（去哪读 / 去哪写）

| 我想… | 看 / 写这里 |
|-------|------------|
| 开新 feature | `/feature-spec` skill（或读 `.agent/loops/feature.md`） |
| 修 bug | `.agent/loops/bugfix.md` |
| 记决策 / 踩坑 | 追加到 `.agent/notes/` 里对应领域文件（见 `00-index.md`），不新建编号笔记 |

## 干活的标准流程

- **新 feature（单文件 + 2 卡点）→ `/feature-spec`**：验收标准 + 实现计划 + 完成度清单，计划确认、验收两次人工卡点。详见 `.agent/loops/feature.md`。
- **修 bug → `.agent/loops/bugfix.md`**：先写复现测试（红）→ 最小修复（绿），记坑。

## 多 spec 管理

- 进行中：`.agent/specs/<slug>.md`（验收 + 计划 + 清单）。新建：`bash .agent/scripts/new-spec.sh <slug>`。
- 收工：`status: done` 后把仍有效的决策并入 `.agent/notes/`，再跑 `archive-spec.sh` 删除 spec。不保留 `done/` 全文，历史在 git。
