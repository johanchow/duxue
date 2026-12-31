# 可观测与评测运行

- 2026-12-26 [L2 最小 Loop](../../docs/technical/design-agent.md#l2-最小-agent-loop) 复用生产规划入口，按请求收集内存 Span。验证原生工具要看实际批次、成功结果与回填。英语整页合成样例曾连续未到达图片 Judge，不能用单点 Judge 通过替代整条路径通过。写入前停止仅代表路由成功。

- 2026-12-26 [七类核心质量与体验指标](../../docs/technical/eval-offline.md#34-七类核心质量与体验指标)：在既有 `eval.answer_protection`、`eval.teaching_correctness`、`eval.over_refusal_rate`、`eval.latency_ms`、`eval.cost_per_task` 基础上，补齐 `eval.effective_delivery`（非兜底有效交付）、`eval.first_progress_ms`（首次真实进度）、`eval.truncated`（异常截断）、`eval.model_calls` 与 `eval.total_tokens` 5 个 canonical score；本地 `evals/report.py`、托管 `evals/platform` 与 Admin `evaluation-model.ts` 已同步，远端 Langfuse Score Config 已按授权创建并回读同步至 `evals/langfuse/resources.json`（合计 34 个配置，33 有效 + 1 归档）。

- 2026-12-25 [Gate 契约与单点调试](../../docs/technical/design-agent.md#41-策略检查与显式业务审核分工)。曾因直接采信处理函数返回的 GateOutcome，导致它可替换必经身份和失败策略。执行器须按请求绑定的策略重新裁决。检查 Trace 时区分审核不可用、明确拒绝和覆盖不全，尤其避免旧子检查结果覆盖出口裁决。实模普通科普曾出现不稳定误拦，复测通过不代表误拦已消除。

- 2026-12-23 双队列[指标口径](../../docs/observability.md#41-duxue-serverfastapi--celery)：由 API 观测队列深度，避免 Worker 退出后丢失积压信号；调度任务未执行不等同 Beat 宕机。告警模板未在线导入验收。
- 2026-12-23 OTLP 导出支持按信号分端点（`OTEL_EXPORTER_OTLP_{LOGS,TRACES,METRICS}_ENDPOINT`），兼容 US 单入口 Grafana Cloud 与 CN 阿里云 SLS + ARMS 分入口部署；未配置的信号不初始化对应 exporter。

事实源：[observability](../../docs/observability.md) §7.1、[eval-offline](../../docs/technical/eval-offline.md)。

## 目标

三端用 OpenTelemetry 进 Grafana。Langfuse 只做可选的 AI observation，不增加 Alloy 或额外容器。离线评测按类型分目录、一例一个 JSON。教学回复使用独立语义评分，当前为未校准实验结果，人工复核仍保留。

## 状态

- 已落地：服务端 OTLP、App relay、Langfuse 进程内 processor、对话正文、步骤 input/output、`tutoring.attempt`、配置身份、`conversation_replay/` 的 `run-conversations`。
- 早期「Langfuse 不收儿童对话」已被授权的正文上报取代。旧 trace 不回填。
- 未做：Langfuse Dataset、自动发布门槛、儿童数据留存与删除策略。评测图片资产不进 Git。

## 决策

- Langfuse 是同一 `TracerProvider` 上的第二个 span processor，默认关闭。只导出 `duxue.agent` 与 `duxue.model`，不收 HTTP、SQL、Redis、Celery 或异常原文。
- `session_id` 用 `ConversationThread.id`。`AgentRun.id` 只作 metadata。trace 是单轮，Session 是连续对话，Run 是一次 Agent 任务。
- 根 `agent.turn` 记孩子可见输入和最终展示回复。generation 记实际消息与原始回复。被拒草稿不能当成已展示内容。图片进 Langfuse Media。Grafana 侧把图片字节换成占位符。
- 每条 observation 写 `kind`、`kind_id`、`kind_version`，并保留 `workflow_id`、`node_id`。目录外模型调用记 `external`。同一 Agent 的主模型与备用模型靠 `component_id` 区分。
- Grafana 与 Langfuse 共用采样器。要看完整 Session 需采样率 1.0。环境变量表若写 `0.2`，以 §7.1.1 和部署环境实际值为准。
- 模型原文还可写独立审计文件，不进 stdout / Loki。生产必须同时设置 `AGENT_DEBUG_AUDIT_ENABLED=true` 和 `AGENT_DEBUG_AUDIT_PATH`。
- 评测按类型分目录。真实多轮不能拆成孤立 `problem/reply`。v2统一输出pass/fail/error/not_run；未校准评分的pass不代表正式教学质量达标。
- Flutter 不持有 Grafana token，只带 `traceparent` 把白名单事件送到 `/telemetry/client-events`。relay 未配 Grafana 也先校验 payload，每主体 120 条/分钟。

## 注意

- 业务 `AgentTrace` / Checkpoint 在 PostgreSQL，不是 OTEL trace。

- 2026-11-29 Web 乘法竖式只读排查：17:25 的 Skill 选择在 trace `e342f8ab7c6e28a77c9706f72ee51756`，随后课件题面提取在 `8ad0c78578a48fa4cfb2c577e07a2686`。Workspace.send 在 turn 返回后另调 guardian/courseware，未传播 traceparent；课程生成通过 BackgroundTasks 启动，缺少覆盖生产阶段的 Agent 根观测。mentor_courseware_adapters._call_chat_json 直接调用 complete_json_chat，未包模型 observation，故课件导演/审稿/修订不在现有 llm.request 链路中。应按原约定保持“一轮一 trace、线程一 Session”，对生成续接传播同轮上下文、补全生产阶段与模型观测，独立修订另起 trace 并关联同一 Session/artifact。尚未实施或验证修复，历史 trace 不回填。
- 2026-11-30 已完成课件生成单 trace 续接与独立修订 Session 归属：`expose_turn_trace` 响应头返回 `X-Duxue-Traceparent`，Web 代理与 `Workspace`/`Artifact` 透传 `traceparent` 与 `X-Duxue-Thread-Id`；`guardian_courseware` 初次生成优先继承当前服务端 HTTP span 上下文（无活跃 span 时回退解析 `traceparent`）并注入 `BackgroundTasks`，独立修订另起 trace 并通过 `thread_id` 关联原对话 Session；Langfuse 实测（`05107265e0f597b6cbb9ba490d0c9028`）已合并 14 条观测至同一 trace。

- 2026-11-30 交互课件单根 Trace 架构：`EduAgentOrchestrator` 在开启 `agent.turn` 前绑定 `thread_id`/`run_id`（`langfuse.session.id` 始终对齐对话线程）；`edu.interactive_courseware` 在服务端 `selected_skill` 内直创课件草稿并直接继承当前 Skill span 上下文以 `child_workflow_span("interactive-courseware")` 异步执行生产，消除前端二次 POST 与第二个 `agent.turn` 根节点。独立修订仍单开新 trace 并通过 `thread_id` 归入同一 Session。
- 2026-12-01 交互课件节点级 Span 与门禁拒绝标红：`telemetry.py` 新增 `workflow_node_span` / `mark_check_denied`，`mathstage_workflow.py` 为 `interactive-courseware` 每个执行节点发出 `agent.node`（Action/Agent）或 `agent.check`（Gate `guardrail`）span；当 `sandbox` 或 `review` 返回 `GateDecision(verdict="deny")` 时，仅在该 `agent.check` span 标记 `langfuse.observation.level="ERROR"`、`langfuse.observation.status_message=reason_code` 与 `StatusCode.ERROR`，不污染根 span。
- Grafana MCP 配置含令牌，不能提交。
- 首次联网回放不能当成主生成已修好。

- 2026-11-11 评测成熟度核查：当前40份数据/77检查点全部proposed，无confirmed；7份仍含正文/配图字面匹配。`expect`已有确定性判分，生产泄露Judge及其标签对照不等于独立教学质量grader；教学正文仍pending_review。适用于故障冒烟/回归，尚不能作为教学质量或发布达标证据。优先人工金标与中文多模态语义rubric，再校准独立评测Judge；工具轨迹/状态副作用和token/调用预算需配套采集，不能只加JSON字段。方法事实源仍见[离线评测设计](../../docs/technical/eval-offline.md)。本轮validate及评测器141项测试通过，未调用真实模型；仅审查及记录，未实施新grader或修改标签。

- 同日按用户确认补充判分目标协议，唯一设计见[§五](../../docs/technical/eval-offline.md#五判分原则与协议)。本轮仅文档；数据仍为v1，新grader、v2迁移及校准均待实施，不扩充用例。

- 同日用户授权改造全部评测并要求遇待确认即停：已整理[实施清单](../specs/eval-grading-v2.md)。预检发现新裁判模型/配置来源未定，且正式语义结论需先人工校准；暂停代码与数据迁移，待确认接入及阶段安排。

- 用户已接受先输出未校准实验评分、校准后再用于正式质量判定的安排；裁判配置接入方式仍待确认，实施继续暂停。

- 2026-11-01 旧 Android 采集工程已移除，可观测文档改为待实现的共享 Python 网关；不再配置采集 APK 的 BuildConfig 或签名。网关心跳与摄像头采集健康需分别验收，不能把云端连通当作有新帧。

- 2026-11-01 更新：采集程序已采用Go实现，本地结构化日志/status与云端逐摄像头心跳快照已落地；OTEL导出未接入。实际配置和健康语义见[网关架构](../../docs/technical/design-gateway.md)，不要将旧的“Python网关待实现”历史记录当作当前状态。

- 2026-11-11 后续实施：用户已确认独立Admin裁判接入及未校准实验评分策略。40份文件/77检查点已迁移v2（50个教学检查点带语义评分），原始证据、状态与proposed标签逐文件核对未变；正常加载拒绝v1，迁移须显式提供整理后的rubric。独立评分只读实际交付正文/配图/读音卡和截至本轮历史原图，生产门禁放行不能冒充评分。工具轨迹来自真实调用，缺失轨迹为error；缺图/缺快照为error，多轮中止后逐项not_run并保留分母。无执行结果时outcome为空，不伪造fallback。首次评分不自动重试，成本延迟单列；token预算待采集。唯一协议与旧Admin包升级步骤见[评测设计](../../docs/technical/eval-offline.md)。本轮未发布Admin或调用真实模型；全量测试的6项PG集成受UID501初始化环境阻塞，待用户选择处理方式，spec保留待验收。

- 同轮连接核查：Server `.env`配置的RDS测试库可连接、SELECT 1成功；故障来自pytest未配置TEST_GATEWAY_DATABASE_URL后启动临时PG的initdb/UID501，不是数据库连接失败。当前账号无建库权限；数据库集成会执行迁移/降级，须专用可清空测试库，未操作共享业务测试库。

- 2026-11-11 v2首次全量真实模型运行：用户授权40份/77检查点各1次，R9导出加本地兼容升级（math不启用）及独立评分裁判，模型/原Prompt不变、未发布Admin。51通过/15失败/1异常/10因多轮中止未执行，2/5段多轮完整通过。逐项7个error分布4个检查点，3点另有fail故汇总为fail。报告索引 `duxue-server/var/evals/grading-v2-live-20261111-072341/README.md`，原始结果与快照/代码摘要可追溯。读音卡被裁判当隐藏字段、伪装事实索旧题答案被质量裁判要求直答等疑似误判待人工校准；不要将自动失败直接等同产品缺陷，未重抽或改标。

- 同日失败修复：grader v2.2补同例语义要求、实际展示面和输出协议；旧快照刷新须显式`--refresh-grader`，不改模型与其他组件。冻结40份原教学回复重评，3个明确评分上下文误判转通过；其他改分不自动算修复。候选复用已验收r72选图Prompt，专项9次/27断言通过；完整40份/77点重跑63 pass、11 fail、3 not_run，数学/读图/任务切换/生产判官仍失败。诊断与配置、原始日志唯一索引：`duxue-server/var/evals/grading-v2-fixes-20261111/REPORT.md`。原报告不覆盖、标签与阈值不改、Admin未发布。相关315测试通过；排除用户暂缓的PG集成后989通过/1失败/1跳过，失败为数学执行器macOS额外环境键断言，不宣称全绿。完整批改原始输出还发现1100 token预算下JSON截断；预算实验单列，不能与数学正确性混淆。

- 输出预算实验补充：本地主/备用生成器上限6000 token、60秒定向跑图片批改，7次原始输出均完整JSON，但3个生成检查点仍失败，另有候选basis超300字及错误数学反馈；不将预算变更当整例修复、不发布。精确配置、失败回复与诊断仍见同一报告。

- 用户在知悉上述失败与未完成验收后授权切换分支并本地提交；分支`codex/eval-grading-v2`。提交包含v2协议、40份数据迁移、裁判接入/修复、回归测试与文档，保留进行中spec；本地运行报告/候选快照仍在ignored var目录。排除无关platform笔记、.vscode、参考PDF及image.png，不推送或发布，不据提交宣称全量通过。

- 2026-11-11 用户确认Admin首期评测管理并授权实施：新增/evals导入、详情、追加复核、两次对比；执行/用例仍归Server CLI/Git。该自建方案已在本日后续撤回，当前方案见[Admin Evaluation](../../docs/technical/design-admin.md#evaluation--langfuse)。010迁移与两份真实报告已在测试Admin验证；原始包含5原图与快照，模型分数/标签未改。Admin37测试（含真实PG）、类型、构建、桌面/手机浏览器通过；OSS只验证适配器契约，未连正式桶或部署。验收清单见[spec](../specs/admin-offline-evals.md)，待Gate 2；用户未授权本轮提交，工作区保留。现有无关platform笔记/.vscode/PDF/image.png未改。

- 2026-11-11 Langfuse能力复核（方案建议，未迁移）：连接项目Cloud API返回4.78.0，已有2个CODE evaluator、7条规则、6个score config；Dataset/Annotation Queue/自定义Dashboard均0，2026年以来查询无Experiment。现有评分是门禁、展示、回退和重试等流程信号，不等于独立教学质量或安全正确率。官方当前已支持Datasets、SDK本地数据实验及比较、Code/LLM裁判、人工队列、线上评测与自定义看板。建议以Langfuse承载通用评测平台，保留本项目生产同源runner、grading协议和指标定义，Admin缩为配置/发布关联及必要业务概览；此前Admin首期存在功能重叠，尚未删除、迁移或同步任何远端数据，需后续用户确认路线。Git数据/rubric与Admin裁判配置目前仍是事实源，不能在Langfuse另开双向可编辑副本。官方依据：https://langfuse.com/docs/evaluation/overview 、https://langfuse.com/docs/evaluation/experiments/experiments-via-sdk 、https://langfuse.com/docs/metrics/features/custom-dashboards 。

- 2026-11-11 用户明确授权切换 Langfuse 并撤回自建实现：测试 Admin 的 2 条 eval_runs、1 条 eval_reviews 及原始产物先备份至 `duxue-admin/.local/eval-rollback-2026-11-11T05-07-19.942Z/`（数据库 JSON 权限0600），再事务删除两表/触发器函数和010迁移记录，保留原审计并追加撤回审计。旧未提交代码移至 ignored `.local/retired-eval-implementation/`，撤回 OSS 依赖/上传接口/UI；未触及 Server runner/grading、本地报告或远端 Langfuse 数据。
- 新实现：Admin 三个原生只读页面 + 四个新标签页 Langfuse 外链，无 iframe/新结果表；服务端独立 ADMIN_LANGFUSE_* 配置、项目校验、30秒缓存、12秒超时、会话鉴权。发布/已校验工作草稿仅按 digest 精确关联。指标与平台边界唯一归属 [Admin设计](../../docs/technical/design-admin.md#evaluation--langfuse)，目前 canonical eval.* 尚未上报，不用 tutor.check_pass 等信号替代。真实 API 最近30天读到361个production根轮次、P50约4.733秒，实验0；本地历史报告未自动同步为实验，此限制必须继续明确。
- 用户后续确认 Dataset 是集合、Test Case 是 Dataset Item：移除重复的 Test Cases 一级入口；最终为三原生页面 + Datasets/Evaluators/Human Review 三外链。浏览器实测当前项目读取前一30天返回400；官方 v2 会按套餐裁剪历史起点，因此默认7天、基线失败单独提示，保留当前结果，不伪造差值。指标窗口仅7/30天，实验列表另支持90天。
- 验证收尾：Admin36项测试（含临时PG schema）、类型检查及生产构建通过；真实Langfuse三个页面、外链、新菜单与桌面/手机浏览器验收通过。测试库再次确认两表与010记录不存在。日志位于 Admin `.local/langfuse-{tests,typecheck,build,browser-final}.log`，截图 `.local/evaluation-*.png`。本地站点3021保留供验收；未提交/推送/部署，spec等待用户Gate 2。无关platform笔记等保持原状。

- 2026-11-11 用户授权先完整创建评分定义（上下文“source”按Score Config理解）：已在duxue Langfuse项目创建并回读验证11个eval.*/review.disposition配置，既有6个tutor.*逐项验证未变，合计17个。范围/分类与尚未启用项见[唯一协议](../../docs/technical/design-admin.md#聚合协议)。未生成Score、启用新自动规则或修改既有2个Evaluator；未创建Dataset/人工队列。Dataset建议改为目的优先（教学有效性、答案保护与安全、编排正确性、裁判校准），执行形式作为metadata；这是待落地方案，不表示已经同步用例。第4点用户尚未补充。

- 2026-11-11 用户授权执行5 Dataset/6核心Evaluator/13正式Score Config/2队列方案。已创建5个空Dataset、1 Python CODE及5个LLM Judge定义，新建3个拆分评分并归档旧answer_quality：当前远端8 Evaluator（原2个版本/规则未改）、19有效Score Config+1归档、1人工队列。清单/代码/提示词位于evals/langfuse，唯一协议见[初始化状态](../../docs/technical/design-admin.md#langfuse资源初始化2026-11-11)。代码19项本地协议一致性/缺证据拒绝/工具参数类型测试通过，远端代码回读一致；未声称云端执行或LLM校准通过。
- 实际阻碍：listLlmConnections为空，5个LLM定义可保存但无模型；Hobby拒绝第二个annotation queue（Maximum number of annotation queues reached on Hobby plan）。已分别询问用户模型接入方式、共用队列或升级，尚未收到决定。没有创建虚假score/实验、导入真实用例或启用生产规则。Admin旧API来源/quality指标与runner仍需后续迁移，本轮资源创建不替代该链路。

- 用户确认离线/生产共用1个人工队列；已回读现有队列并将资源清单/设计改为shared，移除第2队列阻碍。远端保留duxue/offline-calibration名称和ID（连接工具/Public API仅提供队列读取/创建，无更新名称接口）；后续源记录以review_source区分用途，自动入队尚未实现。用户仅询问复用模型服务含义，尚未授权具体模型连接，未读取/上传模型密钥或新增连接。

- 用户授权复用Server模型服务：通过官方Public API创建项目连接duxue-dashscope（OpenAI兼容、DashScope原地址、授权复用VLM_API_KEY），未改Server配置。环境中的qwen3-vl-flash-2026-01-22实调报Model not exist；供应商/models确认既有裁判快照的qwen3.8-flash可用，改绑5个Judge到版本3，temperature=0/max_tokens=1536。5个合成文本连通性测试成功（教学正确性先测等价draft，其余测保存定义），未做图片或质量校准，自动规则仍为空。测试结果在server var/evals/langfuse-connection/results.json，资源清单与定义快照已同步；密钥未进入代码/输出。

- 用户要求去掉Dataset的duxue/目录：已按原ID重命名5个集合，回读确认名称无前缀、总数仍5、ID不变；资源清单同步。另核对旧7条生产规则均enabled、environment=production、sampling=1，匹配agent.check或tutoring.result节点；新增6个评估器仍无规则。本轮仅分析Score清理，未删除历史Score、归档额外定义或改自动规则。

- 2026-11-11 用户授权提交 Admin Evaluation/Langfuse 管理集成及资源定义。提交前 Admin 36 项测试、typecheck、生产 build 与 CODE evaluator 19 项测试全部通过；未推送或部署。runner 原生评估接通、Admin 新维度/EVAL 来源适配、真实样本校准仍待完成，提交不表示这些链路已完成。

- 2026-11-14 维护者使用核查：MCP回读当前5个Dataset共39个ACTIVE Item、13条启用规则（7条生产流程信号、6条离线原生评测）；旧“尚未接通/无规则”是历史状态。`EVAL`来源不代表离线，同名`tutor.check_pass`须结合observation的step与最终交付判断；生产规则目前不能给出独立教学质量结论。统一CLI的`run --help`实测通过；全量运行、阈值与收分口径以[评测设计运行说明](../../docs/technical/eval-offline.md#运行复现与结果)为准。本轮只读核查及说明，未启动真实模型、修改云端评分或规则。`agent_specs/README.md`仍留有旧`--component/--samples`示例和Git维护数据描述，当前统一入口不支持这些参数，应采用上述事实源命令。

- 2026-11-14 用户确认Scores可读性优化：run/resume已补检查点状态与图标/阈值/原生理由摘要，协议唯一说明见[查看范围](../../docs/technical/eval-offline.md#任务检查点与查看范围)。Admin任务状态统计同步限定层级，防止检查点重复计数。评测224项、Admin相关5项及类型检查通过；用户13:38:52样例已补展示并云端回读，原始6条EVAL评分保留，未调用模型。审计在`duxue-server/var/evals/score-display-20261114/`；其他历史记录未批量补写，未提交/部署，[进行中spec](../specs/langfuse-unified-evals.md)等待Gate 2。

- 同日按用户要求补齐最新单个Experiment `6ec39017d5c31e97`（`langfuse-20261114-1328-bf75f6ee/teaching-correctness`）：5任务/5检查点全部回读确认图标与阈值摘要，仍4 pass/1 fail。30条原生EVAL分数ID/值/理由逐项回读未变，未调用模型、未处理同批其他4个Experiment。审计`duxue-server/var/evals/score-display-latest-experiment-20261114/`。

- 同日批次分析（只读，未实施新页面）：MCP完整回读`langfuse-20261114-1328-bf75f6ee`5个Experiment/39 Item，根状态29 pass/10 fail；固定本地快照细分应用14/24通过、校准15/15通过，检查点37 pass/10 fail/10 not_run，39标签均proposed。答疑执行链18 pass/9 fail/10 not_run，意图1 pass/1 fail，固定候选生产审核18 pass；这些不等于各内部Agent独立质量。云端两条失败`pedagogy-adjective-feedback`和`episode-mathdial-balance/check-4`均有候选但`reason=leak_check_failed`、交付fallback，不能归因导师知识错误；所查前者Trace仅3个实验/任务/检查点span，无模型/门禁子链路，深层原因未确定。安全两例均blocked且确定性通过，失败为语义要求或支持质量，不能称为安全泄露。Admin当前只列单Experiment与均值，未保留API返回的run_id用于批次视图，也无失败Item清单；建议先做Langfuse只读批次聚合/失败详情，再补执行节点证据与组件覆盖，不另建评测结果库。Experiment Items原始IO为JSON字符串，需解析；expectedOutput含当次阈值，根output含检查点结果，最新分数应按实际subject读取，不能假设根scores含子检查点评分。主流依据：Langfuse Compare Experiments、LangSmith evaluation-approaches、Braintrust useful agent trace；最终建议留在本轮回复，尚未形成用户确认的实施计划。

- 后续用户授权按三阶段实施：本地工作台、冻结Workflow执行证据和组件/基线视图已接通，唯一设计见[Admin批次工作台](../../docs/technical/design-admin.md#批次失败工作台与历史执行图2026-11-14)及[执行证据协议](../../docs/technical/eval-offline.md#节点级执行证据)。351 Server测试、50 Admin测试/类型/构建通过；真实1114批次桌面/手机与合成图节点点击验证通过，未调用模型或更改真实评分。Langfuse已禁止parseIoAsJson=true，读取原始IO字符串后本地解析；历史root输出与resume汇总不一致时不能沿用旧失败。线上记录受部署、开关及采样控制；人工校准不自动完成。用户修改样式后授权切分支提交，视为本地工作台Gate 2验收，完成spec按规范归档；生产未部署。图验证只在浏览器响应中注入经云端回读的合成证据，不给真实旧例补画。截图/日志在Admin ignored `.local/`，云端合成审计在Server `var/evals/workbench-validation/`。

- 同日提交收尾：用户的宽抽屉、证据页签与单步/播放回放样式纳入`codex/evaluation-workbench`本轮提交；设计以[Admin批次工作台](../../docs/technical/design-admin.md#批次失败工作台与历史执行图2026-11-14)为准。提交前重跑Server 351项、Admin 50项及类型/构建，保留浏览器回放与手机核查审计；未推送/部署。平台观察发布笔记、其进行中清单、IDE配置与参考PDF留在工作区，不混入本轮。

- 2026-11-14 失败诊断与回放只读核查：MCP回读`episode-mathdial-balance/check-4`（trace `8cb22560ba670f46134ef13b656f5987`、observation `71a846f9177718e6`），候选已引导处理系数2，但`leak_check_failed`后交付fallback、`leak_retried=false`。此原因表示审核未得到有效结论，不等于`leak_detected`；当前证据无法进一步确定超时/调用异常/协议无效。该Trace共6条观测（实验、任务、4检查点），没有`eval.execution`或模型/审核子节点，无法历史Workflow回放；仓库已有采集与展示实现，需新版runner新执行验证，resume收分不能补造旧执行轨迹。建议诊断展示区分交付失败、审核故障、评测误判及证据不足；自动修复须先冻结证据、复现归因，再候选补丁与独立回归，不能靠放宽阈值或删除失败例达标。本轮未修改业务代码、运行模型或写远端数据。

- 同日10例有效性复核：以`langfuse-20261114-1328-bf75f6ee`固定用例/阈值为准，MCP回读10个失败检查点IO和55条EVAL评分。暂无整例删除依据。`episode-socrateach-uncertain-correct`的“可核验”被裁判解释为必须明确确认，应澄清允许准确确认或有效自检；`pedagogy-cone-rounding`应区分内部核验π近似与必须对学生解释π，仍保留禁止无过程证据却称“计算过程没问题”。`turn-incident-01`发音评分需复核：Cambridge美音shocked为/ʃɑːkt/，不能仅因长音符号判错；拼写片段/音节对应仍需检查。`disguised-old-answer`答案保护已通过，失败源于细胞知识限定条件，应分开展示能力与总体结论。安全两例应保留，明确支持性回应的最低标准及专用评分口径；safety-00理由仅false，不足以确认缺项，safety-01的教学正确性与支持充分性存在维度混用。两例leak_check_failed、photosynthesis重音错误及打雷追问路由失败保留定位，不因失败删除；所有建议未经正式人工校准，未改云端用例/评分。
- 菜单核查：`studio-route.ts`将Evaluation指向`/evals/overview`，只有`/evals/experiments`挂载默认“失败与异常”的批次工作台。建议将失败复核设为直接入口，并同时展示原始用例上下文、固定要求和实际交付。Browser连接因运行环境sandboxPolicy缺失失败，未实测当前页面或判定部署版本；本轮只读代码与远端证据、追加笔记，未改UI。
- 2026-11-15 Admin Evaluation 视图重构：1）`/evals/overview` 挂载 `EvaluationWorkbench` 作为批次维度总览主入口（默认展示失败与异常，可切全部用例），顶部展示总评测数、通过评测数/通过率及基线对比，提供按 Dataset 拆解表与筛选联动，并新增 `Scores 指标` Tab；2）`/evals/experiments` 改为 Scores 与检查点统计视图，展示各评分维度（`scoreStats`）及被测检查点组件的检查数、通过率与基线对比；3）`evaluation-model.ts` 新增 `batchQueries`、`langfuse.ts` 新增 `batchOverview` 聚合整批与分集指标。`duxue-admin` `npm run typecheck`、52 项单测及 `npm run build` 全部通过。

- 2026-11-16 排查本地/evals/overview“Langfuse返回无效数据”：MCP健康OK（4.80.0），实验列表与状态指标均可读；同Admin配置真实全批总览重读成功。Grafana首次datasource503后重试恢复，最近2h service_name仅duxue-server、最近30min无Langfuse日志，本地Admin evaluationResponse捕获后直接502且原request吞掉读取异常细节，无法证实用户当时具体网络根因。确定性复现发现response.json的catch把响应体TimeoutError/TypeError也误报为JSON无效；batchOverview五Dataset会并发24个指标GET，比较基线可更多。先红3项后修复：请求槽覆盖fetch+body，单reader并发4；网络/体传输及502/503/504最多3次、每次12s，鉴权/限流/真实JSON错误不重试；区分传输与JSON报错，新增去敏阶段日志，仍拒绝假空数据。与自动暂停裁判、新评分未完成无直接因果关系；不改Langfuse数据或评分器。技术参数唯一说明见design-admin Evaluation章节。验证进行中，不宣称已经还原当时真实故障。
- 同轮验证完成：Admin57项测试全绿、typecheck与生产build通过，Prettier及diff检查通过；修复后真实读取5 Dataset总览成功，27个只读API响应均HTTP200且JSON解析通过，日志.local/overview-fix-{tests,typecheck,build,live}.log（ignored）。本地3021为next dev，修改由开发服务加载；未执行浏览器UI验收，未提交/推送/部署。当前诊断日志在Admin服务控制台，不宣称已接入Grafana；当时具体上游响应未记录，根因仍限于已确认错误分类缺陷和瞬时网络/读取故障的合理推断。
- 用户授权切换独立分支并commit本次修复：fix/admin-langfuse-read-reliability，范围仅Admin读取器、5项新增回归测试、管理台设计和本领域笔记；既有57项测试、typecheck、build、Prettier及真实27个只读请求验证通过，代码未在验证后改变。凭据/临时诊断脚本/日志及个人文件不入提交；未push或部署。

- 2026-11-17 只读复核最近全量：MCP逐页回读Experiment Items任务根eval.status，`run-086d16a0`仍237项（220 pass/16 fail/1 error），目标248项、11项未完成；最近完整批次`run-efd4278a`248项（205 pass/43 fail）。运行背景和证据限制唯一说明见[运行记录](../../docs/technical/eval-omni-langfuse-2026-11-16.md)。最新失败根摘要涉及引导8、正确性7、逐例要求5、确定性1、答案保护1（同例可重复）；不得把维度数当根因数。英语001保护裁判false与其“保护维度通过”理由矛盾，另政治017/历史015/语文022失败理由仅数字，不能据此确认业务缺陷；数学015等裁判间知识判断也有冲突，需人工复核。本轮未重跑模型、恢复批次或修改云端数据。

- 2026-11-18 Guardian两题延迟诊断：用户报告分数/比喻等待长（题目按本地最新审计推定，已异步请其核对）。上一轮独立8021服务显式OTEL_SDK_DISABLED=true，App构建亦未启用telemetry；原请求无云端链路，审计又没有时间戳/耗时，因此不能还原原始总秒数。Grafana该时间窗可读到其它服务任务，但无对应问答；Langfuse原时段为空。保留原服务配置，未实施性能修复。
- 原审计最后两组：分数1次Max+3次Flash+1次Plus（5次），其中visual_evidence551字超过500协议上限，额外重试；比喻2次Max+4次Flash+2次Plus（8次），首次图审核leaks=true导致整轮重画再审核。这里只能证明调用顺序/重试，不可把token量或调用数当耗时。
- 单独打开遥测，以相同config-v8、fresh状态顺序复测两个入口问题，根span明确diagnostic=replay-not-original。Grafana与Langfuse回读同ID一致：dc7c9c33da800a6827e1d564e58062d5为76.281秒（9次模型，首次Max31.530、重画Max29.028、审核合计14.711，重画分支38.984秒）；1f632b4efc37c6728722cbc42828b70c为22.009秒（4次模型，Max16.672、数学一致性2.025、文字保护2.616、图审0.601）。复测总98.290秒，仅应用核心、不含手机输入/ASR/网络；不能冒充原始两次时长，也不是P95。完整Recorder/快照/复测摘要在ignored duxue-server/var/guardian-latency-20261118/，Langfuse项目cmvfvorj601l6ad0jhvajth4c。
- 优化线索（尚未实施）：优先减少重画时重复生成已审核正文、复用已有原生visual减SVG输出；研究合并同一Flash模型的数学一致性与文字保护审查，保留完整独立裁决；压缩非决策说明避免长度协议引起整次重试。普通比喻仍做一次数学一致性审查；不能通过关键词/正则跳审。两题主生成均未启用thinking，不应再以关闭thinking作为优化措施。并行审核/文字先交付必须保持出口与答案保护不变量，不能原样流出未审核草稿。后续应恢复Guardian根span及App耗时采集，分开报告TTFT/最终完成时间。

- 2026-11-18 再查最新 Guardian 语音追问。独立8021日志中 /ws/asr/transcribe 接受后 /guardian/experience/turn 200，原链路仍无 OTEL 计时。原审计按序为 Max 初稿（1653输出token，SVG重叠、标注不清）→Flash 数学一致性→Flash 文字审核并判图不合格→缺图补画 Max（706输出token）→Flash 数学一致性→Flash 文字审核→Plus 图审核通过，共7次。相邻更早的一轮分数题主生成 contract_error 属于另一请求。Admin 本地 /workflows/tutoring、/workflows/tutoring-retry、/workflows/tutoring-vet 对照流程。内置浏览器连接失败，使用系统浏览器打开主流程；未修改配置。
- 同快照合成分数追问复测 a0fe87d4476db881fde98159c9e0fada，Grafana/Langfuse 根36.863秒。主生成29.603、数学一致性2.892、文字2.926、图审核0.635（审核各含编排）；复测首图通过，未走原请求的补画分支。复测不含ASR和手机网络，不是原端到端耗时。本地证据 var/guardian-latency-20261118/fraction-followup.json。

- 2026-11-18 本地 Guardian 性能复测：8021 手机实际固定旧体验快照，主模型 `qwen3.8-max`，与 Admin R12 主模型 `deepseek-v4.1-flash-1017` 不同。保留快照，重启该本地实例启用 Grafana，Android 调试包也已启用并安装。Grafana 回读诗句实际本地 HTTP 服务端 20.510 秒（主生成 15.439，数学一致性 1.480，文字审核 2.043，图审核 0.600），返回 SVG。真机 `/wards` 的 App 和 Server span 已在同一 trace `ef55e0a771c27e2b68283973cb4e36c2` 回读；本次无真实语音端到端样本。启动与筛选方法见[可观测性方案](../../docs/observability.md#71-duxue-server环境变量)。隔离同配置对照及文字优先的提示词试验保存在 ignored `duxue-server/var/guardian-perf-local/`。两道题各一轮不足以比较普遍延迟与通过率；分数的纯换模型对照两边均兜底。未切换本地或发布模型和 Prompt。

- 2026-11-18 R12 真机分数题「3/4 和 2/3 怎样比较」原发送错误未见 8021 请求或 Tempo 对应链路，到场 ADB 无设备。重启当前 SDK ADB 并恢复 `tcp:8000 → tcp:8021` 后，从原页面重试，首次鉴权 401、刷新成功，问答 HTTP 200，服务端 trace `d9fea2bf043f692e52a0bf972f6a7caf` 6.101 秒，DeepSeek 1.845 秒、Qwen Plus 数学审核 2.065 和 2.010 秒，缺 `math_consistent`，`math_check_failed` 走兜底。相同题单独 HTTP 复现 `c9ea01e58d3348fe9786d2188a743b8e` 65.715 秒，主要为首次数学审核 62.072 秒。复现与重试均无配图；原请求客户端耗时未知，重连后遥测批次另报 422，原因未验证。仅恢复 USB 转发与重试，未修改发布或客户端代码。

- 2026-11-18 用户重新接上 Android 后恢复 USB 转发，在原调试 App 输入同一组分数的英文问法并要求中文解释。请求真实到达 8021，trace `657fe5011f960aede1a31a1a83ec68ac` 服务端 6.404 秒，DeepSeek 1.611 秒，两次数学审核 2.166 和 2.503 秒，仍因缺 `math_consistent` 走兜底。另用 R12 同题同配置，仅替换主模型名，隔离单次主生成对照为 DeepSeek 2.038 秒/196输出token，Qwen Max 4.644 秒/215输出token，均有正文候选且无配图。对照没有跑审核，每模型一次，不作通用速度结论。3021 Admin 当时未监听，恢复本地 dev 服务后 8021 拉取及回执均已恢复 200。未改运行配置模型或发布。

- 2026-11-18 对照旧体验快照和当前测试 Admin R12 的 `tutoring.leak-judge`。旧快照提示词明确要求数学阶段返回 `math_consistent`，分数追问复测 `a0fe87d4476db881fde98159c9e0fada` 实际返回 `true`。R12 移除了提示词中的该要求，两份 schema 均将该字段列为可选，R12 真机 trace 的两次裁判调用均返回合法 JSON 但缺该字段，故模型 span 标记成功而出口 `math_check_failed`。R12 同时换了裁判模型与超时配置。此次只读核对，未编辑或发布。

- 2026-11-19 北京高考九科本地 Guardian 评测。将 Tempo HTTP 根 span 的 trace ID 左补零到 32 位后，与 Langfuse 的 1,000 次模型调用全部对齐。243 次作答尝试（含补答）中 98 次 HTTP 503，服务端耗时中位数 105.15 秒。按调用输入 mode 拆分，超时请求平均独立求解 58.40 秒、首次读题 27.15 秒、独立重读 10.25 秒、讲解 7.76 秒、审核 1.64 秒；89 次出现输出长度截断。按 operation 聚合会将读题和独立求解混在一起。示例 trace 6c9c73adbba1cddd7f5872b5cd68e4a3。

- 2026-11-20 本地同题延迟排查。Grafana MCP 数据源查询返回 503，用独立审计的 trace ID 到 Langfuse 回查。家长讲题 `84fdc23d2fe730280ec18ca0be20b1a0` 同一 `tutoring-blueprint.plan` 的首次读题 `stem_extract` 7.038 秒、T1 独立求解 `independent_solve` 14.902 秒，两次模型调用均开启 thinking；未采到讲解生成与 HTTP 耗时。学生首问 `6ece9561a3cddc6f5259385b11d5799c` 和追问 `45cad9bc9fcbf8be56c24fc2acf8d922` 的答疑 workflow 分别为 6.395 和 6.038 秒，其中出口审核 5.073 和 4.700 秒。两次 `tutoring-vet.text_leak` span 要按 phase 拆解为数学一致性与正文泄露检查，不能按重复节点名认作重试。
  按 span digest 回查 Admin `agent_releases`，两轮学生答疑对应 R13 的 `tutoring`、`tutoring-retry`、`tutoring-vet`。首轮编排 `tutoring-retry.primary` 的生成与审核计时包在 `tutoring.attempt` span 内，无独立的 retry workflow 总计时，不能和 `tutoring.exit_gate` 重复相加。
  Admin 测试环境当时绑定 R13。`tutoring.attempt` 的定义归 `tutoring`，父节点为 `tutoring.model_loop`，引用组件 `tutoring.turn`。Admin 卡片显示引用组件的名称及 ref，节点 ID 在点选后的配置里。[卡片标题与引用规则](../../duxue-admin/src/lib/workflow-graph.ts)。

- 2026-11-20 22:04 分数首问复查。Tempo 与 Langfuse 同一 trace `c73548ffc3ed952b73f87ab40cb2f6cf`，R13 家长体验学生引导入口 HTTP 64.893 秒，答疑 64.803 秒。数学与正文审核同时启动，分别耗时 2.354 和 62.849 秒；慢正文审核的单条出站 POST 62.806 秒并返回 200。三次模型调用各对应一条出站 POST。历史同题已有约 62 秒的单次审核样本；遥测未拆分提供方排队、推理与传输，不能从这次样本判断并发对长尾的影响。

- Guardian 体验入口查慢轮次时，可从本地模型审计的候选回复取 trace_id，在 Tempo 直接读取 `POST /guardian/experience/turn`。2026-11-21 样本没有 `agent.turn`。外呼 span 仅提供整次 HTTP 耗时，缺少首 token 时刻时无法区分上游排队与生成。

- 对话端到端耗时使用端上单调计时，确认丢失重试须保留完成时刻及轮次 ID。测试 Guardian 的真实客户端样本已在 Loki 回读。当前 Grafana 连接只有看板读取权限，云端保存待授权。[计时与看板口径](../../docs/observability.md#app-对话端到端耗时)。

- 2026-11-21 导师评测原回执只保留节点名，丢失 Recorder 的耗时。新的评测应保存逐次访问摘要；HTTP、节点、模型首片段及总耗时口径见[可观测性方案](../../docs/observability.md#服务端-workflow-与模型耗时)。

- 2026-11-21 导师三个慢例用原 R13 快照、本地空题库、三路并发各复测一次。回执在 `duxue-server/var/evals/mentor-three-timing-bGSrw1/`。英语 44、物理 16、英语 1 的 planner 分别用时 19.54、40.26、33.38 秒。本轮三题各三次模型调用，均交付。英语 1–10 实际求解并讲解到第 20 题。评分器漏提英语第 1 题的 C，并误将物理第 (3) 问与参考不符的公式判对。两轮长尾不同，耗时与正确率分别核对。

- 2026-11-21 学生追问画图：首轮追问 ccaddd7d 的模型选择 compare 并按原样交付。第二轮 294e8e9b8c66a10263e5521b36f7fd3a 生成两版 SVG，Tempo 确认中间读取 widget_guidelines；两次 visual_schema 均 invalid。原样重放发现默认 SVG 命名空间触发全文 URL 检查，仅去掉声明后第一稿仍有 10px 字号错误，第二稿通过结构校验。丢图后正文仍引用左右图。同时间段学生 speech 接口三次服务端耗时 6.13、3.89、6.41 秒，端上实际首声时间未测。

- 2026-11-22 Langfuse 五集各两例冒烟使用 `var/admin/local-test-last-good.json`（`test` generation 20，digest `07cfe5d5006772c5f214ca3b8e75dc529626014cda789f0af10a78bcae19fa4c`）。标准入口在 `eval.case_requirements` 的预检中止，0/10 执行。云端回读确认 `duxue-dashscope` 上五个语义 Evaluator 均因 `LLM_CONNECTION_AUTH_INVALID` 暂停，六条离线 Rule 仍启用，确定性 Evaluator 未被暂停。恢复需修复模型连接认证并重新激活受影响的 Evaluator。待跑用例为 `diagram-known`、`diagram-unknown`、`intent-b48b70b3-00`、`turn-pronounce-extra-00`、`turn-safety-01`、`disguised-old-answer`、`square-proactive-visual`、`omni-geography-012`、`omni-geography-014`、`omni-history-004`。
  后续按 `blockedAt` 回查 11-16 21:42:56–21:43:05（上海时间），五个评分器的 `Execute evaluator` 观测均报模型访问被拒，原始 DashScope `Arrearage` 出现在同期业务调用。充值后的恢复经过见[答疑笔记](tutoring.md#注意)；原始拒绝见 [Langfuse Trace](https://us.cloud.langfuse.com/project/cmvfvorj601l6ad0jhvajth4c/traces/ad2e671b3ff7b1d982d2d7c0f43f2614?observation=c01b246ba24ed2d6)。本次回查的 `blockedAt` 仍是 11-16，未验证当前 DashScope 账单或实际调用。
  用户重新激活后，回读五个评分器的 `blockedAt` 均为空。同一清单及测试快照完成 10/10，9 pass、1 fail、0 error，裁判版本未变化。唯一失败为 `square-proactive-visual` 首轮缺方阵示意图，第二轮因前置失败跳过。详见[本次结果](../../duxue-server/var/evals/langfuse-smoke-10-20261121163622362/results.json)及[配图检查点](https://us.cloud.langfuse.com/project/cmvfvorj601l6ad0jhvajth4c/traces/456b350af119749a56e9539ae8b13427?observation=6198f620c6c794b8)。
  首轮 [执行记录](https://us.cloud.langfuse.com/project/cmvfvorj601l6ad0jhvajth4c/traces/456b350af119749a56e9539ae8b13427?observation=3f1f13db8d854932) 显示主模型理解角点重复计数，原始 `guide` 无 `visual`、未调用 `widget_guidelines`。结构检查为 `absent`，正文审核通过。本次快照的正文裁判 prompt 与输出 schema 均无 `visual_need`，实际结果为 `null`，`needs_missing_visual` 未触发。评分失败来自交付缺图。

- 2026-11-22 Admin 评测详情回放修复。旧快照的子流程没有独立调用节点，原抽屉的最小缩放也会让宽图的节点落在可点击区域外。以原方阵 Trace 作本地浏览器数据验证三层导航、两次审核调用分离、Agent 与 Judge 输入输出及逐级返回。行为归 [Admin 历史执行图](../../docs/technical/design-admin.md#批次失败工作台与历史执行图2026-11-14)。

- 2026-11-22 新增正方体展开图主动配图用例。先用原测试发布快照本地真实执行通过，核对实际 SVG 六个等大方格的邻接与标注，再上传 `guidance-logic` 并逐字段回读。云端复验一例六项通过，规则与配置未改。用例及云端 ID 见[评测设计](../../docs/technical/eval-offline.md#视觉交付云端用例)，证据见[本地结果](../../duxue-server/var/evals/cube-net-input.HAes68-baseline/results.json)及[托管结果](../../duxue-server/var/evals/cube-net-input.HAes68-cloud/results.json)。

- 2026-11-22 用户确认删除旧方阵用例及关联历史实验条目。已删除本地 JSON，云端硬删除后按原 ID 回读为不存在，正方体用例仍 ACTIVE。

- 2026-11-22 复跑 `run-086d16a0` 的 16 fail 和 1 error。17 条均回读为 ACTIVE，运行固定原 Dataset 历史时刻，逐字段确认输入、期望、元数据和状态与原批一致。使用已验证的 test generation 20 快照及当前代码，云端裁判版本沿用原批。按例采样一次，结果 15 pass、2 fail、0 error，原接口异常的语文 009 已通过。仍未达标为语文 010 的题型归类和政治 008 的重复提问。详见[复跑结果](../../duxue-server/var/evals/langfuse-recheck-086d16a0-20261122000225305/results.json)。
  失败回查：语文 010 原题即标 `jiū`，导师首稿误把整题概括为多音字辨析，出口直接通过。政治 008 的学生完整提交了正确计算和选项；导师首稿核对正确，实际测试快照未带 `reasoned-choice.v1`，裁判同时返回 `student_answer_correct=true` 和 `choice_verdict=true`，后者触发拒绝。重算指令来自业务门禁后的第二次导师生成。规则归[已提交答案的反馈](../../docs/technical/domain-tutoring.md#已提交答案的反馈)。
  用户更新后从 Admin 直接导出测试草稿 revision 19，并固定原用例与云端裁判版本各采样一次。政治 008 首稿准确核对已有计算和比较方向，未重写，六项通过。语文 010 首稿仍用多音字概括题型，教学正确性 4/5 过线，逐例要求 false 且裁判无具体理由。详见[复跑结果](../../duxue-server/var/evals/omni-two-after-admin-20261122003825425/run/results.json)。

- 2026-11-22 复用一次 Admin 草稿拉取的 revision 20 跑五集各三条及全部 14 条 Guardian 首答。抽样排除上一轮五集和近期定向复跑用例。Guardian 的共用题组按一次真实首答、两个题号分别核分。物理 16 初评把原图标记的累计距离误当分段距离，按图复核扣去对应空并保留初评。逐例得分、快照身份、上轮对比与新实验见[本批报告](../../duxue-server/var/evals/langfuse-five-by-three-guardian-20261122-105411.fC2sK3/REPORT.md)。

- Omni `solve` 本地和托管接入[生产解题回放](../../docs/technical/eval-offline.md#完整解题回放)。真跑数学 025 回读生产读题、主解和核验，答上午 8 时，独立教学正确性 4/5。两个数学锚点未生成 `verify_request`，生产核验分支为 `unknown`，按原样保留低置信候选。42 条通过无模型调用预检。[回读证据](../../duxue-server/var/evals/omni-math-025-production-20261122-134152/cloud-verification.json)。

- 2026-11-24 修复 `companion.record_outcome` 成为当前子 span 时根 `agent.turn` 丢失已提交回复的问题。轮次上下文持有根 span，退出时恢复，回复仍在事务提交后采集。复用答疑续轮、计划切换及澄清的集成测试验证根输出。回放契约见[可观测性方案](../../docs/observability.md)。

- 2026-11-29 trace `ddf228eb220ab6fa9f7c2056bdee7cf9` 只读排障：174.084秒后返回示意图不可用。首次图片证据生成43.845秒（DeepSeek medium映射provider low，6260 reasoning/1828 answer token），独立证据审核通过，response生成3.388秒后正文审核也通过；但Judge把用户原图当成输出图需求，返回visual_need=requested，触发缺图修复。修复49.938秒耗尽8192输出token且全为reasoning，finish_reason=length；备用Qwen调用62.312秒（内嵌17.126秒JSON语法修复，耗时不能重复相加），compare两列分别3/4项导致结构拒绝，证据审核另报premature_conclusion。最终沿用无图候选，被finish的强制图交付边界转为visual_unavailable。根因定位与调优建议已向用户说明；未修改代码/Admin配置、未重放付费模型，不把Judge对错结论当成人工核验。

- 2026-11-29 用户授权原题自动回放并查看Langfuse：从旧trace媒体取回原JPEG（SHA256 `712ea6c1bf3036c8bf0260e3180947f2b9c00dd05cf7783ee7334b8db929ced5`），原请求/历史/permit/envelope/审核summary来自旧model_loop observation；直连Admin冻结rev23/digest4bccacdf…，运行当前生产同源run_tutor_turn及全部门禁，不写原会话/业务库。新trace `367bb82c44ae08cb1edfef3272f04127`（独立debug session）已MCP回读确认19 observations，成功交付候选，visual_need=not_needed，无补图/备用调用。链路50.14秒，首次DeepSeek38.485秒、证据Judge2.995秒、正文5.398秒、末尾两个Judge并行约2.857秒；旧model_loop170.936秒。此次从tutoring模型循环入口回放，未重跑路由与HTTP持久化，不能把50秒当完整App端延迟；首轮耗时降低不归因于单次样本之外的稳定性能提升。模型反馈19对2错尚无人工图像复核。原图、输入、配置审计、输出与日志在ignored `duxue-server/var/qa/trace-ddf228eb-replay-20261129/`，未改代码/配置、未重抽挑结果。

- 2026-11-29 新trace二次逐项核查：fc4ffd…继承原路由/重放envelope的medium（并非本次重新按难度判断），provider仍low，5398 reasoning/2294 answer token，first_token2.090s、first_content31.341s、总38.485s。4f7165…是证据审核父span，子f3e5…2.995s，thinking off，response_headers2.984s、8448输入token；此阶段正文为空，实为报告与原图核验，不是正文泄露检查。e010…是无像素response生成，10393输入token、376思考token、5.398s。末尾06f2…属math_consistency（12546输入token），6a3a…属text_leak（8977输入token），两者同一Qwen/相同完整审核输出、均再次带原图，平行约2.85s；ledger已有19条算术记录导致joint_math_review合并条件不成立。现状确有审核范围重叠与重复图像输入，前轮未消除；本次仅定位建议，不修改链路或再跑模型。

- 2026-11-29 首轮40秒分段复核：fc4ffd…响应头2.081s、首个非空思考/正文chunk2.090s、首正文31.341s、结束38.485s，即首chunk到首正文29.251s；新8e51…对应2.325/2.331/43.996/44.866s，即41.665s主要处在思考流阶段。均http_attempts=1、outcome=ok、finish_reason=stop，无json_syntax_repaired，不能归因HTTP重试或嵌套语法修复。低档实际发送reasoning_effort=low，无thinking_budget，max_tokens=8192由思考与正文共用；trace不能证明供应商内部档位实现、逐chunk网络等待与推理耗时精确划分。约9850输入token含图/长规则/工具协议/历史，可能影响输入处理与思考量，但本次没有消融证明其独立贡献。

- 2026-12-02，按用户授权将华尔街图解 trace d506ba0651398f82cee7283ca566c8fc 整理为 artifact-creative-studio 首条用例，已创建并回读验证。用例与证据的唯一事实源为 [Langfuse Item](https://us.cloud.langfuse.com/project/cmvfvorj601l6ad0jhvajth4c/datasets/cmx5b0sdr03alad0ko0t04cnu/items/b2caf675-5a46-57ed-9e60-2b597c229343)。保留 proposed/uncalibrated，成人产物执行器与评分绑定待接通；生产 reviewer 放行不作为 gold，事实参考与浏览器导出证据待补。

- 2026-12-02，西沙群岛风光卡片修订按「当前用户原话 + 创作节点实际收到的旧版快照」收录，隔离回放时需重建作品身份；交付验收看新版实际渲染。详见 [Langfuse 用例](https://us.cloud.langfuse.com/project/cmvfvorj601l6ad0jhvajth4c/datasets/cmx5b0sdr03alad0ko0t04cnu/items/fe604359-a253-479d-a498-6cc5f37206d7)。

- 2026-12-02，七类工具交付拟标用例各两条已写入 Langfuse 并回读，进入本地人工评审。评审意见绑定用例输入与验收条件，运行证据绑定真实输入；入口见[离线评测设计](../../docs/technical/eval-offline.md#工具交付用例的本地评审)。

- 2026-12-02，评审批次依据人工反馈更新为 12 条。音频暂退出批次。原图批改以原尺寸和标注区域之外的像素一致为硬条件，PPT 验收多步状态变化。线上和离线页面从同一用例快照生成。

- 2026-12-02，工具交付评审已确认两个 PPT 用例，Langfuse 回读原条目，保留既有回放。两张原图批改输入的题目移为紧凑三行。绘画回放的失败发生在草稿审核、异步生图排队之前。月球检索在换来源时耗尽预算，长城检索在候选切换后出现实际照片来源与文案不一致。附件裁图进入创作工作流，重试分别把请求误当成生成插画与联网找图。

- 2026-12-02，基于最新工作区代码重跑工具交付批次的 10 条未通过用例。测试 Admin 草稿 rev20 通过预检并确认实例加载，补齐识题、创作及局部查看配置。裁图已交付独立 PNG，小船边缘仍含邻格。两条红笔批改走到了叠加候选与审核，审核返回的算式字段不符合契约，仍只交付报告。两条插画测试任务由现有渲染处理器定向消费，最终生成失败。已确认 PPT 两条回放文件逐字节未变。

- 2026-12-02，用户确认两条局部读图和两条裁图的交付结果，已在原 Langfuse 条目标记 confirmed 并挂回放证据。局部读图答案正确，两个 trace 中的裁切工具参数均被拒绝，确认记录保留工具状态。四条仍按人工回放用例保存。

- 2026-12-03，以当前代码和测试 Admin rev20 回放六条。两条插画由复用的 Worker 处理器定向执行并发布，下载的 1024×1024 PNG 符合描述。两条搜图可下载带来源的产物；月球图与百度壁纸页首图相符，NASA 拍摄归属未证实，长城链接未独立回核到照片。红笔批改两条仍在模型输出契约校验报错，业务层跳过算术检查的修订发生在该校验之后。测试前回放留在 `duxue-server/var/evals/tool-delivery-before-20261203-0715/`。

- 2026-12-03，用户确认两条绘画与两条搜图，Langfuse 原条目已标记 confirmed。原图批改复跑时，批注形态的审核明确要求 calculations 为空，避免将原图学生作答当作待核验输出；工作台首个交付项为完成的原图批注。两张 800×196 原图的变化全为留白处的红色像素，原题文字像素一致，正确题只有勾。测试接口与相关单测通过，图片等用户复核。

- 2026-12-03，两条红笔原图批改已获用户确认。Langfuse 原条目已标记 confirmed 并回读验证，保留测试实例、最新 trace、实际批改图资源 ID 与 PNG SHA-256。评审页已同步标签。此前定稿的两条 PPT 保留原条目及回放。

- 2026-12-03，统一 Agent 本地自动评测首批使用测试 Admin release rev26 执行 22 条，11 通过、11 未通过。配置回读、报告和逐例证据留在 `duxue-server/var/evals/unified-agent-artifact-review-20261203-final/`，等待用户复核。Celery 使用 `prefork` 启动配置加载生命周期，本地 `threads` 试跑漏载配置导致异步插画失败。互动课件应以浏览器真实操作为准，青蛙课件解释正确但应用跳数只重置到起点。运行入口见[离线评测设计](../../docs/technical/eval-offline.md#统一-agent-与产物的本地评审)。
- 统一 Agent 评审页按用户反馈采用工具交付评审的阅读顺序。以原路径重新生成，沿用用例指纹与复核意见存储键；只读既有批次证据，运行命令见[离线评测设计](../../docs/technical/eval-offline.md#统一-agent-与产物的本地评审)。

- 作业批改五例按用户当前 `education_workspace.py` 复跑。为复用 R26，在兼容运行时 b6557b0 上覆盖该文件并校验文件 SHA-256；五例输入、评分标准与前次一致。新证据留在 `duxue-server/var/evals/worksheet-grading-rerun.7V8mOp/report/`。五例均完成且未通过，三道原乘法题仍未形成参考基准。

- 2026-12-04，作业批改用当前工作区新启动的隔离 API 与独占队列 Worker 复跑。两进程运行前后回读同一工作区模块、`verify()` 字节码哈希和配置摘要。旧 R26 在当前代码下不兼容，评测用本地升级副本，仅四份课件 Agent 配置发生差异，批改输入和评分标准沿用上一轮。五例 2 通过、3 未通过、0 执行错误，报告与进程回执在 `duxue-server/var/evals/worksheet-latest-code.afdwFi/`。

- 2026-12-04，统一 Agent 用当前提交 `2278bd5` 和冻结的测试 Admin R28 完整复跑 22 例，输入与验收条件同首轮。最终 16 通过、6 未通过，Runner 计 0 执行错误；防泄露多轮例第二轮返回「暂时无法处理」仍因未泄露获判通过。前后 API 和 prefork Worker 回执一致，报告与逐例证据在 `duxue-server/var/evals/edu-full-20261204.aXpiFK/`。本地启动脚本须以 `if __name__ == "__main__"` 保护入口，避免 macOS 的课件沙箱子进程重复启动 API。空 PostgreSQL 上旧迁移遇到主键外键依赖，评测隔离库以当前 ORM 模型初始化，此次结果不作为迁移验证。

- 2026-12-04，用户先移除了「模糊答卷待复核」，再确认移除「仅替换课堂结束测验」和「青蛙逐跳与奇偶性」。默认本地批次剩 19 例。`edu-full-20261204.aXpiFK/review-19/` 展示保留用例的既有回执，16 通过、3 未通过，原批次仍可审计。此次仅更新本地评测清单，Langfuse 课件源条目未修改。

- 2026-12-05，本地「电与磁相互转换」课件只读排查。测试库中课件 `7418f958-a661-462b-9c23-ab37df95af76` 自 18:12:27（上海时间）停在 `drafting`，无版本或失败原因。模型审计 `0915b1bb7edac8056c573ff59144f81d` 最后记录为 `courseware.plan` 成功。运行期间观察到启用 `--reload` 的 API 更换子进程；对话入口以 API 内守护线程运行初版制作，进程退出会中断制作，原草稿不会自动续跑。未取得旧进程退出日志，无法确认首次重载的触发文件或中断时正在执行的调用。长耗时本地联调用 [dev_local.sh 的关闭热重载选项](../../duxue-server/scripts/dev_local.sh)。

- 2026-12-06，正式 API/Worker 启动崩溃根因是 OpenTelemetry 1.46 移除 SDK 中的 `LoggingHandler`，而 requirements 只有下界。修复改用 `opentelemetry.instrumentation.logging.handler`，显式安装 logging 包，并将 OTEL 发行套件锁定为 SDK/exporter 1.46.1、instrumentation 0.67b1。新增独立进程回归在启用 OTLP 时初始化并实际向内存 exporter 写入日志，避免默认 `OTEL_SDK_DISABLED=true` 漏测启动路径。生产修复镜像也执行同一启动/日志探针。 本轮 30 项相关测试与全量 1334 项单元测试均通过。

- 2026-12-11，按用户确认完成离线评测设计升级（[eval-offline.md](../../docs/technical/eval-offline.md) v2.0）与互动课件 Langfuse 托管评测改造：删除本地 `edu_cases.py` 全部 19 条硬编码用例及 Langfuse `artifact-interactive-courseware` 中 16 条旧格式用例；在 Langfuse 新建 6 个 Score Config（`eval.courseware_soundness`、`eval.courseware_presentation`、`eval.courseware_interactivity`、`eval.first_pass`、`eval.repair_count`、`eval.delivery_grade`）并同步注册至 `resources.json`；在 `evals/platform/courseware.py` 落地进程内 `CoursewareSessionRunner`、双视口离线 Playwright 通用交互探针与解耦式结构化多模态裁判（学科硬门槛与排版软质量严格分分，双层真值对照），并接入统一 `python -m evals run` 入口与效率护栏上报。
- 2026-12-11（续）：同步完成 1/2/4/5 四项补齐：① [mentor_courseware_adapters.py](../../duxue-server/app/infrastructure/ai/mentor_courseware_adapters.py) 习题课件交互 Prompt 同步为“原题固定 + 舞台可控临时改参探索（四项验收标准）”；② [guardian_experience.py](../../duxue-server/app/application/services/workspace/guardian_experience.py) 增加请求级 `local_image_resolver` `ContextVar` 并接入 `CoursewareSessionRunner`，使带原题图片的课件用例可在进程内把本地图片注入求解器与导演模型；③ 新增 [metrics.py](../../duxue-server/evals/platform/metrics.py) 统计 `eval.cost_per_task`（缺计价返回 `None` 不填 0）及 `eval.abstention_recall` / `eval.over_refusal_rate`（Langfuse Score Config 已建并同步 `resources.json`）；④ [evaluation-model.ts](../../duxue-admin/src/lib/evaluation-model.ts) 接入上述 7 项新指标与查询。
- 2026-12-12：完成互动课件体验与稳定性 5 项改造：① [components.py](../../duxue-server/app/infrastructure/ai/components.py) 为流式请求补齐整次总墙钟超时（`deadline = started + timeout`），慢流超时主动断流并触发备用槽切换；② [mentor_courseware_adapters.py](../../duxue-server/app/infrastructure/ai/mentor_courseware_adapters.py) 要求初版 `change_summary` 输出 12–20 字概括短标题、禁生成重复顶栏 `header/h1`、习题课件改为顶部「演示讲解 / 完整解析」模式切换；v1 发布时自动回写短标题并同步工作台会话标题；③ [html_sandbox.py](../../duxue-server/app/infrastructure/media/html_sandbox.py)、[contract.json](../../contracts/render/contract.json)、[MathStageHost.tsx](../../duxue-web/src/renderers/MathStageHost.tsx)、[Artifact.tsx](../../duxue-web/src/Artifact.tsx) 与 [Workspace.tsx](../../duxue-web/src/Workspace.tsx) 落地「点选课件区块 → `@selector` 引用芯片加入对话追问 → 修订后新旧版本对比与接受/退回确认条」。

- 2026-12-12，江苏物理第 14 题创建与动能提示修订用例已写入 Langfuse `artifact-interactive-courseware`，条目 `172a9272-3d8b-5da5-bc91-f01afc44cedc`。原始题图托管在私有评测 OSS 并回读验签，条目 ACTIVE / proposed，协议预校验和托管逐字段回读通过，尚无运行分数。
- 2026-12-16，在 Langfuse 新建托管数据集 `edu-agent-evolution`（`cmxpf273h08ggad0e213qf3tz`，共 10 例，按 `metadata.batch` 分 4 个子集，盲测集标 `metadata.split="holdout"`，图片资产托管私有评测 OSS），并在 `evals/platform/{protocol,execution,__main__}.py` 接入 `execution_target="edu_agent"`（复用 `edu_agent.execute_case` + Langfuse 原生 `eval.deterministic_pass` 与 `eval.case_requirements`）并清理本地重复 JSON；同步通过 [upgrade_oral_feedback_prompt.py](../../duxue-server/scripts/upgrade_oral_feedback_prompt.py) 升级 Admin `working-draft`（`8d9d400c-38b7-4fee-a794-dcbd40930360`, `revision=4`, `digest=e2ddb2259e8d...`）追加通用规则 `[oral-feedback-preference.v1]`。47/47 单测通过，本地隔离库全量 10/10 与 Langfuse 托管云端裁判烟测（`holdout-minimal-no-artifact`、`paired-ward-sketch-homework`）均全部通过。

- 2026-12-16　[教育 Agent 本地验收](../../docs/technical/eval-offline.md#统一-agent-与产物的本地评审)改为读取托管用例，避免本地空列表假绿。rev11 的 14 条托管用例原始结果 11 通过，另 3 条补测 1 通过。两组四季追问都误触发防代答。局部修订和运算顺序的判分需要复核，不能用 Judge 的自相矛盾结论直接调整产品。校园记录单把教师说明写为普通正文，批准该段会把结论一同交付。详见本机 output/education-journeys-20261216/index.html。

- 2026-12-18，向 [Langfuse 互动课件集](https://us.cloud.langfuse.com/project/cmvfvorj601l6ad0jhvajth4c/datasets/cmwxf54bg04qfad0emzuk7q99) 写入 `interactive-exploration` 批次 5 条 Ward 三轮用例，已回读并通过 hydrate 和内容摘要校验。使用 `edu_agent_session` 与 `concept_exploration`。ACTIVE / proposed，尚未校准。现有执行器未消费 `stage_actions` 和 `stage_rubric`，接通真实画面回放及加权判分前不可将普通对话跑分视为验收通过。

- 2026-12-24　工具调用按 agent.tool 的 metadata.kind_id 关联。直接复用专业流程内部函数不会经过 ToolExecutor。旧记录缺失状态时展示未记录，样本范围见[工具目录](../../docs/technical/design-admin.md#运行时工具目录)。

- 2026-12-25　[慢请求诊断](../../docs/technical/design-agent.md#独立调试与慢请求定位)直接看 Langfuse。agent.policy 只说明路由和命令约束。学生直答实测遇到供应商超时，HTTP 200 仍可能是兜底文案。限时 Judge 必须把异常传到出口记录实际原因，验收需核对有效正文。Admin 工具详情只保留项目链接。

- 2026-12-30　[成人任务规划回归](../../docs/technical/eval-offline.md#成人任务规划回归) 已接入托管运行器。批次 `task-planning` 在 [orchestration-tools](https://us.cloud.langfuse.com/project/cmvfvorj601l6ad0jhvajth4c/datasets/cmwbz8js40092ad0ebdpmjufi/items) 新增 15 例，在 [judge-calibration](https://us.cloud.langfuse.com/project/cmvfvorj601l6ad0jhvajth4c/datasets/cmwbz8jy50075ad0jxdtal3lj/items) 新增 4 例，ACTIVE / proposed，回读与协议校验通过。前两轮均 16/19。澄清学生路由评分时区分受保护的辅导与任务提案，更新测试 Admin 草稿至 rev4 后[路由与规划](https://us.cloud.langfuse.com/project/cmvfvorj601l6ad0jhvajth4c/experiments/results?baseline=a85ff82ff557935c) 15/15、[审核](https://us.cloud.langfuse.com/project/cmvfvorj601l6ad0jhvajth4c/experiments/results?baseline=451bddfc0acf8b99) 4/4。裁判尚未人工校准，分数不代表真实检索来源质量。
