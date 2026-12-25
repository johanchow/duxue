# Agent 与 Workflow 配置设计

> 统一运行时正在实施。目标架构与逐项迁移清单见[重构方案](proposal-edu-agent-runtime.md)，配置入口见[目录说明](../../duxue-server/agent_specs/README.md)。[静态导出](agent-flow-current.md)保留迁移前的结构供对照。
> 服务端锁定 Schema、角色授权、强制门禁与专业流程拓扑。Git 管理 Skill 指引。Admin 管理模型槽位的参数、Prompt、允许的工具绑定和受限预算。
> 关联：[项目 DDD 约定](../../.cursor/skills/domain-driven-design/SKILL.md) · [教育通用 Agent 架构](domain-conversation.md) · [Companion 编排](domain-conversation.md) · [当前模型组件注册表](../../duxue-server/app/infrastructure/ai/components.py)

## 配置铁律

**Admin 数据库是 Workflow、Agent、Gate 和 Tool 可编辑配置的唯一事实源。** Prompt、模型参数和受限工具绑定都在当前工作草稿 `agent_drafts.bundle` 中修改。发布时固化为 `agent_releases.bundle`，各环境通过 `agent_environments.release_id` 选择生效版本。包内的 `workflows/<id>.json`、`agents/<id>.json` 等名称是逻辑路径。

- **改配置**：从 Admin 读取当前草稿和 revision，基于该版本保存增量，再从 Admin 回读并核对变更。修改本地 JSON 不能交付流程或 Agent 配置。
- **本地联调、隔离调试与本地离线评测**：一律直接通过 Admin 内部接口读取配置（`working-draft` 或 `release`）。本机联调自动轮询测试工作草稿；本地离线评测在启动时一次性从 Admin 拉取所选渠道（`--config-channel working-draft|release`）并冻结到当次评测进程，不再依赖本地 `--config-snapshot` JSON 文件作为输入源。验收时将实际加载的 draft/release ID、revision 和摘要与 Admin 回读结果对齐。
- **本地快照**　单元测试、离线复现和单组件调试可以显式指定 Admin 导出的快照。加载前验证完整性与摘要，不能直接修改文件充当发布配置。生产和日常联调不从仓库夹具自动回退。
- **运行缓存与代码契约**：发布服务可使用自动生成的已验证发布缓存（`AGENT_CONFIG_CACHE`），该文件为运行派生物，不作为编辑入口。代码维护的 Schema 和处理器契约另见[服务端目录说明](../../duxue-server/agent_specs/README.md#代码保留的内容)。
- **Prompt 通用性原则**：Agent 与 Gate 的 Prompt 尽量编写通用规则与方法边界，严禁为修补个别评测用例或线上单题而添加具体题目、具体字词或单题特例；遇到局部失误时，应先抽象为跨题型/跨学科的通用原则，再用离线评测验证泛化效果。

## 一、目标与边界

**业务代码决定执行顺序，每轮固定一个配置快照。** [专业流程定义](../../duxue-server/app/agent_specs/professional.py)生成解题和互动课件两张只读图。编译时对照入口、节点、条件边和强制门禁，拓扑冲突直接拒绝。两个入口分别见 [pipeline.py](../../duxue-server/app/application/tools/workflows/problem_solving/pipeline.py) 和 [mathstage_workflow.py](../../duxue-server/app/application/tools/workflows/courseware/mathstage_workflow.py)。其他业务按应用代码调用，快照暂时仍携带原有分组、门禁绑定和调试元数据。判断一次请求实际执行了哪些步骤，请查看该次 Trace。

### 同步答疑的维护入口

| 要检查的问题 | 代码和配置 |
| --- | --- |
| 哪一层启动主循环 | [TurnRunner](../../duxue-server/app/application/agent_entry/turn_runner.py)统一装配主循环、角色上下文和原图。学生由 [ward_turn.py](../../duxue-server/app/application/agent_entry/ward_turn.py) 处理读工具与受保护交接，成人由 [adult_turn.py](../../duxue-server/app/application/agent_entry/adult_turn.py) 决定下一项技能。已确定的单个写入由 `execute_skill_command` 校验后执行一次 |
| 在哪里查学生交付和成人产物 | [ward_routing.py](../../duxue-server/app/application/agent_entry/ward_routing.py) 解析学生上下文与教学策略。[ward_delivery.py](../../duxue-server/app/application/agent_entry/ward_delivery.py) 在会话版本确认后选择直答、教学或创作。[turn_artifacts.py](../../duxue-server/app/application/services/workspace/turn_artifacts.py) 保存成人本轮产物、片段、待处理批改及失败信息 |
| 主模型为什么选了某条路径 | 从 `edu.main-agent` 的 action、teaching_policy、problem_complexity 和当前会话保护状态开始。查看 [学生入口](../../duxue-server/app/application/agent_entry/companion_coordinator.py) 和 [角色约束](../../duxue-server/app/application/agent_entry/role_policy.py)。缺失教学授权按作业保护处理 |
| 哪些工具能并发 | [原生参数契约](../../duxue-server/app/infrastructure/ai/native_tools.py)和[只读执行器](../../duxue-server/app/agent_runtime/read_batch.py)。单批最多 4 个区域和 20 个表达式，执行前逐项检查权限。当前原生调用适用于支持该协议的模型入口 |
| 为什么部分题没有结论 | [编号算术页](../../duxue-server/app/application/services/tutoring/worksheet_delivery.py)只汇总已复算且通过原图审核的结论。未核对与补拍分开，审核未知时禁止展示未经批准的题项。连续编号的混合页通过 check_written_page 提交可见作答和初判，算术项复算，其余题项保留核对依据供视觉审核。单题、多页歧义和受保护追问仍走教学能力 |
| 单题辅导还剩多少时间 | [学生交付](../../duxue-server/app/application/agent_entry/ward_delivery.py)给同步辅导最多 60 秒模型时间，且不超过请求开始后第 85 秒和更早的外层截止时间。前置耗时 5、24、36 秒时依次可用约 60、60、49 秒。模型槽位可以设置更短超时。25 秒仅作常规整页性能验证目标 |
| 新辅导功能加在哪里 | 新场景从 Skill 和主循环接入，具体操作放在 `application/tools/`，审核放在 `application/gates/`。现有 [tutor_loop.py](../../duxue-server/app/application/services/tutoring/tutor_loop.py) 与 [tutoring_workflow.py](../../duxue-server/app/application/services/tutoring/tutoring_workflow.py) 只维护既有行为、修复安全与可靠性问题、拆出可独立验证的职责。每次替换需回放对应单题、发音、配图、追问和拒答样本 |
| 审核慢在哪一层 | 直接文本回复用 `tutoring.text-review`，禁用 Thinking，模型超时可配 1–4 秒，应用层最多 4 秒。单张编号页用 `tutoring.leak-judge` 的 `worksheet_rows` 核实原图，关闭 Thinking，最多 16 秒，单次审核。主循环工作预算 20 秒，单图预留 16 秒，其他预留 5 秒，均服从更早的上级截止时间。存储与传输另计 |
| 如何避免整页重跑 | `check_written_arithmetic` 和 `check_written_page` 提交后只核验原图证据。分区重号可按阅读顺序编号。审核返回图片是否匹配和明确获准的行号列表。只交付列表内有作答且本地判定明确的题项，行号重复或越界时整份裁决无效。全局冲突、超时或未知裁决不交付结论。代码仅输出经验证的整数、固定标签和提示。任何开放文本仍须独立审核。上一条助手消息的已核验计数可由 `recall_worksheet_review` 复述，不携带答案 |
| 哪些流程归配置管理 | [两个专业流程](../../duxue-server/app/agent_specs/professional.py)随代码生成，发布时逐项比对拓扑。其他 17 组的[内部绑定](../../duxue-server/app/agent_specs/operation_bindings.py)由编译器提供，禁止在新草稿中再次添加同名图。升级遇到自定义旧图时停止，先人工核对差异 |
| 如何调整解题策略 | 在 Admin 的 `tutoring-blueprint` 详情选择编辑解题策略，保存到当前草稿。`policies/solve-tiers.json` 的[字段与范围](../../duxue-server/app/agent_specs/solve_policy.py)按版本校验。前台秒数限制单次调用，求解秒数在同一分支内包括重试，二者均受上级截止时间约束。调低推理强度不会关闭异步派发或双路核验。T1 可禁止备用求解。各槽位模型和 Prompt 在对应组件编辑 |
| 检索与发音如何授权 | `web_search` 仅在本轮允许检索时声明，学生须携带教学策略，作业和发音重新进入对应受保护路径。`pronounce` 仅在明确授权的发音请求中声明，返回教学卡后走候选校验、原文核对与投影。两者都禁止与其他调用混批 |
| 异步解题如何恢复 | [派发逻辑](../../duxue-server/app/application/commands/solve_dispatch.py)用现有 Outbox 与档案同事务写入。Celery Beat 每 5 秒向 solving 队列投递一次扫描，Worker 每次锁定一个可领取任务，运行租约 6 分钟，硬超时 330 秒，最多领取 3 次。题面版本变化后丢弃旧任务。图片只记录受权对象键。同步对话不产生逐题事件 |
| 课件发布中断如何处理 | [课件仓储](../../duxue-server/app/infrastructure/persistence/pg_courseware.py)将创建或修订与派发记录一起提交。[Worker](../../duxue-server/app/workers/courseware_tasks.py)按当前草稿或修订槽判断任务是否有效。租约 7 分钟，硬超时 360 秒，最多执行 3 次。进程在发布后、确认前退出时，下一次读取已发布版本并跳过重复生产 |

**多页批改恢复**　成人工作台在同一会话直接上传 3–8 张图片，单独新建批改报告时使用[批改任务](../../duxue-server/app/application/commands/grading_jobs.py)。初始回复和 Outbox 同事务提交。材料引用、修改既有产物、跨技能组合和少于 3 页的请求沿用同步处理。Web 轮询原消息，按 `grading_status` 展示等待、进度、就绪或失败。重复 command 返回同一消息当前状态。

Beat 每 5 秒扫描一次，每次领取一页，租约 6 分钟，Worker 硬超时 300 秒。模型调用前释放事务。写入前核对任务领取次数、会话所有者、历史代次和消息归属。每页结果与可见进度同事务保存，末页连同报告和原消息一次提交。图片不可读或模型异常优先重试，第三次仍缺少来源或模型网关不可用时标注人工复核。持续进程崩溃、无法提交或跨配置摘要时停止并提示重新提交。清空、删除会话或丢失租约的执行者不能发布。终态清除任务明细。

**测试环境升级**　从 Admin 导出基线，使用 [upgrade_edu_runtime](../../duxue-server/scripts/upgrade_edu_runtime.py) 生成升级包，经 Admin 的 `config:import-upgrade` 写入对应 revision 的草稿。重新导出核对完整 bundle 和摘要，再用 `AGENT_PREFLIGHT_REQUIRE_LIVE=1 python -m app.agent_specs preflight` 检查实际加载结果。草稿验证与发布分开进行。新旧 Skill、Tool 和审核槽位契约不同，回滚要同步还原代码与配置。解题 Worker 和 Beat 需同步升级，切换前先处理完已有队列中的旧签名任务。

**整页核验发布检查**　编译时从 [RowApproval](../../duxue-server/app/agent_specs/worksheet_review.py) 提取必填字段，核对 `worksheet_rows` 片段声明的 `image_matches` 与 `approved_rows`。模型上下文直接注入这份 Schema，普通文本 Judge 保持原协议。发布校验同时检查整页核对与互动课件的工具绑定和 MathStage 契约漂移。零漂移不能证明完整快照通过编译。

在服务端执行 `python -m app.agent_specs preflight` 实时读取目标 Admin，核对输出的渠道、版本和摘要。测试工作草稿与目标环境的发布版本分别验证。可加 `--probe-worksheet`，用一张合成英语作业图调用真实 Judge 一次，验证原图、逐行批准、固定反馈与交付计数。该选项会产生模型费用，常规预检不调用模型。若失败，先核对模型输出、超时和提示片段，禁止将未获批准的结果作为正确答案交付。运行实例在故障时仍可使用上次验证通过的缓存。

设计与验收遵循以下优先级：

1. **准确性。** 答疑既要数学结论正确，也要符合本轮教学授权。用同一组代表性题目对比正确率、错误确认和答案泄露，覆盖简单题、综合题与修复重试。确定性计算使用工具和结构化证据，开放语义由模型或独立 Judge 判断。
2. **可迭代交付原则（Draft-First, Honest-Labeling）。** 除代码锁定的 `protected` 内容安全与 Ward 答案保护红线外，系统禁止因质量审核挑刺、单次工具报错、步数触顶或裁判超时（`unknown`）而丢弃已生成的有效中间产物。一切非红线瑕疵均应以诚实的状态标签与结构化审校说明交付给用户，作为下一轮对话修订的起点；步数或调用预算耗尽时执行一次保底收敛步，汇报已完成部分与卡点。
3. **可靠性。** 必经审核、失败策略与重试预算随快照校验。遇到超时、无效候选或未知裁决，按对应 Gate 的 `safety_class` 与 `on_error` / `on_deny` 策略执行反馈改写、带警示交付、降级或拦截。Trace 记录快照版本、节点、尝试和裁决，使失败可定位、可重放。
4. **响应速度。** 在相同质量与可靠性要求下，优先消除无效等待和重复模型调用。候选生成先于依赖它的审核；互不依赖的审核可按 JSON 声明的分支并行，汇合后按明确优先级裁决。对照同题集与相近负载下的端到端 P50、P95、模型调用次数和重试率。父节点耗时包含子步骤，并行分支耗时有重叠，端到端时延应按实际经过时间统计。

Admin 维护模型槽位、Prompt 和受限策略，发布时生成可校验、可回滚的快照。Git 持有主循环、专业流程、Skill 正文、工具输入与处理器。发布机制见[配置管理台设计](design-admin.md#四加载固定快照与恢复)。

### 独立调试与慢请求定位

在 `duxue-server/` 中单独执行一个目标。计算和裁图默认只读取代码契约与本地输入，无需 `.env`、Admin、数据库或模型凭证。计算使用本机隔离子进程。模型与审核可以显式使用本地导出的快照，仍需服务端环境配置和供应商凭证，会真实调用模型并产生费用。请使用合成样本。

```bash
printf '%s' '{"args":{"op":"evaluate","expression":"6 * 7"}}' >/tmp/duxue-math.json
.venv/bin/python -m app.agent_specs.debug_unit tool math.compute /tmp/duxue-math.json

printf '%s' '{"question":"顶真有什么作用？","answer":"顶真让前后两句衔接得更紧密。"}' >/tmp/duxue-text.json
.venv/bin/python -m app.agent_specs.debug_unit gate delivery.student_text /tmp/duxue-text.json \
  --snapshot tests/fixtures/mathstage-admin.json
```

第二条命令用仓库中的已导出测试快照演示固定版本复现。核对其他版本时替换为对应的只读导出文件。指定 `--snapshot` 时校验失败立即停止，绝不切换数据源。组件与审核省略该参数时使用本机测试 Admin 的工作草稿，要求 `AGENT_CONFIG_CHANNEL=working-draft`。工具省略该参数时直接使用代码声明，若要复核快照收紧的限制，可同样指定快照。该入口禁止执行写命令和联网工具，不开放给业务请求。

[调试入口](../../duxue-server/app/agent_specs/debug_unit.py)还支持 `component <组件 ID> <文件>`。文件的 `user` 传入静态组件的用户消息或动态模板的渲染参数。组件测试验证单次模型调用，业务裁决用 `gate` 测试。整页用 `gate delivery.worksheet`，输入为 `question`、图片 data URL `image` 和符合 [页契约](../../duxue-server/app/agent_specs/worksheet_review.py)的 `page`。裁图用 `tool image.inspect_crop`，提供 `image` 与 `args.box`。只读调试不解析 OSS 路径。调整模型或 Thinking 后，使用同一份输入分别对比两个导出快照或不同草稿版本，核对来源、实际模型、Thinking、超时、耗时和结束原因。

慢请求直接查看 Langfuse 的 Trace 时间线。先找最长的串行等待，再展开并行分支，避免把重叠时间相加。

| 观察项 | 能判断什么 |
| --- | --- |
| `agent.policy` | 主循环路由与命令约束。允许发起命令不能证明课件沙箱通过 |
| `agent.tool` | 具体工具、耗时、状态和错误码。多项独立读依然使用 `call_tool`，经 `execute_many` 逐项授权，写命令只能单独执行 |
| `agent.check` | 按 `metadata.step` 区分单项检查和实际交付。直答看 `delivery.student_text`，整页看 `delivery.worksheet` 的裁决、原因及核验数，复杂辅导看 `tutoring.exit_gate`。子检查 `leaks=false` 不能替代最终裁决 |
| 子级 generation | 在模型调用处记录实际组件、供应商、模型来源、Thinking、输出上限和本次超时。结合耗时、finish reason 与推理用量区分模型等待、预算耗尽和重复调用 |

## 二、概念与责任

| 概念 | 定义 | 引用关系与边界 |
| --- | --- | --- |
| Workflow | 显式专业流程，含条件边、重试上限与出口 | 仅解题核验和互动课件通过通用图执行器运行，其他业务用应用层代码组织 |
| Agent | 承担一个明确任务、遵守类型化输入输出契约的可调用单元 | 由模型或固定代码实现；模型 Agent 声明可用 Tool，Prompt 属于使用它的 Agent |
| Gate | 决定候选能否继续、重试、降级或退出的裁决点 | 由固定代码或独立模型 Judge 实现；多个 Gate 的顺序和条件由 Workflow 编排 |
| Tool | 模型 Agent 或 Judge Gate 在受限执行期间可调用的能力 | 定义名称、用途和参数契约；执行函数、数据授权与副作用边界由代码持有 |
| 代码步骤 | Workflow 内的确定性处理，如准备草稿、写入已确认结果 | 若不独立承担任务，不称为 Agent；只在有复用或管理需求时再抽成独立定义 |

“Agent”按职责划分，不按是否调用模型划分。纯固定代码单元若对外承担完整任务并遵守 Agent 契约，放在 `agents/` 且声明 `implementation: "code"`；单纯的通过/拒绝检查放在 `gates/`。模型 Judge 若负责裁决，也放在 `gates/`，模型与 Prompt 随 Gate 定义。这样不会把答疑泄露 Judge 重复登记为一个 Agent 和一个 Gate。

### 2.1 运行架构：引擎 · 图纸 · 业务积木

服务端按下列职责划分，目录见[服务端设计](design-server.md#一系统分层架构与目录结构)。

- **`agent_runtime/`** 持有通用循环、Tool 和 Skill 注册、并发读工具、预算与门禁。配置编译和专业图执行器位于 `agent_specs/`。
- **Admin 配置** 维护可编辑策略并展示代码导出的流程，发布快照不携带可执行代码。
- **`application/agent_entry/`（驾驶舱 · 总控台）**：负责对话接入、FocusGuard、代码锁定的 `RolePolicy` 裁剪、装配本轮允许的 Skills/Tools/Gates 交给 `agent_runtime/loop.py`，以及结果落库与 SSE 推送。
- **`application/tools/`** 将代码处理器与当前快照里的声明绑定。原子工具在 `atomic/`，解题与课件在 `workflows/`。两个目录共用 ToolExecutor 的授权与契约校验。
- **`application/services/` 与 `application/gates/`** 分别承载应用服务与业务审核。服务可复用专业流程函数，角色授权后的工具集合决定模型可以直接调用哪些操作。
- **`contexts/*/domain/`（纯业务领域 · 零 AI 依赖）**：持有业务聚合根、不变量与领域值对象（如 `ArtifactWorkspace` 的 `DeliveryGrade` / `ReviewWarningCode` / `ProductionFailureReason`、`Tutoring` 的 `TutorPermit`），不感知模型、Prompt 或运行原语。

```mermaid
flowchart TD
    User["用户对话 (Teacher / Guardian / Ward)"] --> Entry

    subgraph L2_Entry["application/agent_entry/ (驾驶舱 · 总控台)"]
        Entry["Coordinator: 鉴权 / FocusGuard / RolePolicy 裁剪 / 落库与 SSE"]
    end

    subgraph L1_Runtime["agent_runtime/ (纯引擎 · 零业务逻辑)"]
        Loop["loop.py: 动态 Agent Loop (错误回流 + 保底收敛)"]
        Gates["gates.py · 路由和命令策略检查"]
        Graph["agent_specs/runtime.py · 专业流程执行器"]
        Prim["primitives.py: AgentResult / ToolResult / GateVerdict"]
    end

    subgraph Config["运行配置与能力声明"]
        Spec["Admin 模型、Prompt 与策略"]
        Git["application/skills 与 application/tools 下的 Git 契约"]
        Registry["application/tools/registry.py · 本轮注册表"]
        Spec & Git --> Registry
    end

    subgraph L2_Cap["application/tools/ (工具实现)"]
        Tools["原子工具 atomic/"]
        WfNodes["专业流程 workflows/ (课件与解题)"]
    end

    subgraph L3_Domain["contexts/*/domain/ (纯业务领域 · 零 AI 依赖)"]
        Domain["Domain 聚合根 & 值对象 (DeliveryGrade / ReviewWarningCode / TutorPermit)"]
    end

    Entry -->|"注入角色裁剪后的 Skills/Tools/Gates"| Loop
    Registry -.->|"按本轮权限绑定"| Loop
    Loop -->|"call_tool"| Exec["agent_runtime/registry.py · ToolExecutor"]
    Exec -->|"原子工具，部分读取可并行"| Tools
    Exec -->|"专业工具"| WfNodes
    WfNodes -->|"绑定处理器和已校验拓扑"| Graph
    Loop --> Gates
    Entry --> Review["按交付路径审核 · application/gates/ 与 services/tutoring/"]
    WfNodes --> Verify["专业流程内部核验 · 解题共识或课件沙箱"]
    Tools -->|"经 commands/ 写业务事实"| Domain
    WfNodes -->|"经 commands/ 写业务事实"| Domain
```

## 三、目录和命名规范

```text
duxue-server/agent_specs/
├── contracts.json         # 不含可编辑值的代码契约与权限上限
├── schemas/               # 统一执行结果协议
└── README.md              # 校验、生成图和发布操作
```

目录表达对象类别，文件名使用稳定的业务 ID（例如 `agents/planning.task-intake.json`）；发布文件显式声明 `id`、`kind`，Agent、Gate、Tool 再按各自契约声明输入与结果 Schema。Workflow 用 ID 引用对象，引用必须在启动时解析且唯一。重命名 ID 属于兼容性变更，必须迁移引用和历史观测映射；修改运行配置后由Admin生成完整包digest与不可变R发布记录；不维护组件v号。生产目录不含Agent业务默认值；发布包中的agents/gates/tools/workflows是逻辑路径，并非仓库中的第二份可编辑配置。专业流程节点与边由代码定义并导出到 Admin 快照；Python维护受支持处理器、条件、必经审核与预算上限，编译时校验并在每轮固定同一流程目录。管理台暂不提供流程编辑。单测历史夹具不作为运行或Admin初始化来源。密钥、环境端点与儿童数据不进入配置。

Prompt 默认**内嵌在使用它的 Agent 或模型 Gate JSON**，不设必需的 `prompts/` 目录。主模型与备用模型可在同一任务单元内共用 Prompt；只有出现真实的跨单元复用，才引入可引用的共享模板，避免正文复制。

组件可带可选的`display_name`、`description`展示元数据；动态Tool原有`description`仍是必填。模型参数/Prompt等可调字段与代码保护字段按[管理台设计](design-admin.md)分开管理，完整发布产物优先，不再只覆盖Tutoring。

## 四、配置契约

本节描述 Admin 完整快照的配置契约。Workflow 节点与边的字段以服务端 [NodeSpec 和 EdgeSpec](../../duxue-server/app/agent_specs/catalog.py) 为准。所有文件禁止未知字段；`id` 在全目录唯一，组件不声明手工`version`，`kind` 必须与所在目录一致。输入使用 `input_schema`，Agent/Tool 结果使用 `output_schema`，Gate 裁决使用 `verdict_schema`；这些字段采用受限 JSON Schema（顶层 `object`，明确 `required` 与 `additionalProperties: false`）。运行时先按 JSON Schema 校验，再调用该 ID 在代码注册表中绑定的 Python 契约校验器；两者都必须通过，缺失 Python 契约时启动失败。测试用同一批合法/非法样本检查两层契约的结果一致，防止手工维护的 Schema 漂移。领域对象与业务不变量仍由代码持有。

### 4.1 Workflow 契约

Workflow 文件的 `kind` 固定为 `workflow`。运行与观测区分五类执行单元：Agent、Gate、Action、Workflow、Tool。其中前四类可以出现在 `nodes[].kind`：

| 节点类型 | JSON 绑定 | 用途 |
| --- | --- | --- |
| `agent` | `ref` → Agent | 执行一个有输入输出契约的任务，实现为 `llm` 或 `code` |
| `gate` | `ref` → Gate | 对候选作出裁决，实现为 `judge` 或 `code` |
| `action` | `handler_id` → 注册处理器 | 在流程内执行固定代码 |
| `workflow` | `ref` → 同一快照的 Workflow | 调用子流程，结果返回调用方 |

Tool 由模型 Agent 或 Judge 在各自的工具权限和预算内调用。节点绑定使用 `ref` 或 `handler_id` 二者之一。可选的 `parent` 描述归属；执行顺序看控制边，跨流程调用看 Workflow 节点的 `ref`。例如，答疑的 `tutoring.exit_gate` 是组织候选审核的 Action，其内部调用节点 `tutoring.review_candidate` 引用同名审核子流程；子流程的 `END` 将裁决交回调用方。

`edges[]` 声明 `from`、`to` 和可选 `condition_id`；条件 ID 由受控代码计算，不能写表达式。通用执行器读取节点和边、维护状态与重试预算，调用代码注册的处理器和条件函数，并按条件选择下一节点；JSON 不包含任意表达式。多个 Gate 各占一个 Workflow 节点，由边声明先后、条件分支和出口，不在 Gate 内嵌套子 Gate。`entry` 与所有出口必须可达；`required_gates[]` 的每项声明 Gate ID 和适用条件 `when`（代码注册的条件 ID），启动时与代码安全基线核对，运行时只在条件成立的路径上强制执行。

独立 API 和单次 Agent 调用直接绑定组件。只有解题核验和互动课件进入专业流程执行器。

[受保护单题](../../duxue-server/app/application/services/tutoring/tutor_loop.py)在一次答疑内共享 [代码上限](../../duxue-server/app/agent_specs/operation_bindings.py)。首次生成、格式修复、润色、审核后重试及备用模型合计至多调用模型 4 次。模型提出的工具请求至多执行 3 次，包括未知工具，不含预加载 SVG 规范。到达工具上限后返回 `budget_exhausted` 观察结果。模型额度耗尽后只可交付已通过独立核验的内容。审核本身单独限时，调用次数与模型输出 Token 上限分别计算。

例如两个 Gate 的连线在 Workflow 中这样表达（JSON 节选，省略入口和其他节点；`END` 的成功或拒绝状态由已执行 Gate 的裁决确定）：

```json
{
  "nodes": [
    {"id": "authority", "kind": "gate", "ref": "tutoring.authority"},
    {"id": "text_leak", "kind": "gate", "ref": "tutoring.text-leak"}
  ],
  "edges": [
    {"from": "authority", "to": "text_leak", "condition_id": "allow_and_requires_leak_check"},
    {"from": "authority", "to": "END", "condition_id": "allow_and_no_leak_check"},
    {"from": "text_leak", "to": "END", "condition_id": "allow"},
    {"from": "text_leak", "to": "END", "condition_id": "deny"},
    {"from": "authority", "to": "END", "condition_id": "deny"}
  ],
  "required_gates": [
    {"ref": "tutoring.authority", "when": "has_candidate"},
    {"ref": "tutoring.text-leak", "when": "authorized_candidate_requires_leak_check"}
  ]
}
```

### 4.2 Agent 契约

Agent 文件的 `kind` 固定为 `agent`。每个 Agent 均声明 `id`、`implementation`、`input_schema`、`output_schema` 和闭集 `error_codes`。`llm` Agent 必须声明 `tools`（Tool ID 数组，可为 `[]`）；`code` Agent 不声明 `tools`。循环次数 `limits` 由 Workflow 持有，见 4.1。Agent 返回统一的 `status`（`ok`、`needs_input`、`failed`）、经 `output_schema` 验证的 `data`，以及失败时的受控 `error_code`；Workflow 只接收验证后的结果。

`ok` 表示 `data` 已通过校验；`needs_input` 表示还缺用户输入，`data` 只包含由输出 Schema 允许的追问信息；`failed` 必须有 `error_code`，不可携带未经校验的模型候选。错误码为 Agent 定义中的闭集枚举，不能把提供商异常原文直接返回给 Workflow 或用户。

统一结果由 `schemas/agent-result.json` 与 Python `AgentResult` 双层校验，封套由运行适配器生成，模型仍输出原有候选协议。既有领域 Port 通过解包适配保持原返回值及异常。代码 Agent 返回合法 `WorkflowOutcome` 时，领域的失败状态仍属于已验证的业务数据；只有 Agent 执行本身失败才属于封套的 `failed`，两者不相互替代。

| `implementation` | 何时使用 | 必填字段 | 禁止字段 |
| --- | --- | --- | --- |
| `llm` | 任务由模型生成候选，通用 Gateway 完成调用 | `models`、`prompt`、`context_builder_id`、`tools`（可为 `[]`） | `handler_id` |
| `code` | 固定代码独立完成任务并返回 Agent 契约 | `handler_id` | `models`、`prompt`、`context_builder_id`、`tools` |

`models` 是非空数组，**数组顺序就是模型尝试顺序**：首次从下标 0 开始，只有 Workflow 的已声明重试/切换条件成立时才推进到下一项，不跳过或重排。数组顺序不表示每次请求都要尝试全部模型；同一模型的结构修复次数也由 Workflow 的预算与条件边控制。每次尝试记录模型下标、结果和切换原因，候选都经过相同的 Python 契约与必经 Gate。每项模型声明 `name`、`temperature`、`max_output_tokens`、`timeout_ms`，以及统一的 `thinking_effort=off|low|medium|high`（默认 off）。Agent、Judge、主备模型均使用这一字段；供应商参数仅由统一适配模块生成。历史不可变发布仍兼容旧 `enable_thinking` / `thinking_budget` / Guardian T1 参数，新字段不能与旧字段混用。启用推理时通过流式请求分离并丢弃 `reasoning_content` 原文，仅记录 token 与参数，均受代码安全上限约束；备用模型沿用同一 Agent 的 Prompt 与输出契约。`handler_id` 只是白名单键，不是模块路径。`code` Agent 可以通过受权 Command 完成业务操作，但不能绕过领域规则直接修改 Aggregate。

对话路由使用 `thinking_effort=off|low|medium|high`，兼容旧 `thinking=off|default`。统一适配在 [thinking_policy.py](../../duxue-server/app/infrastructure/ai/thinking_policy.py)：DeepSeek 的 low/medium 映射为 API low、high 映射 high，不发送该型号不支持的 thinking_budget；Qwen 的 low/medium/high 分别映射 1024/2560/8192 token 预算。文字和配图 leak-judge 当前配置为 off。Tutoring 的 high 请求进入异步 blueprint 求解，首轮同步回复最多 medium，repair/response 最多 low，保留 off；思考强度不授予答案确认权限。内部 `_thinking_effort` 等字段只控制运行，不进入模型 context。实际参数、token 与耗时仍须在 trace 核对，档位不是整轮时间硬上限。

`tutoring.leak-judge` 可单独配置 `worksheet_thinking_effort`。在 Admin 的“模型与预算”选择图片逐项核验思考强度，未设置时继承当前模型配置。该值只作用于图片证据审核和对应的反馈审核。直接文本和编号整页快路径使用[独立预算](#同步答疑的维护入口)，两条快路径均关闭 Thinking。可选的 `worksheet_evidence` 片段独立承担证据阶段的提示，正文审核仍使用原答案保护提示。两者共用审核模型，拒绝与重试边界见[逐题核验](domain-tutoring.md#连续图片与逐题核验)。

`context_builder_id` 对 `llm` Agent **必填**。它是代码注册表中的稳定 ID，指定本次模型调用如何从已授权的输入构造上下文：选取近期对话、筛选 profile/memory、确定图片范围并执行预算与脱敏。运行时先按 ID 调用构造器，再将其类型化结果交给 Prompt 渲染。可复用同一个构造器 ID，但只有在输入范围和授权策略确实相同时才共享；公共的 Thread 窗口选择逻辑可由多个构造器复用，不代表每个模型收到同一包数据。省略或引用未知 ID 在启动时失败；配置不能凭 ID 扩大授权范围。

| 目标注册 ID 示例 | 构造的上下文 |
| --- | --- |
| `companion.intent_context` | 本轮输入与近期 Thread 原句窗口；不因路由需要而自动加入 profile/memory |
| `planning.intake.context` | 近期窗口、受权任务、当前草稿与已确认自述，仅用于任务和安排提取 |
| `tutoring.leak_judge_context` | 待审候选、答疑许可和已选定的受权题图；不继承答疑 Agent 的全部上下文 |

例如任务整理 Agent 的动态 Prompt 可以这样声明变量（示意字段，待迁移时由 Schema 固化）：

```json
{
  "id": "planning.task-intake",
  "kind": "agent",
  "implementation": "llm",
  "error_codes": ["invalid_model_candidate", "model_transport_error", "model_provider_disabled", "model_provider_not_configured", "agent_execution_failed"],
  "input_schema": {"type": "object", "properties": {"request": {"type": "object"}}, "required": ["request"], "additionalProperties": false},
  "output_schema": {"type": "object", "properties": {"tasks": {"type": "array"}}, "required": ["tasks"], "additionalProperties": false},
  "models": [{"name": "qwen3.7-plus-2026-05-26", "temperature": 0, "max_output_tokens": 1600, "timeout_ms": 60000}],
  "context_builder_id": "task_intake.authorized_context",
  "prompt": {
    "template": "今天是 {{today}}。可分配的孩子：{{authorized_wards}}。当前候选：{{candidate_tasks}}。对话：{{conversation_history}}。",
    "variables": {
      "today": {"type": "date", "binding": "context.today"},
      "authorized_wards": {"type": "array", "binding": "context.authorized_wards"},
      "candidate_tasks": {"type": "array", "binding": "context.candidate_tasks"},
      "conversation_history": {"type": "array", "binding": "context.conversation_history"}
    }
  },
  "tools": []
}
```

Context Builder 负责**取哪些数据以及能否读取**；`prompt.variables.binding` 只负责**把构造器输出的哪个字段填入哪个占位符**，不得再次查询数据库或执行表达式。变量由该调用的类型化输入契约和构造器输出显式选择，不能从模板文字或数据库字段自动推断。每项还需定义大小上限和序列化方式；启动时校验占位符、变量声明与构造器输出契约一致，调用时校验类型、范围和缺失值。本轮消息若作为独立 user 内容发送，不重复塞进模板变量。当前 `task.intake` 与 `planning.intake` 的动态 `_prompt` 需要按此原则拆分固定话术和数据组装。

### 4.2.1 具名指令片段（已实现）

`prompt.fragments` 是可选的名称到模板映射。每个片段声明 `id`、`template` 和 `variables`，变量沿用 `type` 与 `binding: "context.<变量名>"` 契约；片段名使用小写字母、数字和下划线，Prompt ID 在所有主模板和片段间唯一。旧配置不声明此字段时默认为空。

```json
{
  "fragments": {
    "visual_schema": {
      "id": "tutoring.turn.visual-schema.v1",
      "template": "修正配图，错误原因：{{reason}}。",
      "variables": {"reason": {"type": "string", "binding": "context.reason"}}
    }
  }
}
```

代码通过 `render_fragment(unit_id, name, **context)` 选择并渲染用户侧片段，或通过 `compose_system_prompt(spec_prompt, unit_id, fragment_names)` 将无变量的具名静态场景片段按固定顺序追加到系统提示词末尾（保留主 `prompt.template` 常驻前缀以复用供应商 Prefix Cache），条件与顺序仍由既有代码决定。片段没有 `when`、表达式、数据库访问或自行变更消息角色的能力。变量必须完整且类型一致，使用一次替换；插入的学生原话、错误或草稿不会再次当模板执行。答疑修复、图片核验、数学/视觉场景审校、自述使用规则以及Planning历史窗口指令均归属所属Agent/Gate 的 `prompt.fragments`；授权、截断、修复触发和必经审核仍留在代码。

主模板与片段分别进入版本化Prompt摘要锁。组件的 `definition_digest` 另覆盖完整Agent/Gate定义及其引用的Tool定义（含静态正文），不包含儿童数据。CLI `show` 展开片段和工具内容；模型span导出 `ai.definition_digest` 及Langfuse同名metadata，离线评测输出相应摘要。仅修改片段或Tool时也须提升所属定义版本；主Prompt正文未变时保留其ID，不能仅凭主模板摘要判断完整配置相同。

### 4.3 Gate 契约

Gate 文件的 `kind` 固定为 `gate`。每个 Gate 均声明 `id`、`implementation`、`input_schema`、`verdict_schema`、`safety_class`、`on_deny`（可选，默认 `deny`）和 `on_error`。`judge` Gate 还必须声明 `tools`（Tool ID 数组，可为 `[]`）；`code` Gate 不声明 `tools`。动态 Loop 的 `GateRunner` 与静态图引擎 `graph.py` 必须共用 `agent_runtime/primitives.py` 定义的同一套 `GateVerdict(verdict, reason_code, message)` 与 `GatePolicy(safety_class, on_deny, on_error)`，禁止维护第二套裸 `bool` 门禁协议。

统一裁决值 `verdict` 只允许 `allow`、`deny`、`unknown`；`reason_code` 使用该 Gate 声明的闭集枚举。`unknown` 和执行异常**不能当作 `allow`**，但具体处置必须按 `safety_class` 分级：

| `implementation` | 何时使用 | 必填字段 | 禁止字段 |
| --- | --- | --- | --- |
| `code` | 确定性协议、权限或领域前置检查 | `handler_id` | `models`、`prompt`、`context_builder_id`、`tools` |
| `judge` | 独立模型审查语义化候选 | `models`、`prompt`、`context_builder_id`、`tools`（可为 `[]`） | `handler_id` |

- **`safety_class`（两级硬约束）**：
  - `protected`（硬红线，如内容安全、`tutoring.answer_protection`、`ward.anti_ghostwriting`）：`on_deny` 与 `on_error` 仅允许 `deny` 或 `abort`（不得由配置放宽，代码白名单强制锁定）。在动态 Loop 或 Workflow 内，命中 `deny` 后优先将结构化 `reason_code` 回流给模型做有界改写；改写预算耗尽或发生 `unknown` 时禁止放行原候选。
  - `standard`（软质量门禁，如教学审核 `courseware.review`、创作交付验收、配图校验）：允许配置 `on_deny` / `on_error` 为 `deliver_with_warning` 或 `drop_optional_output`。修复预算耗尽或裁判超时/格式异常（`unknown`）时，**不熔断整条工作流、不丢弃已生成的安全草稿**，而是将 `reason_code` 与审校意见透传给下游，以诚实状态标签交付草稿供用户继续迭代。
- **`on_error` / `on_deny` 闭集**：`deny`、`abort`、`drop_optional_output`、`deliver_with_warning`；每个 Gate 的可用值受代码白名单约束。
- Gate 只完成自己的裁决，不声明子 Gate 或执行顺序。Gate 的必经性属于 Workflow 使用处，由 `required_gates[].when` 与代码安全基线共同约束；条件不成立时允许跳过，条件成立却未经过该 Gate 时执行器必须拒绝结束。

`judge` 的 `models`、`prompt`、`context_builder_id` 与模型 Agent 使用同一字段契约。Judge 的构造器只取本次候选、裁决依据和必要的受权证据；需要原图或限定历史时使用相应的专用构造器，不因 Agent 已看到 profile/memory 就自动继承。即使只需要候选本身，也明确引用一个最小构造器 ID。统一 `verdict_schema` 至少包含 `verdict` 和 `reason_code`，各 Gate 在此基础上收紧原因码。模型返回无法解析时也视为 `unknown`，再按 `on_error` 处理。

例如固定代码的越权检查（示意字段，非已上线 Schema）：

```json
{
  "id": "tutoring.authority",
  "kind": "gate",
  "implementation": "code",
  "handler_id": "tutoring.check_authority",
  "safety_class": "protected",
  "on_error": "deny",
  "input_schema": {"type": "object", "properties": {"candidate": {"type": "object"}, "permit": {"type": "object"}}, "required": ["candidate", "permit"], "additionalProperties": false},
  "verdict_schema": {"type": "object", "properties": {"verdict": {"enum": ["allow", "deny", "unknown"]}, "reason_code": {"enum": ["ok", "no_permit", "invalid_candidate", "check_error"]}}, "required": ["verdict", "reason_code"], "additionalProperties": false}
}
```

答案泄露检查是 `judge` Gate，其模型与 Prompt 放在该 Gate 内，并显式声明 `"tools": []`。答疑出口需要越权、答案泄露等多个 Gate 时，Workflow 分别引用它们并声明条件边；不存在综合型 Gate 定义。

### 4.4 Tool 契约与统一注册（演进升级）

教育主循环的 18 个工具在处理函数上用 [@tool](../../duxue-server/app/agent_runtime/tool_definition.py) 声明。函数的 `args` 注解指向同文件的 `TypedDict`。通过 `Required`、`Literal`、`Annotated` 和 Pydantic `Field` 标注必填项、枚举和范围。Pydantic `TypeAdapter` 导出 JSON Schema，执行器在调用前按该 Schema 验证原始参数，Admin 目录读取同一份结果。输出仍用对象契约，具体领域结果由各处理器负责。

以 [联网检索](../../duxue-server/app/application/tools/atomic/search.py) 为例，修改查询长度只需调整 `SearchQuery`。主模型的检索提案和辅导检索契约也复用该约束。新增工具时在 [handlers()](../../duxue-server/app/application/tools/registry.py) 显式加入处理函数，核对角色权限上限与对应 Skill 绑定。运行时不扫描目录或自动执行脚本。[目录导出](../../duxue-server/app/application/tools/catalog.py)拒绝重复 ID。`tools/<id>.json` 仅是导出时的逻辑键，不需要手写工具 JSON。

工具参数与模型的批量协议可以不同。比如原生 `image_inspect_regions` 接受多个区域，转换为独立的 `image.inspect_crop` 调用。修改模型可见协议时需同步检查 [原生函数适配器](../../duxue-server/app/infrastructure/ai/native_tools.py)。旧辅导内置工具仍遵循各自的快照协议。

- **静态工具**：可额外声明 `static_result` 对象，且必须使用 `handler_id: "tool.static_result"` 和 `access: "read"`（如 `tutoring.widget_guidelines`）。
- **统一注册与执行管道（`ToolRegistry` & `ToolExecutor`）**：
  - [ToolExecutor](../../duxue-server/app/agent_runtime/registry.py) 持有通用执行规则。[工具注册表](../../duxue-server/app/application/tools/registry.py)按本轮快照绑定处理器并校验技能引用。后台按[工具目录](design-admin.md#运行时工具目录)展示实际绑定。
  - **强类型 `ToolResult` 与错误回流契约**：`ToolResult(tool_id, status, data, error_code)` 定义于 `agent_runtime/primitives.py`，其中 `status` 为 `ok | denied | invalid_input | tool_error`，`error_code` 为闭集 `ToolErrorCode`（`tool_not_permitted | role_not_permitted | skill_not_permitted | invalid_tool_input | handler_missing | tool_timeout | tool_capacity_exhausted | tool_unavailable | access_denied | execution_failed | invalid_tool_output`）。**`tool_error` / `invalid_input` / `denied` 一律作为标准观察结果回流给 Loop 下一轮规划，禁止因单次工具错误直接终止整轮对话**；
  - **工具分级暴露（上下文节流）**：区分常驻只读基础工具（`agent.load_skill`、`web.search`、`math.compute` 等）与经 Skill 按需挂载的正交原子能力工具（如图表渲染、生图/改图、TTS 配音、编译导出等），避免长尾工具 Schema 撑爆首轮上下文；新增原子创作或编译能力只需注册 Tool 并挂载到对应 Skill（如长尾创作统一收口于 `edu.creative_studio`），无需按文件后缀穷举新建 Skill；
  - **工具权限与交付审核**　主循环在写命令前和答复前调用 `GateRunner` 检查本轮登记的约束。`ToolExecutor` 逐项执行授权、参数与结果校验、预算控制和错误翻译。实际交付路径显式调用对应审核，专业流程在内部完成必要核验。Skill 声明不授予绕过审核的权限。
  - **两类 Gate 分工**：与“不通过即重试/修复”强耦合的业务 Gate（如 `tutoring.authority` / `tutoring.text-leak` / `tutoring.visual-leak`、课件异构名师审稿 Judge）继续留在各自 Admin Workflow 内部闭环，外层不重复审核；跨场景通用底线 Gate 由 `ToolExecutor` 与 Domain 聚合根兜底，确保任何路径（含 General Mode）都不可绕过。
  - **超时执行语义**：`timeout_ms` 建立本次调用的共享截止时间，内层模型预算只能缩短、不能延长外层预算；模型请求使用剩余时间并禁用 SDK 自动重试。无数据库会话的只读 Handler 在有界线程池中执行，等待超时返回 `tool_error/tool_timeout`，丢弃迟到结果；未退出的调用继续占用容量，容量耗尽返回 `tool_capacity_exhausted`，不无限排队。上下文随调用传递，保留 trace 与预算。
  - **事务与取消边界**：写型 Handler 以及持有 `ToolContext.db` 的只读 Handler 留在调用线程，禁止将共享 Session 放入超时后仍运行的后台任务。它们采用协作式截止时间：模型 I/O 继承剩余预算，Handler 返回前再次检查，超时不交付成功结果且编排停止；新增非模型 I/O 也必须使用剩余预算。执行器不能强杀同步函数，也不承诺回滚 Handler 已提交的写入；已提交操作的重试依赖所属 Domain 的命令幂等回执。
  - **两步渐进收口**：Phase 1 先建统一注册表与执行管道，所有新增 Tool 一律走统一注册，并将现有 `TutorToolbox` 的共享原子工具（`math.compute`、`image.inspect_crop`、`web.search`）抽入统一注册表由 `TutorToolbox` 薄委派；Phase 2 收编旧平行编排器。

### 4.5 Skill 契约与渐进式激活（教育通用 Agent 一等对象）

5 个 Skill 各自维护在 [application/skills](../../duxue-server/app/application/skills/) 下的 `<name>/SKILL.md`。[加载器](../../duxue-server/app/application/skills/catalog.py)读取 YAML 头中的名称、简介和权限上限，将 Markdown 正文注入 `instructions`。改指引需发布代码并重启进程。运行时只读这一份正文，不自动加载旁边的脚本或资料。确定性能力须注册为 Tool。

教育 Skill 和音频 Tool 的完整副本不再是编译前提。快照可按 `skills/<id>.json` 选填角色与工具限制，按 `tools/media.generate_audio.json` 收紧角色或超时。指引、简介、输入 Schema 与处理器来自当前代码。旧副本里的正文和输入 Schema 不参与执行，越权或篡改必经检查仍拒绝。省略限制时使用 Git 基线，不能随意删除已生效的收紧策略。学生独立审核由主模型教学契约决定，音频生成能力由创作模型输出契约决定。复现时同时固定服务端提交和 Admin 版本。

| 字段 | 必填 | 语义与约束 |
| :--- | :--- | :--- |
| `id` / `kind` / `display_name` | 是 | 全局唯一业务 ID（如 `edu.lesson_pack`），`kind` 固定 `"skill"` |
| `description` | 是 | 极简触发说明，供 `EduAgentOrchestrator` 首轮规划做渐进式路由 |
| `allowed_roles` | 是 | 允许角色子集（受代码 `contracts.json` 与 `RolePolicy` 硬上限约束，Admin 只能收紧不能放宽） |
| `tools` | 是 | 激活后动态挂载的 Tool ID 白名单（与 `RolePolicy` 取交集） |
| `required_gates` | 是 | 激活后登记到主循环的策略检查 ID。实际内容审核由交付代码显式调用 |
| `output_artifact_type` | 否 | 期望产出的 `EduArtifact` 类型（`interactive_courseware \| grading_report \| lesson_pack \| creative_work`） |
| `instructions` | 是 | Markdown 教学/执行 SOP 正文：描述步骤方法论、工具配合顺序，以及**关键条件缺失/歧义时先向用户提出 1–2 个简短澄清问题（不盲猜、不强行生成产物）**的规则 |

- **Skill 边界**　Skill 提供场景方法、工具范围和门禁要求。业务用例和两张代码定义的专业流程负责执行。详见[迁移表](proposal-edu-agent-runtime.md#migration)。
- **渐进式加载与契约同源约束**：`instructions` 不由业务 Domain 解析，而是由 Application 层 `EduAgentOrchestrator`（`app/agent_runtime/loop.py`）管理——首轮规划仅注入 `RolePolicy` 与当前端实际可执行集合共同过滤后的极简 Skill 目录（`id + description`），**严禁向 Planner 暴露输出 Schema 不接受或当前端未接入执行分支的 Skill ID**（同源集合与契约守卫详见 [domain-conversation.md](domain-conversation.md)）；当模型调用元工具 `agent.load_skill(skill_id)` 时，确定性注入 `instructions`、挂载 `tools[]` 并登记 `required_gates[]`；模型随后自主决定追问澄清或依次调用具体业务 Tool，进入对应 Domain 的 Command / Workflow。
- **不命中已有 Skill 时的默认对话模式（Default General Mode / L1）与双端统一目标**：
  - `edu.main-agent` 统一承担对话、只读工具规划与技能选择。快照中的 `edu-skill-runner` 保留调试绑定。
  - **双端边界**　学生和成人共用主模型，应用层根据角色、题目状态和证据执行授权。
    1. **代码确定性角色隔离**：服务端根据鉴权身份 `actor_role` 确定性裁决 `effective_policy = step.teaching_policy if actor_role == "ward" else None`；成人角色（`ADULT_ROLES`）无论模型输出什么都绝不进入 Ward 作业保护链路；
    2. **作业保护**　学生问具体习题时，入口直接委派受保护的 Tutoring 用例。整页核对只交付已作答且获准反馈的题项。
    3. **角色限制**　成人可获得完整批改报告和解题结论。学生不可直接调用解题工具、读取他人学情或索取完整改写。
    4. **专注态护栏**：Ward 处于主动 Sprint 时叠加 `study.get_focus_state` / `FocusGuard` 偏题软提醒。
  - 运行时与测试草稿升级见[维护入口](#同步答疑的维护入口)。
  - 默认路径**仅暴露安全只读基础工具 + 元工具**（`agent.load_skill`、`web.search`、`math.compute`，及成人显式绑定 Ward 时的 `ward_context.read_summary`），**严禁在默认路径直接挂接或调用创作类/产物写工具**；非强学科核验的长尾创作与多模态编辑统一经 `agent.load_skill("edu.creative_studio")`（L2）按需解锁正交原子工具，角色权限、教学核验责任与输出形态的正交解耦规则唯一归属 [domain-conversation.md](domain-conversation.md)；
  - 通用内容过滤沿用模型接口的过滤与拒答机制。每个 Ward turn 的第一次意图/规划调用同时判断当前请求和作业保护策略，输入为本轮原话、附件与解释指代所需的历史。先取得结构化决定，再允许文本流出或执行工具；判定缺失时澄清或进入保护路径。每个新 turn 重新判定，包括正在使用某个 Skill 的续聊；新线程首轮同样适用。

- **初始 MVP 最小内置清单（5 Skills / 11 Tools / 4 Gates）**：
  - **5 Skills**：`edu.homework_tutoring`、`edu.worksheet_review`、`edu.interactive_courseware`、`edu.lesson_pack`、`edu.creative_studio`；
  - 工具清单及各角色的上限以[工具注册目录](../../duxue-server/app/application/tools/)和[角色策略](../../duxue-server/app/application/agent_entry/role_policy.py)为准。
  - **4 Gates**：`tutoring.answer_protection`、`ward.anti_ghostwriting`、`artifact.verification_honesty`、`media.script_sandbox_prerun`。

### 4.6 双端能力注册与发布检查（目标设计）

当前 [能力目录](../../duxue-server/app/application/services/workspace/education_workspace.py)供 API、规划和技能调度共用，校验角色、动作契约、工具访问类型和实际处理器。发布包缺少技能必需的写工具时拒绝编译。`MainAgentStep` 当前只提供检索和图片局部查看两种只读参数，专业 Workflow 仍可按授权调用计算工具。

测试环境升级独立交付与学生绘本图片输入时，运行 [upgrade_agent_execution.py](../../duxue-server/scripts/upgrade_agent_execution.py)。脚本从 Admin 读取当前版本，更新逐步规划和逐份验收提示，校验防代写门禁能够接收图片，更新生成器的图片输入声明并核对工作草稿摘要。旧发布包仍可处理纯文字请求。发布前需用实际模型验证图片识别与教学保护。

每个发布版本按角色计算可规划集合，取发布声明、代码授权上限、输出 Schema 可表示的动作与当前入口已注册执行器的交集。具备附件、需要指定媒体或依赖特定客户端时，另检查前置条件。显式按钮、重试和模型规划走同一检查。缺少必要输入时允许澄清，不能把普通附件一律当作作业。

| 时点 | 责任与失败处理 |
|---|---|
| Admin 发布前 | 检查技能 ID、动作 Schema、工具处理器、必经 Gate 与各端支持矩阵。拒绝越权配置和声明可调用却缺失处理器的组合，报告具体角色与能力 |
| Run 开始 | 固定配置版本和执行上限。Ward 每轮重新判定教学策略，发音走受保护的发音能力。未确定的作业策略不得降级为普通直答 |
| 工具调用和交付前 | 再查当前授权、材料可见性与必经门禁。新发布不改变已开始的运行配置，撤权立即生效。安全门禁不可用时停止受影响动作，质量告警只能影响交付成色 |
| 迁移与回退 | 同一请求仅启用一条有写权限的路径。用冻结样本比较新旧决策和门禁，不双写。按角色逐步切换，回退保留已提交结果和原命令回执 |

能力组合与停止条件归 [Conversation](domain-conversation.md)。模型输出步骤指令，领域命令保留最终写入权。专项 Workflow 可在内部独立核验，不能跳过上层授权或扩大本轮预算。

### 教学闭环的配置与迁移

**目标设计。** [跨轮教学判断](domain-tutoring.md#以学生理解证据为驱动的教学闭环)由 Tutoring 负责。Ward 使用双端共享的 `edu.main-agent`，保护路径派发 `edu.homework_tutoring`。Guardian 制作继续走各自 Skill。共用主 Agent 和执行引擎不要求两端共用教学流程。

**实时主图保持现有路径。** 上下文组装只读已完成且仍有效的评估。主图不增加同步评估节点，不改用 `self_review` 等待评估。评估、教学和审核分别负责后置分析、实时帮助和交付前把关。

| 对象 | 配置与执行边界 |
| --- | --- |
| `tutoring` 与 `tutoring.turn` | 优化教学 Prompt，使用最新原话和可选证据。保持候选输出协议，不强制新增教学策略字段 |
| `tutoring.learning-assessor`（可选） | 单独注册异步 Agent。Admin 管理模型、Prompt、结构化输出和预算。Celery Worker 在回合提交后消费符合条件的 Outbox 事件，按[跨轮判定](domain-tutoring.md#跨轮判定与教学选择)生成两个值对象，无学生回复权和教学审核放行权 |
| `tutoring.model_loop` | 首批保留有界生成与修复。后续由通用 Runtime 承担重试、备用模型、超时和取消，Admin 保留可编辑预算与策略 |
| `tutoring.review_candidate` | 首批保留独立审核，后续收敛为必经 Review 组件。按适用条件检查教学权限、数学依据、文字与图片泄露，保留最终输出安全门禁 |
| `edu.main-agent` 与双端执行入口 | 升级 [行动提议协议](domain-conversation.md#行动提议与执行授权)与能力成本配置。代码强制校验结构化授权，教学与制作主图均无需等待用户确认 |

异步评估不可用时照常教学。必经审核不可用时禁止放行未审内容。每个修正候选重新过审，重试共用本轮总预算。

**发布顺序**

**首版启用。** 先迁移至 `20261216_53`，部署兼容新旧包的服务端与 Worker。在服务端目录执行 `.venv/bin/python scripts/upgrade_adaptive_tutoring.py` 比对测试草稿摘要，加 `--apply` 仅升级测试工作草稿。执行 `.venv/bin/python -m app.agent_specs preflight` 并核对运行摘要。旧包缺少评估器时不入队。

API、Worker 和 Beat 统一设置 `TUTORING_ASSESSMENT_MODE` 并重启。`off`（默认）不调度、不入队、不读取；`shadow` 仅旁路记录；`active` 只读取同版本的正式结果。每 10 秒调度，单批最多 5 条，调用前释放事务，最多尝试 3 次。模式或评估版本变化时跳过旧任务。回滚至 `off` 可关闭异步链，实时审核继续生效。

**后续发布顺序**

1. 新增异步评估契约、事件消费与版本校验，部署兼容旧包的 Worker。按任务记录实际使用的配置摘要和来源版本，重试沿用同一评估版本。独立升级提议协议及双端能力协商，旧客户端不得自动执行待确认制作。
2. 在 Admin 工作草稿配置评估器和教学 Prompt，回读 revision、摘要并预检。先旁路运行，结果仅供比对。通过[回放和人工校准](eval-offline.md#教学闭环回归与度量)后再灰度开启上下文读取。可独立停止评估任务或关闭读取，禁止旁路结果进入正式记忆与报告。
3. 最后迁移子图。验证重试上限、取消、审核顺序、失败降级和证据归属后，再解除旧子图强制注册依赖。存量 Run 保留图版本分配，每轮固定配置快照，回滚时后续调用走已验证的兼容路径。未确认提议不得自动执行，已受理命令沿用原回执。

## 五、执行、领域边界与观测

启动时校验文件 Schema、ID 唯一性、引用、Workflow 可达性、处理器白名单、模型及工具预算、条件 Gate 与安全失败策略。通用执行器从 Workflow / Skill / Tool 定义装配控制流；处理器、条件函数、授权和领域写入仍由代码负责。迁移时用现有离线评测重放模型行为，并用单元与集成测试覆盖重试次数、条件 Gate、失败安全、确认恢复和事务边界。代码契约、评测和文档通过 PR 审阅；可编辑配置变更走[管理台发布协议](design-admin.md#五发布拉取与恢复)。每轮固定一个完整快照，不引入分流规则。

按项目当前 DDD 约定，Domain 是拥有业务语义、模型和规则的边界；Workflow、Orchestrator、SkillRegistry、ToolRegistry 与 ToolExecutor 是 Application/Infrastructure 的运行与装配角色，不是新的 Domain 或 Aggregate。Conversation 维护多对话线程与交互信封；Tutoring、ProblemSolving、ArtifactWorkspace、Evaluation 各自裁决并写入自己的业务状态。配置目录集中的是**运行描述**，不是跨 Domain 的共享业务模型。

按会话查找 Trace，按 `metadata.step` 区分策略检查、工具和实际审核。下例为学生直答的典型检查关系。每次以实际执行的分支为准，调用参数与排查步骤见[独立调试与慢请求定位](#独立调试与慢请求定位)。

```text
agent.turn                        companion.turn
 ├── agent.turn                   edu_agent_orchestrator
 │    ├── llm.request             edu.main-agent
 │    └── agent.policy            tutoring.answer_protection  路由约束
 └── agent.workflow               学生交付
      └── agent.check             delivery.student_text       最终裁决
           └── agent.check        tutoring.text_leak          单项审核
                └── llm.request   tutoring.text-review        真实模型调用
```

`agent.skill` 记录激活的 Skill 和正文摘要 `instructions_digest`。`agent.tool` 记录具体工具和错误码。已核对的固定模板不再重复进行开放文本审核。

## 六、异常、重试与超时治理

Agent 运行链路横跨模型网关、外部多模态服务、确定性工具与异步后台任务。错误处理的核心原则是：**按“谁来接管处置”划分错误类别**，而不是把底层 HTTP/SDK 堆栈直接穿透给 Workflow、模型或用户。

### 6.1 两类核心错误与终态交付投影

系统内只维护**两类运行错误**（外加终态的领域交付标签），各自有唯一事实源：

| 类别 | 语义与典型场景 | 唯一归属与定义 | 谁来接管处置 |
| :--- | :--- | :--- | :--- |
| **1. 系统运行级异常**（`AgentRuntime / Gateway` 级） | 影响整轮推理或网关通信的故障：模型 API `429/5xx/529`、流空闲断连、全局时间预算耗尽（`ModelTimeBudgetExceeded`）、用户主动取消、配置/契约校验失败 | `app/infrastructure/ai/errors.py`（`ModelTimeBudgetExceeded`、`ModelGatewayError`）<br>`app/agent_specs/results.py`（Agent 闭集 `error_codes`） | **网关 / 外层编排器**：瞬态传输故障做有界退避重试或切备用模型；取消/预算耗尽/不可恢复错则立刻收口，不把半成品当成功交付 |
| **2. 工具执行级错误**（`ToolExecutionError` → 闭集 `ToolResult`） | 单个 Tool 执行失败：入参非法、角色/权限拒绝、上游服务超时（如 `httpx.ReadTimeout`）、上游限流/5xx/未配置密钥、并发槽满、输出不符合 Schema | `app/agent_runtime/primitives.py`（闭集 `ToolErrorCode` + 零业务依赖的 `ToolExecutionError`）<br>`app/agent_runtime/registry.py`（`ToolExecutor` 统一拦截翻译与 `agent.error_code` 埋点）<br>`app/application/tools/*`（适配层负责把 `httpx`/SDK 异常翻译为标准 `TimeoutError` 或 `ToolExecutionError`，禁裸抛原异常） | **不打崩 Agent 进程**：<br>• 同步 Loop 中包装为 `ToolResult(status="tool_error"\|"invalid_input"\|"denied", error_code=...)` 回流给模型改道<br>• 异步后台任务中按 `error_code` 触发预声明降级或落库失败态 |
| **终态投影：领域交付标签**（非异常） | 经过重试/回流/降级后，最终落库并呈现给用户的诚实状态与可读说明 | `app/contexts/*/domain/`（如 `ArtifactWorkspace` 的 `DeliveryGrade`、`ReviewWarningCode`、`ProductionFailureReason`）<br>`app/application/commands/`（将 `ToolErrorCode` 映射为中文提示） | **产品/前端展示**：诚实标注草稿、降级来源或失败原因，绝不向用户拼接供应商报错原文或裸英文错误码（如 `execution_failed`） |

### 6.2 真实调用链路中的捕捉、重试与降级

按真实请求流向，分为**同步对话链路**与**异步重任务链路**两条标准路径：

#### 1. 同步对话链路（网关退避 + 工具错误回流模型）

```mermaid
sequenceDiagram
    participant User as 用户 / Coordinator
    participant RUNNER as Agent Loop
    participant LLM as LLM 网关
    participant Exec as ToolExecutor
    participant Ext as 工具实现 / 外部服务

    User->>RUNNER: 发起一轮对话 (建立共享预算)
    loop 有界轮次 (未触顶且未取消)
        RUNNER->>LLM: 请求规划或生成
        alt 系统运行级瞬态故障 (429 / 5xx / 流空闲断连)
            LLM-->>LLM: 网关内有界指数退避 + 抖动 + Retry-After
        else 不可重试 / 预算耗尽 / 用户取消
            LLM-->>RUNNER: 返回 Agent 闭集 error_code
            RUNNER-->>User: 保底收敛 / 诚实交付已有草稿
        end
        LLM-->>RUNNER: 返回 tool_call 请求
        RUNNER->>Exec: 调用 Tool (下传 remaining_model_time)
        Exec->>Ext: 执行 Handler / 外部 HTTP
        alt 工具失败 (httpx 超时 / 5xx / 入参错 / 越权)
            Ext-->>Exec: 翻译为 TimeoutError / ToolExecutionError
            Exec-->>RUNNER: ToolResult(status=tool_error, error_code=tool_timeout/tool_unavailable) + 埋点
            Note over RUNNER: 不由代码死循环重试，回流给下一轮模型自主修参/换工具/降级
        else 工具成功
            Ext-->>Exec: 返回校验后的结构化结果
            Exec-->>RUNNER: ToolResult(status=ok, data=...)
        end
    end
    RUNNER-->>User: 经出口 Gate 校验后交付最终结果
```

#### 2. 异步重任务链路（防重发 + 预声明语义降级）

生图等重耗时工具拆入 Celery（如 `media_job`）后已脱离同步 Loop，必须把**防重复扣费**与**按需降级**收口在同一条确定性链路中：

```mermaid
sequenceDiagram
    participant Sync as 同步对话链路
    participant Worker as 异步 Worker (media_job)
    participant Exec as ToolExecutor
    participant Img as 生图服务 (qwen-image)
    participant Search as 联网搜图 (web.search)
    participant Review as 独立交付验收

    Sync->>Worker: 入队任务 (附带模型按语义声明的可选 fallback_search_query)
    Worker->>Worker: 1. 锁记录并落库 status=running (Claim before external I/O，严禁重发不确定调用)
    Worker->>Exec: 2. 调用 media.generate_image (消费剩余预算)
    Exec->>Img: 请求生图
    alt 生图成功
        Img-->>Exec: 返回 PNG
        Exec-->>Worker: ToolResult(ok)
        Worker->>Review: 3. 交付验收
        Review-->>Worker: 通过 -> 原子发布新版本 (illustration)
    else tool_timeout / tool_unavailable 且带 fallback_search_query
        Img-->>Exec: 超时或上游不可用 -> 翻译为闭集 error_code
        Exec-->>Worker: ToolResult(tool_error, tool_timeout/tool_unavailable)
        Worker->>Exec: 3. 触发受控降级: 调用 web.search(mode=image)
        Exec->>Search: 检索并校验候选参考图
        Search-->>Exec: 返回带来源的参考图
        Exec-->>Worker: ToolResult(ok)
        Worker->>Review: 4. 独立验收图文一致性
        Review-->>Worker: 通过 -> 转为带署名的 photo 块 + 诚实提示发布
    else 不可降级或降级失败
        Worker->>Worker: 落库 status=failed + 受控中文原因 + 保留重试入口
    end
```

**重试与降级的三条硬红线：**
1. **三类严禁自动重试**：① 用户主动取消或外层截止时间已到；② 确定性 `4xx` 契约/入参/权限错误；③ **已派发且不确定是否已执行/扣费的外部写或重型生成调用**（遵守“先落库 `running` 再调外部 I/O”）。
2. **语义降级不靠关键词/正则**：是否允许降级到联网参考图，由上游创作模型按语义显式输出可选字段 `fallback_search_query`（适合参考图题材填写，纯原创定制画面留空），禁止用正则匹配用户原话决定降级。
3. **诚实标签、禁止冒充**：降级产物必须如实变更块形态并保留来源署名（如转为带 `source_title` / `source_url` 的 `photo` 块，并明确提示“AI 生图超时，已提供联网参考图，可继续要求重绘”），禁止用检索图冒充原创 AI 插画。

### 6.3 全链路超时治理

超时治理不靠单一写死秒数，而由**四层机制**协同保证：

1. **分层预算与代码硬上限（Ceiling）**
   - 教育工具的 `timeout_ms` 上限声明在各自的 `@tool` 上。允许配置的策略仅可收紧，编译时由 [catalog.py](../../duxue-server/app/application/tools/catalog.py) 校验。
   - 按能力形态分级设定上限：轻量只读检索（如 `web.search` 约 8s）、同步重型多模态生成（如 `media.generate_image` / `media.edit_image` 需覆盖模型生成与结果下载转码，如 205s = 200s 生成 + 5s 下载转码；作品创建与修订 `artifact.create_or_revise` 为 200s）、常规 LLM 推理与流式调用各自独立预算。
2. **共享截止时间向下传递（Budget Propagation）**
   - `ToolExecutor` 按 `spec.timeout_ms` 建立本次调用的共享截止时间（`model_time_budget`），内层只能缩短、不能延长外层预算。
   - **硬约束**：工具实现内的一切模型请求与非模型 HTTP I/O（如生图请求、下载结果图、外部解析）必须动态消费 `remaining_model_time()` 作为请求超时（可设安全下限保护），严禁在工具代码里硬编码一个与 `timeout_ms` 脱节的常量超时。
3. **区分“流空闲超时”与“总墙钟超时”**
   - 流式 LLM 调用应区分建链/首包超时与流空闲超时（持续产出 token 时不因总耗时误杀，仅在静默超阈值时判定卡死并触发重连或降级）。
   - 天然耗时数十秒以上的非流式重任务（如文生图、多页批改求解）一律走异步后台队列 + 状态轮询/事件通知，不在同步 HTTP 对话请求中阻塞等待。
4. **取消与事务安全边界**
   - 无数据库会话的只读 Tool 在有界线程池中受 `timeout` 约束执行，超时即返回 `tool_timeout` 并丢弃迟到结果；并发槽位满时立即返回 `tool_capacity_exhausted`，避免雪崩排队。
   - `access="command"` 写型 Tool 及持有 `ToolContext.db` 的只读 Tool 留在调用线程，采用协作式截止时间与 Domain 命令幂等键保护，严禁将共享 DB Session 脱离请求线程放入超时后仍继续运行的后台任务。
