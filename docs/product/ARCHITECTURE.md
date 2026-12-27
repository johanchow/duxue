# 读学系统 — 产品架构（Product Architecture）

## 核心价值主张

**让孩子更独立地学习，让家长更放心地放手，让老师更轻松地教。**

> 版本 v5.2（2026-12-15） | 本文档是读学系统的**产品架构主文档**，涵盖：产品愿景与四大目标、统一教育通用 Agent 双端范式、可度量核心交付物、弱约束高可靠原则、核心角色、核心概念与系统抽象图（§三）、模块地图（§四）以及各能力规格文档路由（§五 → `prd-*.md` / `domain-*.md`）。
>
> **重大架构演进声明**：旧版 `Planning`（线上计划、任务池与排期确认）与 `Reflection`（Ward 每日结构化自述复盘）已正式退场；系统全面收敛为**「L0 桌面静默观察底座 + 双端统一教育通用 Agent（Role Policy 差异化） + 晚间客观闭环交付」**。

---

## 一、产品愿景、核心交付与设计原则

读学是一款面向 K–12 的**教育通用 Agent**。学生可以从一句好奇、一次观察或一个困难开始，借助 AI 理解、探索和表达。家长可以减少反复陪读与检查，在需要时找到合适的支持方式。教师可以把更多时间用在教学判断和与学生互动上。

### 产品边界

用户说出想达成的目标，或直接带来材料。Agent 结合上下文和角色权限决定如何帮助，随反馈调整做法。用户可以改变方向、跳过步骤，或在得到一句有用的解释后结束。

**具体场景用于检验能力，不能限定 Agent 能做什么。** 题目、试卷等只在相应教学内容和专业工具中出现，不设为通用工作台的顶层业务实体、必经入口或固定流程。跨场景延续工作时，保留用户指向的材料、版本与具体内容，遵守授权、作业保护和事实核验要求。

### 1.1 四大产品目标

| 目标 | 当前问题假设 | 系统的应对方式 | 衡量方式（方向性指标） |
| :--- | :--- | :--- | :--- |
| **G1. 提升专注力与消灭“垃圾时间”** | 孩子在纸质作业场景下大量时间耗散在“启动拖延、换书发呆、遇难题死磕”三大黑洞，且易在电子设备前分心 | 侧后方 45° 稀疏视觉静默感知桌面物理状态 + 卡壳超时温和递梯子 + 可选主动专注挑战（Sprint）+ 专注态软守护 | 有效动笔时长占书桌驻留时长比例（净效率比）提升；同量作业耗时压缩 |
| **G2. 帮助学生理解、独立思考与主动探索** | 学生有时说不清哪里不懂，也可能带着自己的猜想想试一试 | 从学生已有的理解出发，按需提问、换讲法、演示、共同创作或引导验证，给学生留下自己思考的空间 | 在有证据的样本中，学生能否用自己的话解释、迁移应用或提出并验证新猜想；是否主动继续探索 |
| **G3. 减轻家长陪学负担** | 家长花费大量时间陪坐、讲解、核对，仍难判断何时需要帮助 | 及时支持孩子，向家长说明观察到的进展和未知之处，按需提供具体的陪学建议 | 家长净节省时间（含查阅与复核）、判断孩子需要何种帮助的准确性 |
| **G4. 提升教师教学效率** | 教师需要针对不同学生设计活动、调整讲法、准备材料并回应学习反馈 | Agent 围绕教学目标协助构思、查证、制作、试讲和修订，教师决定取舍 | 完成同等质量教学任务的总工时（含核对与返工）、课堂实际采用情况、个别反馈质量 |

### K–12 答疑覆盖与难度目标

答疑与教研能力面向 K–12，覆盖学前启蒙、小学、初中和高中学习场景，目标从基础概念与日常练习延伸到高考级多学科综合题（含图表与材料理解、多小问综合题与多步推导）。Ward 端在各难度执行相同的答案保护与防代写规则；Guardian / Coach 端可在教育通用 Agent 工作台直接获取核验结论、批改诊断、动态交互课件与经自验的变式练习题，详见 [教育通用 Agent PRD](prd-edu-agent.md) 与 [首页 PRD](prd-user.md#72-成人教育-agent-工作台与体验)。能力实现和评测方法见 [解题领域设计](../technical/domain-problem-solving.md) 与 [答疑离线评测设计](../technical/eval-offline.md)。

### 1.2 核心可度量交付物（商业化价值锚点）

以用户能否完成真实任务衡量交付。用户诉求、交付方式、九类典型教育需求与通用能力验证方法见[教育任务交付与学习体验体系](prd-artifacts.md)。下列编号是价值目标，不是文件类型或已实测的成效。

1. **【P0-1 面向家长】减少陪坐和逐题复查的《伴学闭环实况单》**
   - 无需家长盯梢或随时讲题，每晚准时交付：有证据的学习活动、卡点解决记录与主动保存的作品。
2. **【P0-2 面向孩子】独立学习、理解与探索**
   - 孩子可以带着困惑、猜想或创意开始，尝试用自己的话解释、通过观察验证、动手创作。遇到作业困难时获得恰当提示，能继续就回到纸面。
3. **【P0-3 面向家庭】可追溯孩子实际推理的《独立解题凭证》**
   - 区分 AI 提示与孩子实际完成的步骤，按[首页 PRD §7.1](prd-user.md#71-孩子首页晚间客观汇总报告直接呈现)呈现证据，不用一次作答推断长期掌握。
4. **【P0-4 面向教师、伴学师与家长】教育通用 Agent 生产力工作台**
   - 教师可以从教学目标、课堂困惑或现有材料开始，与 Agent 一起设计活动、推敲讲法、制作和改用资源。家长可按需讨论如何支持孩子，伴学师可在授权范围内协调多人辅导。使用孩子学情须显式授权且只读。

### 1.3 核心设计信念

1. **零前置负担，强可靠交付（Zero-Input Baseline）**：
   - 彻底取消线上建 Plan、任务打卡与强制课后复盘自述。哪怕家长没空导作业、孩子坐下直接写纸质本、写完合书走人，系统依然靠“L0 桌面静默感知 + 按需答疑”交付晚间报告；仅在答疑有可核验证据时附解题凭证。
2. **统一通用 Agent 内核，角色策略严守边界**：
   - 双端共用一套 Goal-Driven 教育通用 Agent 与多形态可修订产物工作区（`EduArtifact`）；差异由代码级 **Role Policy** 强制约束（成人开放批改/直答/备课出题；学生死守答案保护、作业防代写与专注态软边界）。
3. **验证优先与核验诚实（Verification-First）**：
   - 涉及客观计算、批改对错、新题生成，强制调用确定性算子与多路核验；手写模糊或低置信度时如实标明「待人工复核」，绝不伪装确定性结论。
4. **AI 不是电子监工，时长与事实严格分口径**：
   - 严禁向家长提供实时监控视频流或向孩子弹出分心呵斥；本期不核算作业与探索分钟数；自由创作仅沉淀为 `Interest Signal`，不混入客观学科掌握度画像。

---

## 二、目标用户群体、核心角色与端侧分工

### 2.1 三类核心目标用户

1. **学生（Ward）**：从自己的问题和兴趣出发，按需获得启发、讲解、演示和创作支持。
2. **家长（Guardian）**：快速了解孩子的学习情况，按需获得讲解、沟通和陪学建议，减少重复检查。
3. **教师与伴学师（Teacher / Coach）**：围绕教学目标设计、实施和调整教学，独立使用工作台无需绑定学生或摄像头。多人晚托另行试点。

### 2.2 核心角色与端侧分工

| 角色 / 端 | 说明 |
| :--- | :--- |
| **ward（学生）** | 通过 `duxue-app` 学生角色交互：安静首页 + 可选主动专注挑战（Sprint）+ 教育通用 Agent（作业启发答疑 + 自由画图/故事/探索与「我的作品」）。 |
| **guardian（家长/监护人）** | 通过 `duxue-app` 家长角色交互：查收晚间汇总报告（分口径实况单、解题凭证与创作足迹）；按需使用成人教育通用 Agent。 |
| **teacher / coach（教师与伴学师）** | 在成人工作台讨论教学思路、准备与使用材料，结合反馈调整教学。关联学生时只读已获授权的学情。桌面工作台采用 Guardian 身份，见[工作台 PRD](prd-edu-agent.md#guardian-web-教师工作台)。 |
| **读学Eye** | 标准网络摄像头 + 共享本地采集网关（侧后方 45° 稀疏采图、持久队列补传直传 OSS），物理独立于交互设备。 |

---

## 三、教育通用 Agent 的核心概念

**对话与产物同等重要。** 用户可以在对话中逐渐想清楚自己要什么，也可以打开已有作品继续修改。Agent 可以用一句话帮助用户，也可以与用户共同创造能反复使用的成果。

### 教育通用 Agent 系统抽象图

[![用户通过对话获得帮助，Agent 按需引用材料、调用能力、创造产物，产物可以再次作为材料使用](edu-agent-map.png)](edu-agent-map.html)

[打开交互图](edu-agent-map.html) · [图源](edu-agent-map.json)

中间的实线表示一次对话就能完成的帮助。上方展示材料如何转化为产物、产物如何再次被引用。下方展示可调用的能力，以及学习证据如何支持长期理解。策略约束整个过程，包括材料读取、工具调用、记忆使用和最终交付。

| 层次 | 概念 | 产品职责 |
| :--- | :--- | :--- |
| 用户与交互 | 用户 User | 明确在帮助谁，区分当前身份、关系与授权范围。 |
| 用户与交互 | 对话 Conversation | 承载表达、追问、反馈及相关上下文。目标可以在交流中形成、改变或结束。 |
| 智能核心 | 教育通用智能体 EduAgent | 理解需要，选择和执行合适的行动，检查结果，按反馈调整或停止。 |
| 智能核心 | 技能与工具 Skills / Tools | 提供可组合的专业能力，如查证、核验、绘图、演示和导出。 |
| 智能核心 | 策略 Policy | 规定权限、安全、隐私和教育边界。角色策略（RolePolicy）落实不同用户的权限与保护要求。 |
| 内容与创造 | 材料 Material | 本次工作引用的内容，包括用户上传、外部参考资料、已有产物的指定版本或片段。 |
| 内容与创造 | 产物 Artifact | 用户可独立使用、保存、修订和复用的成果。现有产物工作区以 `EduArtifact` 承载。 |
| 学习与理解 | 证据 Evidence | 记录实际发生的行为及依据，区分 AI 提供的帮助、用户的尝试与观察到的结果。 |
| 学习与理解 | 记忆 Memory | 从符合条件的证据中形成可更新的长期理解，按授权使用，区分兴趣和学业表现。 |
| 价值呈现 | 交付 Delivery | 用户如何获得并使用帮助，例如听到提示、参与活动、投屏、拿到 PDF 或查看可信反馈。 |

**建模边界**。这十个概念描述产品职责。用户的目标（Goal）由 Agent 结合对话和上下文理解，无需独立创建、跟踪或关闭。交付不另设统一的 Deliverable 实体。题目、试卷、绘本等具体内容也无需成为全局业务对象。

**对话之外的交付**。读学 Eye 可独立提供观察证据。家长可以直接查看[晚间报告](prd-user.md#71-孩子首页晚间客观汇总报告直接呈现)，无需先发起对话或等待证据进入[长期记忆](prd-memory.md)。报告依据可追溯的事实生成，可编辑的沟通稿不能改写原始记录。

---

## 四、产品能力模块划分与架构图

### 4.1 按角色与层级划分的模块清单

| 模块 | 归属 | 层级 | 说明 | 对应文档 |
| :--- | :--- | :--- | :--- | :--- |
| **桌面稀疏抓拍与离线补传** | 读学Eye | **L0 零操作底座** | 稀疏采图直传 OSS + 网关持久队列 + 健康状态 | [`prd-supervise.md`](prd-supervise.md) / [`design-gateway.md`](../technical/design-gateway.md) |
| **双端统一教育通用 Agent 与产物工作区** | Guardian / Coach / Ward | **核心智能层** | Goal-Driven 编排 + Role Policy + 批改/动态课件/备课出题/自由创作 + 局部修订与资产库 | [`prd-edu-agent.md`](prd-edu-agent.md) / [`topic-edu-agent.md`](../technical/domain-conversation.md) |
| **作业启发答疑与答案保护** | Ward（强护栏 Skill） | **L1 核心红线** | 答案保护状态机 + 独立泄露裁判 + 主动配图/发音 + 对话内微验证《独立解题凭证》 | [`prd-edu-agent.md §4.2`](prd-edu-agent.md#42-作业启发答疑红线与教学方法论) / [`domain-tutoring.md`](../technical/domain-tutoring.md) |
| **主动专注挑战（Sprint）** | Ward | **轻量可选** | 口述只读确认、明确开启倒计时、触发专注态软守护；到时不等于作业完成 | [`prd-schedule.md`](prd-schedule.md) / [`domain-study.md`](../technical/domain-study.md) |
| **晚间客观汇总报告、解题凭证与创作足迹** | Guardian / Coach | **L0/L1 必达交付** | 客观学习活动 + 独立解题凭证 + 好奇心与创作足迹（产品口径收口于首页 PRD） | [`prd-user.md §7.1`](prd-user.md#71-孩子首页晚间客观汇总报告直接呈现) / [`domain-evaluation.md`](../technical/domain-evaluation.md) |
| **身份认证、家庭共管与设备绑定** | 共同能力 | **基础设施** | Guardian 邮箱验证码登录、共管邀请、Ward 绑定码、读学Eye 绑定 | [`prd-user.md`](prd-user.md) / [`design-app.md`](../technical/design-app.md) |
| **公共 K–12 课标与知识图谱** | 全系统共享 | **基础设施** | 国家课标学科/概念/学习目标、先修依赖与教材映射，支撑备课、解题对齐与学情诊断 | [`domain-curriculum.md`](../technical/domain-curriculum.md) |
| **孩子理解引擎（记忆与学情诊断）** | 系统纯后端 | **基础设施** | 四域严格隔离（学业/行为/兴趣/偏好）、客观轨迹与覆盖率、教学 Playbook；成人端显式受权只读，严禁隐式写回 | [`prd-memory.md`](prd-memory.md) / [`domain-memory.md`](../technical/domain-memory.md) |

### 4.2 产品与领域架构图

```mermaid
graph TB
    subgraph CLIENTS["客户端层（物理职责分离）"]
        CAM["读学Eye<br/>（标准摄像头 + 共享采集网关）"]
        APPW["duxue-app · 学生端（Ward）<br/>（安静首页 + 可选 Sprint + 启发学习/自由创作）"]
        APPG["duxue-app · 家长/伴学师端（Guardian / Coach）<br/>（晚间分口径实况/凭证/足迹 + 教育通用 Agent 工作台）"]
    end

    subgraph AGENT["统一教育通用 Agent & 产物工作区"]
        ORCH["EduAgentOrchestrator + RolePolicy<br/>（Goal-Driven Loop · Skills/Tools · 安全与诚信 Gates）"]
        AW["ArtifactWorkspace<br/>（动态课件 · 批改单 · 教案变式卷 · 绘本画作 · 版本/Undo/保存）"]
        PS["ProblemSolving<br/>（多路求解 · 确定性符号/理化核验内核）"]
        TUT["Tutoring（强护栏 Skill）<br/>（作业答案保护 · 独立泄露裁判 · 微验证凭证）"]
    end

    subgraph BASE["L0 感知、轻量专注与晚间客观交付"]
        SUP["Behavior Analysis（桌面物理状态机）"]
        STUDY["Study（可选 Sprint 专注挑战 / HelpOffer）"]
        EVAL["Evaluation（晚间分口径实况单 · 解题凭证 · 创作足迹）"]
        MEM["Memory（客观事实账本 · 学情轨迹 · 兴趣与教学 Playbook）"]
    end

    CAM -->|15s/帧直传 OSS| SUP
    APPW & APPG -->|语音 / 文字 / 多图| ORCH
    ORCH -->|作业启发委派| TUT
    ORCH -->|生成 / 修订 / 保存产物| AW
    ORCH -->|求解 / 批改 / 出题自验| PS
    TUT -->|RequestSolve / GetDossier| PS
    ORCH -.->|只读专注态| STUDY
    ORCH -.->|成人显式受权只读| MEM & EVAL

    SUP -->|客观行为证据| EVAL & MEM
    TUT -->|教学事实 & 独立解题凭证| EVAL & MEM
    AW -->|Ward 创作足迹 & 兴趣信号| EVAL & MEM
    EVAL -->|晚间必达交付| APPG
```

---

## 五、能力规格路由（PRD & Domain Index）

| 能力域 | 产品规格（PRD） | 领域技术契约（事实源） | 当前状态与演进说明 |
| :--- | :--- | :--- | :--- |
| **教育通用 Agent 与产物工作区** | [`prd-edu-agent.md`](prd-edu-agent.md) | [`domain-conversation.md`](../technical/domain-conversation.md)<br/>[`domain-artifact-workspace.md`](../technical/domain-artifact-workspace.md) | **目标演进设计已确认**；导师动态课件 P0-1 与主动保存基线已合入 `main`，后续平滑泛化为 `EduArtifact` 与双端通用 Agent |
| **教育任务交付与学习体验体系** | [`prd-artifacts.md`](prd-artifacts.md) | [`domain-artifact-workspace.md`](../technical/domain-artifact-workspace.md)<br/>[`topic-mathstage-interactive.md`](../technical/topic-mathstage-interactive.md) | 以任务完成条件选择交付方式；4 类资源与 9 种 Block 为基线，场景目标与试点验证另列 |
| **用户、身份与双端首页** | [`prd-user.md`](prd-user.md) | [`design-app.md`](../technical/design-app.md) | **身份、共管、安静首页与 Sprint 已落地**；将随 Phase 1/2/3 移除旧作业菜单并升级工作台与「我的资源库/作品」 |
| **作业启发答疑与答案保护** | [`prd-edu-agent.md §4.2`](prd-edu-agent.md#42-作业启发答疑红线与教学方法论) | [`domain-tutoring.md`](../technical/domain-tutoring.md)<br/>[`domain-problem-solving.md`](../technical/domain-problem-solving.md)<br/>[`eval-offline.md`](../technical/eval-offline.md) | **主链路已落地**，原 `prd-companion.md` 核心方法论已并入 `prd-edu-agent.md §4.2`，作为 Ward 作业强护栏 Skill 保留复用 |
| **主动专注挑战（Sprint）** | [`prd-schedule.md`](prd-schedule.md) | [`domain-study.md`](../technical/domain-study.md) | **原 `Planning` 线上计划与任务池已退场**；仅保留轻量主动 Sprint 与 `HelpOffer` |
| **学习观察与行为采集** | [`prd-supervise.md`](prd-supervise.md) | [`design-gateway.md`](../technical/design-gateway.md)<br/>[`domain-behavior.md`](../technical/domain-behavior.md) | Go 采集网关主链路已实现，现场长测待完成；云端增量观察按目标设计演进 |
| **晚间客观汇总报告** | [`prd-user.md §7.1`](prd-user.md#71-孩子首页晚间客观汇总报告直接呈现) | [`domain-evaluation.md`](../technical/domain-evaluation.md) | **原 Ward `Reflection` 每日自述与独立 `prd-evaluate.md` 已移除**；聚焦分口径汇总实况单、独立解题凭证与新增创作足迹 |
| **公共 K–12 课标与知识图谱** | 见各教学/记忆 PRD | [`domain-curriculum.md`](../technical/domain-curriculum.md) | **目标设计已确认**；独立支撑域，首期试点初中数学单单元学习目标与先修闭环 |
| **孩子理解与记忆系统** | [`prd-memory.md`](prd-memory.md) | [`domain-memory.md`](../technical/domain-memory.md) | **初代底座与口语偏好已落地**；目标升级为双通道账本、学习目标状态历史、Knowledge Wiki 与显式覆盖率诊断 |

---

## 六、非目标与范围边界

- **线上计划管理与形式化打卡（已退场）**：不再提供作业任务池、排期确认、估时纠偏、每日结构化自述问卷或任务结束拍照打卡。
- **实时视频监控与实时分心呵斥**：不向家长提供实时摄像头画面，不在孩子学习界面弹出实时分心红字警告或扣分声音。
- **Ward 端直接搜题、整页批改与作文代写**：Ward 端严守作业答案保护与防代写红线；整页批改、直接核验结论与变式出题仅限成人 Role Policy。
- **成人行为隐式污染孩子记忆**：成人使用教育通用 Agent 批改、备课或试探提问，即使关联了孩子学情上下文，也绝不自动写入该生的客观 `Memory` 或 `TutoringSession`。
- **家庭关系/情绪临床诊断与说教**：系统聚焦客观伴学事实、教育生产力与安全创作探索，不承担心理诊断或家长说教。
