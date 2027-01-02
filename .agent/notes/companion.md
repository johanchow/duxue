# 陪伴入口

事实源：[domain-companion](../../docs/technical/domain-companion.md)。

## 目标

Ward 可见对话是 Companion 的 append-only 账本，统一走 `/companion/turn`。自由文本由模型提议 `planning` / `tutoring` / `reflection` / `unclear`。已有焦点时，跨场景切换须独立核查后才 handoff。

## 状态

- 已落地：消息账本、协议信封、确认卡、历史分页、按需看图、清空可见历史、场景切换核查、三选一澄清、按住说话。
- 流式增量不落库；只有通过检查的最终结果写入一条回复。
- `tutoring_messages` 未并入本账本。
- 2026-11-01 `help_offer` 为[目标协议扩展](../../docs/technical/domain-companion.md#522-关闭的-kind-清单)，未进入当前 v1 allow-list；送达必须遵循回复权和前台回执，求助策略由 Study 拥有。

## 决策

- 账本只记 `ward | companion` 的已接受输入和已校验最终回复。prompt、路由、Trace、未校验候选不进对话，也不用于 handoff 或 Memory。
- 业务数字每次从目标 Query 刷新。按钮只执行上一轮已启用、服务端签发的动作，过期 409，客户端刷新后不自动重放。
- `planning`：任务增删改查与排期。`reflection`：对自己经历的总结、回忆，以及基于这些经历谈以后。其余咨询、做题、举例、闲聊归 `tutoring`。听不懂或并列主动作不明才是 `unclear`。「我最近都在问什么」归 tutoring，不查历史原句。
- 已有 focus 且初次提议另一业务场景时才调用 `companion.scene-switch`。否决、非法输出或调用失败都留在原场景。无 focus、同场景续接、安全短路、已验证 UI 动作不做这次核查。
- `unclear` 带三项 `intent_choice`，且只能点当前 Thread 最后一条该回复。
- 无明确意图的图片：无焦点或焦点为 Planning 时进入 Planning；其他焦点下走澄清。
- 图片先停在输入区，随文字、语音或发送带出。只发图时请求正文用「请看这张图片。」，气泡不重复这句。
- 历史图按消息和附件序号按需读取：视口内缩略图，点击后原图全屏。
- 窗口：当前 Thread、排除本轮的最近 8 句、合计 2400 字、最多 8 张已授权图。读不出就告诉模型无法读取。系统自动追加的「先回到任务」尾巴不进窗口。监护人侧 `task_intake` 不读 Ward 窗口。
- 清空用历史代次。同一 `command_id` 重试不推进代次。原始消息、附件、Checkpoint、Trace、任务、会话和长期记忆都不删。
- 气泡：读学 AI 靠左可占满行；孩子靠右、最多三分之二行宽。ASR 先握手再鉴权；按住只出草稿，松手才交终稿。带图的 turn 客户端等待 90 秒。
- 上滑分页只影响展示。本地没有 Thread 时恢复该 Ward 最近有消息的 Thread。Ward 首页唯一 AI 入口是底部 VoiceComposer。

## 注意

- Ward 拍照提问曾在等回复时同时显示待发缩略图和消息里的原图。发送时在同一次界面更新中把本次照片从输入区移入气泡，发送失败时用该消息保存的附件引用重试。回归测试须覆盖回复尚未返回的时段。

- 2026-11-22 Ward 和 Guardian 共用[回复阶段协议](../../docs/technical/domain-companion.md#对话回复阶段)。导师节点进度可沿用图执行器监听。学生启发的起草和核对边界在 `run_tutor_turn` 内，历史执行快照的节点名称可不同，需在实际调用边界发阶段。流中的 Ward 命令使用工作线程自持的数据库会话，避免依赖鉴权会话的生命周期。

- 场景核查修不了无 focus 的第一次误分。核查不可用时会挡住一次真实切换。
- 清空期间在途回复、历史页和图片结果必须对上本地代次。
- 确认计划会关 Run 并新开 Run，指代仍读同一条对话。
- 本机代理指向无进程的端口时，语音识别会报暂时不可用。

- 2026-11-04 Ward默认安静，只有主动求助/查看历史才展开同一Companion对话；收起不清线程、不取消请求、不触发handoff。Challenge口述预览不写本账本，现有自然语言v2签发动作继续兼容。

- 2026-11-04 答疑内图标已复用Study只读挑战预览，保留对话。自然语言路径回归发现挑战后继续原题会新建Run，已增加服务端受控的原Run恢复引用，只在Sprint交互后恢复同Thread/Ward的paused Tutoring Run；不凭客户端引用恢复。契约归[Companion设计](../../docs/technical/domain-companion.md#答疑中的挑战插曲2026-11-04本轮待验收)。

- 2026-11-04 真机发现初路由能识别挑战但独立scene-switch因原题未结束而拒绝，导致明确挑战请求被当作答疑。scene-switch.system.v2允许保留原题的挑战/提醒插曲，仍拒绝仅估时和解题续答；真实模型红绿验证及可重复CLI见 `duxue-server/scripts/check_reminder_sprint_models.py`。

- 2026-11-21 答疑主图按发布边执行。灰度绑定既有 Run 的 graph_version，回放由执行器记录；改边回归须从真实入口验证可选数据读取和审核访问。设计见[答疑主图的执行与切换](../../docs/technical/domain-tutoring.md#13-答疑主图的执行与切换)。测试环境已验证发布、并发重放与回滚；物理手机接口和安卓模拟器界面证据见[验收清单](../specs/tutoring-json-execution.md)。

- 2026-11-21 Ward 语音输入与答疑朗读已实现，待真实童声和听感验收。原生润色可能吞掉孩子改口；导师、逐字引用及发音目标必须消费原始转写，整理稿仅用于学生气泡。两路 ASR 的计量及正文点读授权见[服务端设计](../../docs/technical/design-server.md#ward-实时转写与正式答复朗读)，播放器打断与指标见[端侧设计](../../docs/technical/design-app.md#3-提问转写与答疑朗读)。

- 2026-11-23 排查 trace `8003fa21614623ceda33dba0ca9e9344`（纯文字科普提问“说说美国的国家体制有什么特殊的地方？”）：`IntentProposal` 新增可选闭集字段 `history_image_ref`（`none | needed`，默认 `needed`）与 `thinking`（`default | off`，默认 `default`），`admin_bundle._intent_hints_contracts` 保持对旧 Admin 发布快照的兼容。仅当无本轮新图且无 `compare_previous_image` 时透传给 `TutoringWorkflow`，避免历史图片在纯文字续聊中重复触发 OSS 拉图与 `tutoring.image-target` 多模态调用。本地测试夹具 `companion.intent.json` 保持未改；已通过 `duxue-server/scripts/upgrade_companion_intent_hints.py` 与 `npm run config:import-upgrade` 写入 `duxue-admin-test` 工作草稿并回读核对（`draft_id=d152ad53-5086-43ca-8e7c-002316801a55`，`revision 10 -> 11 -> 12`，`revision 12` 移除历史 `reflection`/`planning` 冗余说明并补充 3 个紧凑正反示例，Prompt 长度由 `1650` 缩至 `816` 字符，digest `5ad2582b49ce44d7eb86b2e15f008bda163df2a96d13bb7278a9596ee0d5d126`，仅变更 `agents/companion.intent.json`，未发布生产）。

- 成人直接发起操作，Ward 每轮按当前输入决定教学保护；断线恢复最终结果。目标契约见[对话领域](../../docs/technical/domain-conversation.md)与[Agent 设计](../../docs/technical/design-agent.md)。

- 2026-11-28 逐轮保护实施中。真实回复可能由旧答疑出口兜底，即使答疑正确也要单独核对每轮路由 trace 的 teaching_policy。测试草稿版本、评测和 Android 验收见[实施清单](../specs/ward-turn-homework-policy.md)。

- 2026-11-28 双端按账户管理多对话。Ward 客户端只在选中线程内翻页，每次首次发送先取得线程 ID，切换时隔离迟到的 UI 更新。成人问答写回原线程前复核版本，已保存课件用来源回复的稳定 ID 关联。两类保存资产均可在删除来源对话后重开。

- 2026-11-29 Web 乘法竖式只读排查：用户这轮产物 `16b07afd-ee16-42a4-8e7f-6fb14f69b819` 类型为 `interactive_courseware`，v1 落库仅有 s4/s5，v2 仅有 s4。初版审稿修复直接用返回步骤替换全文；局部修订的 `_prepare_steps` 只遍历新返回步骤，均存在丢失未修改步骤的路径。v1 geometry_2d 的 text/color、坐标数组与线段字段不符合 Web CountDiagram 协议；v2 新增 animations 也不在 Stage 支持范围，实际只能读 static_fallback_text，不能称为动画已交付。初版修复后未二次审稿、修订路径未调用 judge，仍可按 baseline.confidence 标 verified，核验状态不代表教学/交互有效。固定编辑器交接文案来自 selected_skill；Web 已自动提交课件却继续回显旧交接回复，启动又自动打开最近历史（该线程已有46+39测试），会造成未发消息也看到提示的观感。以上缺陷待修复；未修改历史消息、版本或 Admin 配置，浏览器工具因环境 sandboxPolicy 错误未能连接，本轮证据为真实业务库、Langfuse 与源码。
- Android 真机验证了 Ward 语音新建两页绘本、指定页修改、撤销重做及冷启动重开。绘本页面块 ID 跨版本稳定，每个新版本保留完整快照。专注提醒按账户查正在进行的挑战及未完成题，作业代写判定先于绘本生成。流程和验收明细见[进行中清单](../specs/conversation-artifact-journeys.md)。

- 2026-11-28 双端发送与断流恢复协议见 [Conversation §4.2](../../docs/technical/domain-conversation.md)。Sprint 偏题提示复用本轮意图模型的 `off_sprint_topic` 和当时的挑战 ID，执行前复查挑战仍活跃。与当轮教学保护各自判定。

- Ward 绘本的来源对话在迁移 46 改为带索引的 UUID，跨域可见性仍由应用查询检查。后续写侧合并与旧流程退场见 [工作台验收清单](../specs/edu-workspace-delivery.md)。

- 2026-11-28，Ward 同轮意图同时提供教学策略、创作意图与可选的 Study 控制提议。下一条消息重新判断；仅发起 Sprint 的明确确认可开启挑战。成人批改及备课的核验门禁检查独立求解结果和交付题目的对应关系，低置信逐题保留人工复核标记。

- 2026-12-01，成人 Agent 跨技能追问曾因普通回复没有生成新的续接令牌而漏掉刚推荐的曲目。线程回归需覆盖“领域讲解 → 普通推荐 → 回到讲解”，分别断言规划输入和领域窗口。窗口契约见 [Conversation 设计](../../docs/technical/domain-conversation.md)。

- 成人创作验收须走 Guardian Web 代理实际下载，再打开文件检查内容。API 集成回归位于 `test_adult_creative_delivery.py`，其中浏览器用例在 Web 构建后以 `CREATIVE_WEB_E2E=1` 启用。插画任务先持久化并在提交后投递，未知供应商结果停止自动重发，需保留用户可见失败原因。

- 2026-12-02，已撤回图片区域跨 Skill 引用试点。测试 Admin rev19 的配置摘要与试点前 rev7 一致，既有按需切图工具继续沿用。


- 2026-12-02，Guardian Web 的历史卡片可打开交付时的产物版本。互动课件修订回执随产物 CAS 更新，刷新和切换对话从原线程恢复。契约见[产物工作区设计](../../docs/technical/domain-artifact-workspace.md#32-异步创建与局部修订时序图由-eduagentorchestrator-驱动本域与-problemsolving-零直接依赖)。真实两页批改联调触发一处既有判定矛盾，正确作答被标为需订正，而解释认为一致。工作台摘要按实际批改单统计，判定质量问题保留在[验收清单](../specs/guardian-web-artifact-workbench.md)。

- 2026-12-02，Guardian Web 对话用左右气泡区分发言者，产物右上角菜单承载版本、保存和导出。验收时确认「追问老师」来自 MathStage 课件的 `MathStageBridge.ask`，会将预设问题填入对话框并退出授课状态，已有草稿和材料保留。相关检查见[工作台验收清单](../specs/guardian-web-artifact-workbench.md)。

- 2026-12-02，按体验反馈移除 MathStage 预填问题入口，旧版按钮在沙箱渲染时隐藏。主输入框明确标出「修订当前产物」与「普通对话」，切换保留草稿。验收见[工作台清单](../specs/guardian-web-artifact-workbench.md)。
- 2026-12-05，本地 Guardian 请求查看荔林小学实拍图，Planner 转入创作并生成待渲染的示意插画占位。详情接口 200，产物 v1 只有一个未绑定图片的 `illustration` 块，媒体状态仍为 `queued`。对话用了通用交付摘要，误把占位块计作可审阅内容。诊断这类反馈时应同时核对 Planner 路由、实际素材和媒体状态。我的资源库只显示已保存产物。

- 2026-12-06 成人创作新增 MP3 朗读资产。意图和配音风格经创作 Prompt 判断，代码校验同账户真实资产。对话媒体在产物生成后从版本块生成，固定到该版本。创作内层本轮工具结果与历史摘要分开，避免修订把上一轮的成功状态误当作已重配。交付与导出契约见 [ArtifactWorkspace 设计](../../docs/technical/domain-artifact-workspace.md#七多模态教育材料扩充架构目标演进)。

- 2026-12-06 创作舞台打开后默认保留普通对话入口，用户可显式切换到「修订当前产物」。修订候选缺少定位时，给作者标明缺失的候选块序号与现有合法 ID，再试后仍无法定位则保留原版本，返回面向用户的提示。

- 2026-12-07 排查正式环境 09:48 互动课件（trace `6edecb6243c63114f5063c879ef47fbb`）：从带图答疑转做互动课件时，`requested_skills`/`skill_hint` 直达路径跳过 Planner 直接把 5 字短句 `"解答这个题"` 与空附件传给 `create_courseware`，且历史投影原本剥掉了历史图片引用；下游 `stem-extract` 返回 `needs_student_confirmation=true` 后也未阻断，硬造课件并标 `verified`。已在 Application 层 `app/application/agent_entry/handoff_context.py` 统一收口线程历史投影（保留脱敏 `image_refs` 与请求内受权映射 `authorized_history_images`）与跨技能 Handoff 解析：`SkillChoice` 新增 `source_image_refs` 并将 `sub_goal` 上限扩至 2400（兼容历史 Admin 快照），直达路径存在前文时走锁定目标技能的轻量 Handoff 解析并按白名单装配历史图片；`interactive-courseware` 准备阶段对 `missing_problem_context` 立即 fail-fast 为 `problem_context_missing`；Web 失败卡片同步引导补充题目。Admin 线上/测试草稿的 `edu.skill-planner` Prompt 与 Schema 需按 `scripts/upgrade_edu_workspace.py` 导入发布后对自由对话路由生效。

- 2026-12-12 Guardian Web 课件工作台交互修复三项：（1）新增 `/chat/[threadId]` 动态路由并与 `Workspace` 通过 `history.pushState/replaceState` 及 `popstate` 双向同步，不卸载组件即可保留消息缓存与在途流式响应；（2）课件聚合根新增 `accepted_version_no` 与幂等 CAS 端点 `POST /guardian/courseware/{id}/accept`（复用 `edu_artifacts.payload` JSONB，无需建表迁移），点击「接受修改」持久化后刷新不再复现修订条，且低置信版本徽章如实转为 `人工已确认`（不伪装 AI `已核验`）；（3）互动课件打印/PDF 视图改为讲义排版（原题含原图 + 核心思路 + 完整解析 + 参考答案，移除沙箱首屏截图与重复工作台页头/修订日志），`GET /guardian/courseware/{id}/photos` 支持未保存课件回退读取 `attachment_keys`，打印前临时设置 `document.title` 为 `<标题>-v<版本>-<短ID>` 生成专属 PDF 文件名。

- 2026-12-13，PR #147 的 Guardian Web 浏览器回归在「待人工复核」状态上触发 Playwright 严格模式，屏幕徽章和打印讲义均有该文案。测试按显示区域分别断言，已在本地复现并通过 Chromium 回归。

- 2026-12-15，教师旅程与发卷后修订边界见[交付 PRD §3.8](../../docs/product/prd-artifacts.md#教师出题组卷或制作作业导出-pdf批改与授课)。通用 Agent 的[产品边界](../../docs/product/ARCHITECTURE.md#产品边界)优先于专项案例，跨产物复用见[交付 PRD §四](../../docs/product/prd-artifacts.md#四资源基线什么值得成为-eduartifact)。

- 2026-12-15，[系统抽象图](../../docs/product/ARCHITECTURE.md#教育通用-agent-系统抽象图)按产品职责分层。修改图时从同目录 edu-agent-map.json 生成交互图并更新预览。

- 2026-12-15，通用概念唯一归属见[产品架构 §三](../../docs/product/ARCHITECTURE.md#教育通用-agent-系统抽象图)，跨对话与跨版本行为见[产物复用验收](../../docs/product/prd-artifacts.md#产物的独立使用与复用验收)。

- 2026-12-15，交付 PRD 按[九类教育需求](../../docs/product/prd-artifacts.md#三典型教育需求与通用能力验证)组织，新增[未预设需求验收](../../docs/product/prd-artifacts.md#82-未预设需求与中途转向)。案例编号不用于 Agent 路由。

- 2026-12-15，基于 `ab6904c` 的[教育通用 Agent 架构演进方案](../../docs/technical/topic-edu-agent-evolution.md#五阶段技术路线)按五阶段组织，仍为评审稿。实施前按对应领域契约核对，不将建议视为已上线能力。
- 2026-12-15，五阶段的[领域归属与契约索引](../../docs/technical/ddd-overview.md#五阶段演进的归属目标设计)沿用现有领域。评审时从索引进入各领域目标设计，运行回执、引用和交付接口的实现状态须另行核验。
- 2026-12-16，第一阶段实现及未覆盖范围见 [Conversation](../../docs/technical/domain-conversation.md#第一阶段实现边界)。验证复用技能要同时检查独立成果 ID、回执重放与 Admin 规划提示，旧提示曾禁止再次选中已成功的技能。
- 2026-12-16，第二阶段[显式引用](../../docs/technical/domain-conversation.md#第二阶段显式引用)已验收。复现跨对话问题优先检查[版本与片段定位](../../docs/technical/domain-artifact-workspace.md#第二阶段材料读取与来源)、本轮摘要和来源对话代次。学生临时作品还需检查清空边界。空引用不能改变旧回执摘要。
- 2026-12-16，第三阶段[受众交付](../../docs/technical/domain-artifact-workspace.md#受众交付接口)与[双端切换](../../docs/technical/ARCHITECTURE-frontend.md#多端交付与权限切换)。排查泄露时用共享样例同时检查响应、无障碍树和最终 PDF。关闭参考答案仍可能打印个人作答与教师备注。仅含 viewBox 的 SVG 放入自适应行内容器时实测宽高均为 0，离线转图要给出明确宽度。真实代理下载回归在 Web 构建后启用 CREATIVE_WEB_E2E=1。
- 2026-12-16，第四阶段[片段组合和定向修订](../../docs/technical/domain-artifact-workspace.md#第四阶段实现边界)及[双端选区](../../docs/technical/ARCHITECTURE-frontend.md#成人文档局部修订)。旧命令会忽略未声明的目标字段，测试应同时验证目标进请求摘要和旧回执可重放。媒体展示 URL 随版本变化，比较修改范围时核对资产标识，未改内容从存储快照取回。回归入口见 `test_adult_creative_delivery.py`。

- 2026-12-16　学生裁剪和搜图要走[学生端只读结果审核](../../docs/technical/domain-conversation.md#第一阶段实现边界)。附件复核要在真实 storage.read_bytes 边界计数，替换图片解析函数会绕过已有的请求缓存。局部修订提交时重新加锁校验版本。交付轮询的[图示缓存与复核边界](../../docs/technical/domain-artifact-workspace.md#受众交付接口)须同时验证冷启动并发与渲染期间数据库连接已释放。

- 2026-12-16　[教学闭环](../../docs/technical/domain-tutoring.md#以学生理解证据为驱动的教学闭环)与[行动提议](../../docs/technical/domain-conversation.md#行动提议与执行授权)为目标设计。实时回复不等待异步评估，评估截止于学生反馈。高成本行动只接受结构化授权，旧推荐卡片仅作兼容。历史窗口映射单独修复。

- 2026-12-16，Ward 主决策的历史取自 recent_utterances 的 author/text。用同一真实会话两次请求验证，不能只测模型适配层。学生提交后再订正，提示和尝试的增量必须与重开的初始计数比较。异步评估还需取最近实际反馈，避免把中间回复提供的推理归给学生。边界见[教学闭环](../../docs/technical/domain-tutoring.md#以学生理解证据为驱动的教学闭环)。
- 2026-12-16，脱式复算应与批量执行共用一个实现。短路比较会把前一步错误、后一步无法解析的转写误判为已核验错误。图片补读不能挤掉反馈生成的最后一次调用。见[连续图片与逐题核验](../../docs/technical/domain-tutoring.md#连续图片与逐题核验)。
- 2026-12-16，部分图片核验的范围提示和逐项正文共用 1200 字上限。先预留提示长度，超限时优先在附近的完整条目或句末截断并标省略号，避免只剩计数。回归覆盖刚好装满、仅超一字和多条反馈。
- 2026-12-16，图片复核不能只用题号去重。同一分组标题可能有多个不同原式，同一行也可能同时出现在 questions 和 arithmetic_rows。Probe B 的原图复测还发现原式被重复放进 submitted。判定前对齐转写，补读返回旧候选时同步恢复对应记录。边界见[连续图片与逐题核验](../../docs/technical/domain-tutoring.md#连续图片与逐题核验)。
- 2026-12-16，提交作答后收到的普通反馈也可成为下次纠正的基线。测试须在入队前创建 reply，不能先拿 guide 入队再改类型。关闭评估时在查询反馈前退出。
- 2026-12-16　[独立成果与受众交付](../../docs/technical/domain-artifact-workspace.md#受众交付接口)回归需要同时覆盖单选中间段和多选整块。给每段直接冠标题会导致打印重复，复核时保留上下文，交付时只在该块首个入选段显示。普通正文标题不参与授权判断。
- 2026-12-16，成人端多图片上传与批改上限在服务端、Guardian Web（含 `/api` 代理白名单 `images/[0-7]`）和 App 统一提至 8 张，App 相册支持 `pickMultiImage` 一次多选；Guardian Web 资源库新增 URL 驱动的纯 Delivery 播放队列（`?delivery=<id>:<ver>,...&index=<n>`），刷新页面或打开链接仅保留队列与位置，切换条目时保持投屏受众，`saved_artifacts` 只读投影补出当前 `version`。

- 2026-12-16，[资源库连续讲解](../../docs/technical/domain-artifact-workspace.md#资源库连续讲解)按版本隔离复核与揭示进度。投屏切换不能重置到教师模式。复选框与标题点击区要分开，绝对定位会挡住资源卡片。回归入口为 Web 的 `npm run test:browser` 和服务端带认证代理的交付测试。
- 2026-12-19，LiveTalk v3.2（[topic-live-talk.md](../../docs/technical/topic-live-talk.md)）：`edu-talk-plan` 拆出 `clarify`/`ready` 条件分支并改用专用 `edu.talk_plan.context`；`TalkPlan`/`TalkBrief` 新增 `language`、`role`、`review_instructions`、`speech_rate`（5 档：`0.75x/0.9x/1.0x/1.15x/1.3x`），入房由 `assemble_realtime_system_prompt` 按 5 区块结构化装配（含关键指点写面板提醒与 4000 字材料截断），Web 通话页采用极简底部主控（静音 + 实时 `updateTtsSpeechRate` 语速 + 结束）加右上角计时与「更多」抽屉（字幕/手动发言/切麦）。踩坑：`proposal()` 重试必须从当前生效 Admin `output_schema["properties"]` 取 `required_output_fields`，不可直接用 Python `model_fields`，否则新代码遇旧 Admin 快照的 `additionalProperties: false` 会二次 `contract_error` 死锁；Admin 升级脚本见 `duxue-server/scripts/upgrade_live_talk_plan.py`（需重启 8011 `agent_admin` 后执行）。

- 2026-12-17　[产物表现层](../../docs/technical/design-server.md#产物表现层)接入课件和独立 SVG。测试 Admin 工作草稿 rev2（`4b1373aa26ea`）仅修改四个创作与修订 Prompt，已回读、预检，未发布。部署时先更新 Server，再发布对应配置，避免旧渲染器拿到无法解析的变量。回归时要覆盖预跑与最终沙箱的一致性、主题变更后授课复核失效、图示缓存和不可变源内容。Homebrew 的 libpq 与 PostgreSQL 工具混用可能导致 initdb 失败，集成测试可将同一套 PostgreSQL bin 目录放在 PATH 最前。
- 2026-12-17　[DDD 分层图](../../docs/technical/ddd-overview.md#五layered-architecture-map)已区分编辑预览和授课复核的表现层调用时机。新增技术层时同步检查分层图和阶段职责表，领域清单按业务边界维护。
- 2026-12-17　[通用教育互动创作](../../docs/technical/topic-mathstage-interactive.md)已合并入主专题文档（含 DDD 分层架构图与各层边界），原 v2 独立草案已移除。
- 2026-12-17　Ward 端 ASR 接入会话上下文与 K12 轻量后置纠偏：`VoiceTranscriptionService` / `VoiceComposer` 在 `/ws/asr/transcribe` 首帧透传 `thread_id` 与 `k12_correction`，服务端 [asr_context.py](../../duxue-server/app/infrastructure/ai/asr_context.py) 校验归属后保留首轮 2 条题干及最近 3 条对话作为语境（防止长对话挤掉原题），并支持可选 `ASR_VOCABULARY_ID` 透传与 2.5s 超时降级；禁止纠偏层脑补原文未提及的图形名称或答案。Android 真机复测已验证带负号坐标与地轴倾角术语纠偏生效，服务端 `test_asr_context.py` + `test_e2e.py`（10 passed）及 Flutter `app_ui_test.dart` + `models_test.dart`（77 passed）通过。
- 2026-12-17　[MathStage v2 评审](../../docs/technical/topic-mathstage-interactive.md#四内容依据contentbaseline与科学实验可靠性边界)将任务保护与科学核验分别判定。现有绘本已复用产物和版本表，迁移重点是统一命令及阅读入口。追问用一次性宿主快照，不以交互次数推断理解。
- 2026-12-17　[MathStage 共享状态](../../docs/technical/topic-mathstage-interactive.md#52-追问时由宿主按需拉取一次快照) 已接入公转 SVG 检查和 Web / Flutter 按需追问。成人课件根记录可能没有 source_thread_id，校验当前可见对话的真实回执。Web 工作台版本取 number。Ward 只读交付须有已批准版本，创作侧尚未签发。测试 Admin 工作草稿 9a596216-8211-4635-a75c-246dba625823 rev 3，运行时预检摘要 a8c56adb7c74，未发布。
- 2026-12-17　[Ward 互动自由探索](../../docs/technical/topic-mathstage-interactive.md#61-规划前分流保护范围rolepolicy)已接入学生版本审批，取代上条的未签发状态。测试 Admin 同一工作草稿更新到 rev 4（a039e28173b9），未发布。保护中的任务仍走辅导。快照须对应可见来源消息，清空对话后已保存作品可重开但不能沿用原对话追问。学生修订原始请求和成人求解缓存都不能留存当轮读数。
- 2026-12-17　真实模型生成公转示意约 98 秒、放大地球修订约 19 秒，隔离 Chromium 验证两版 phase=137 且地球半径 19→24。模型追问读出 137°，代写请求被拒。模拟器仅验到学生绑定页，未接 Android 真机，完整真机验收待补。
- 2026-12-17　Android 真机 Ward 五项互动探索（405d000、测试 Admin 草稿 rev 4，a039e28173b9）。五项均经语音生成并打开，约 77–111 秒。用相同版本回放，楞次定律作品把电流正负直接当磁铁运动方向，翻转 S 极后解说相反；导数将 0 夹到 0.004 却显示 0.00，且 unit 单位导致 px/dx 未被登记。平抛 12 组同高同落，内接矩形 4×3 最大面积 12。遗传实验真机问画面能读目标 500 株，读不到实际紫花 362、白花 138。后续需验证关键状态变化与解说的一致性、零值边界及可读观测量。
- 2026-12-18　[Stage Observation v2 与五组实验](../../docs/technical/topic-mathstage-interactive.md#83-长期回归样例与验收基线)（原 `topic-mathstage-learning-reliability.md` 已于 2026-12-20 合并入主专题并删除）。Android Chrome 真机快照 + 隔离学生 API 追问已读到遗传实际样本及导数未定义。原生包安装被系统取消，Flutter 仅分析和自动测试。两次生成均漏检楞次定律动态解说，作者对照只能证明采样关系。测试草稿 rev 4 未改，实验配置增量与脱离业务库的样本在本地 duxue-server/var/stage-experiment-20261218/（忽略提交）。部署先升级沙箱。

- 2026-12-18，测试草稿 rev9 学生端 Three.js 四季试做。首个自动公转作品的 phase 在 360° 回绕 0°，沙箱只测端点会误拒，手动中间值可变。第二个作品通过审核但春秋分两半球同季，原生修订后四个节气与零倾角已在 Chromium 复测。快照能读 0°，追问却误称晨昏线与地轴重合。仅本机预览 duxue-server/var/seasons-preview/globe-v2.html，未发布。

- 2026-12-18　[LiveTalk 专题](../../docs/technical/topic-live-talk.md)设计评审。IMS 的启动实例与生成入房凭据是两种 API。选定模型、地域和 SDK 组合后，先实测工具下发及录音回调，再冻结通话契约。Ward 实时语音若绕过逐轮教学门禁，首轮试点仅开放成人测试。
- 2026-12-18　[LiveTalk 契约复核](../../docs/technical/topic-live-talk.md#五关键数据契约摘要)。[IMS 逐句与整通回调](https://help.aliyun.com/zh/ims/user-guide/agent-callback)结构不同，问答可共用sentence_id，去重需区分角色和音频对象。Ward 保存 creative_work 会触发创作足迹，口语复盘需隔离。
- 2026-12-18　[LiveTalk v3 设计](../../docs/technical/topic-live-talk.md)取代前述成人限定试点建议。场景和评价由目标驱动，首期单实时 Agent 共用语音与文字上下文。面板双向能力与发言权按[组合验收](../../docs/technical/topic-live-talk.md#六验证顺序与验收条件)核实，现有全局角色策略未改。
- 2026-12-18　[LiveTalk 首轮接入](../../docs/technical/topic-live-talk.md#七首轮实现与联调入口)。准备与复盘走测试 Admin，未配置语音时允许预览。参考插件会记录 RTC Token，移动端改用自维护桥接。真通话、手动发言时长、工具触发和录音授权以[验收清单](../specs/live-talk.md)为准。
- 2026-12-19　LiveTalk Web 的 RTC 入房可早于 agentDataChannelAvailable。SDK 2.10.7 在 enablePushToTalk 返回失败前就会更新模式并静音。应先订阅当前引擎的数据通道就绪事件，之后才允许切换，仍须等 pushToTalkChanged 才能开始发言。
- 2026-12-19　[级联面板协议与实测](../../docs/technical/topic-live-talk.md#73-级联工作流的面板文字)。上海 IMS 控制台提供的中文方括号与在线文档样例字符不同，使用控制台实际配置。板书和口语可能共用同一个 sentenceId 并以空字幕结束，不能只读取最后一条。
- 2026-12-19　[实时对谈聚合](../../docs/technical/domain-conversation.md#21-aggregate-map)与线程按 ID 关联。确认和补充都校验预览版本，推理期间释放锁，推理返回后重读。通用 artifact.get_view 读取复盘也须检查原线程、清空版本与可见历史，不能只检查 owner_id。
- 2026-12-19　[开场与音频状态](../../docs/technical/topic-live-talk.md#开场与音频状态)。IMS 不会因系统指令要求先问候就主动启动一轮。对谈准备 Agent 先确定谁开口，将可选 greeting 随约定冻结。Web 实测须保留自动播放限制并核对实际媒体元素，不能单凭 RTC 入房或收到字幕判定有声。

- 2026-12-19　[IMS 端到端语音试用与回退](../../docs/technical/topic-live-talk.md#74-ims-端到端语音试用)。分别验证语音应答、纯文字触发与会前指令遵循，不能从 RTC 接通推断三者都生效。
- 2026-12-20　[IMS 无声通话排查](../../docs/technical/topic-live-talk.md#74-ims-端到端语音试用)。按实例从单通详情核对实际智能体和工作流，应用凭据调用 DescribeAIAgentInstance 返回 403 时可用控制台查询。
- 2026-12-20　[Web 采集对照](../../docs/technical/topic-live-talk.md#web-采集对照)。开发环境的音频诊断入口直接显示在会前目标下方，默认关闭。真实会前配置配合合成英语可收到回复，SDK 音量峰值与下行累计能量要结合发言和静音时间一起看。

- 2026-12-20　[MathStage 交互规划](../../docs/technical/topic-mathstage-interactive.md#41-两层交互规划与导航)的点击声明应放在控件实现之后，避免先写的 ID 与实际图元脱节。SVG 离散分组的包围盒中心可能落在其他对象上，回放需命中可见子图形。测试草稿已恢复原内容，启用前按[配置入口](../../duxue-server/agent_specs/README.md)同步执行器及消费进程。
- 2026-12-20　`/v1/agent/turns` 触发课件修订（`revise_courseware_from_turn`）禁止向 `submit_and_dispatch_revision` 透传 `conversation_id`：否则 `pg_courseware._record_revision_request` 会在回合内自增 `conversation_threads.version` 并写入重复回执消息，导致 `guardian_experience.py` 提交本轮回复时触发 `409 conversation changed during generation` 自冲突。仅独立 `POST /guardian/courseware/{id}/revisions` 入口走 `conversation_id` 回执写入，Agent 回合统一由 `guardian_experience.py` 提交消息。
- 2026-12-20　`interactive-courseware` 补齐显式条件 `grounding` 节点与 `courseware.plan.output.v5`（`grounding_mode: "problem_solving" | "principle_demo"`，兼容 v1/v4 存量包）：`plan` 先判是否需要 `ProblemSolving`；无题面原理探究跳过重型求解直通 `author`，附带原题图片（`attachment_keys` 非空）代码层强制走 `grounding`，学生自由探索永不走成人求解器。升级脚本：`scripts/upgrade_mathstage.py --grounding`。导入测试草稿前须先重启 8011 端口 `agent_admin` 校验服务再跑 `config:import-upgrade`。
- 2026-12-20　[MathStage 条件求解与两层规划](../../docs/technical/topic-mathstage-interactive.md#22-主-agent-与-admin-workflowinteractive-courseware)已合并在测试草稿 rev 37。原始称象样本的 `data-tex` 漏引号吞入脚本，单补引号即可恢复交互。遇到死滑块先核对原始 HTML 和脚本初始化。首次沙箱开启共享修复窗口，复测不续期。Admin 草稿回读、API 热重载都不能证明常驻 Celery Worker 已加载新 Python 代码。重启本地调试栈时需包含默认队列 Worker。验收见[记录](../specs/mathstage-interaction-paradigms.md)。
- 2026-12-20　称象 v2 的方向、尺度与读数错误已并入[MathStage 专题的科学核验方案与 7 组三态回归](../../docs/technical/topic-mathstage-interactive.md#五可靠性科学核验与通过率提升体系)。只验等重恢复会漏掉方向反转。
- 2026-12-21　[MathStage v4 演进设计](../../docs/technical/topic-mathstage-interactive.md)评审待验证项。估算 Author 耗时应区分正文 token 和含推理的总输出。母版复用需核对可变参数组合与新增话术，完整解析提前展示仍受角色权限和内容审核约束。
- 2026-12-21　[MathStage v4 演进设计](../../docs/technical/topic-mathstage-interactive.md)原型评审注意事项。区分母版证据复用与新增话术审核、单次送审帧数与整课必测状态数。旧沙箱点击、控件和数值检查可能分别重载，跨重载画面不能直接当作一次连续操作。
- 2026-12-21　[MathStage v4 Phase 1+2](../../docs/technical/topic-mathstage-interactive.md)已落地（120 passed）：（1）沙箱新增 Pillow 多态对照连环图（`storyboard_data_url` + `frame_labels`）透传独立审稿，`courseware.review.output.v2`（`ScientificReviewResult`）保持 opt-in 不改旧快照指纹，`scientific_status=="failed"` 硬阻断且严禁错误截图/摘要降级交付，`insufficient_evidence` 禁标 `verified` 且禁学生交付，固化 6 组三态回归及 `--v4-review` 幂等升级脚本；（2）新增离线 `vendor/mathstage-shell.js`（单层 iframe 工程护栏 + `__DX_STAGE_STATE__` 桥接以对接 `data-dx-checks`，因动态创建的控件不在静态 HTML 解析清单内）、`vendor/mathstage-kit.js`（y 向上世界坐标、`kit.undef`/`kit.pending` + `NaN`/`Infinity` 故障硬阻断）与曹冲称象 6 阶段黄金母版 `stage_templates.py`（Pydantic 联合参数可达性校验 + 三类变更分级）。
- 2026-12-21　Guardian Web 打开非 `creative_work` 产物（如 `lesson_pack`、`grading_report`、`interactive_courseware`）时，`Workspace.tsx` 原本 `setEditing(next?.artifact_type !== 'creative_work')` 会默认把主输入框锁进「修订当前产物」模式，导致用户在讲义打开后说「我要做成动态课件」时绕过 `/v1/agent/turns` 直接调 `POST /v1/artifacts/{id}/commands`（`action: "revise"`）原地修订旧讲义。已统一收口为 `defaultEditingOnArtifactOpen` 返回 `false`（打开任意产物默认保留「普通对话」，仅显式切换或点选局部区块/段落时进入修订模式），回归覆盖 `duxue-web/tests/composer-mode.test.ts` 与 `duxue-web/tests/browser.mjs`。
- 2026-12-21　[MathStage v4.2 Phase 3](../../docs/technical/topic-mathstage-interactive.md)已落地（服务端 125/125 passed + `ruff` 0 errors，Web 37/37 passed + `tsc` 0 errors）：（1）对外保持单一 `interactive_courseware`，对内引入与 L1 正交的一级 `teaching_mode`（`problem_walkthrough` | `concept_exploration`，`courseware.plan.output.v6` opt-in 不改旧快照指纹，修订默认继承）；（2）服务端 `MentorCoursewareQueryService.get_view` 透出干净 `problem_source`（禁将含制作指令的 `prompt_text` 当原题），Web 屏幕预览新增可折叠宿主原题卡（复用 `/photos` 且折叠/看图不卸载 iframe）；（3）`StageShell` 落地讲题壳（顶栏三视图 + 自上而下累积推导 `currentStep`/`revealedUntil` + 切问保留进度 + 按需独立拓展与状态隔离）及 `StageKit.timeline` 轻量时间调度；（4）沙箱线上轻量核验新增**假滑块拦截**（隔离滑块自身标签比对外部文本与画布）、`timeline.seek` 中间帧采样 + 短播放烟测、探索拒纯翻页对称规则；（5）彻底下线高失败率的 LLM 手写 `data-dx-path` 协议（AI 制作课件、平台自动探测控件外部画布/读数变化与采连环图、独立 Review 裁决教学与科学正确性），`scripts/upgrade_mathstage.py --v4-phase3` 同步清理 rev 37 冲突旧指引并移除 `data-dx-path` 要求。
- 2026-12-21　修复两处实测展示缺陷：（1）离线 KaTeX auto-render 原本只挂 `window.renderMathInElement`，部分模型生成的课件写 `if (window.katex.renderMathInElement)` 命中 `undefined` 后回退到手写 `innerHTML.split` + `textContent`，把 `<div class="step">` 原样渲染成纯文本；已在 `html_sandbox.py` `_KATEX_AUTO_RENDER_INIT` 补齐 `window.katex.renderMathInElement = window.renderMathInElement` 别名（连存量课件动态重渲染即自动修复）；（2）`DeliveryView.tsx` 全屏授课模式（`direct`）原本只有「退出全屏」按钮导致原题不可见，已在右上角悬浮栏补齐「查看原题 / 收起原题」按钮与悬浮原题卡浮层，不卸载 `MathStageHost`。
- 2026-12-21　MathStage 提速与壳画切流落地（58 server tests + 38 Web tests 全绿）：（1）`TemplateDualModeInteractionPlan` (`plan.output.v7`) 新增可选 `template_id`（`buoyancy_caochong`），`mathstage_workflow.py` 命中黄金母版后直接调用 `assemble_template_html` 跳过 70s Author 吐字、进入沙箱与审稿秒出；（2）新增 `courseware.author/author-fast/revise.output.v4`（`ShellHtmlDraft`/`ShellHtmlRevision`），`runtime_libs` 正式开放 `kit`/`shell`，`draft_initial` 无条件注入 `PRIMITIVE_DOCS["kit"|"shell"]` 并引导优先用 `MathStageShell.mount` + `MathStageKit`；（3）`draft_revision` 与 `courseware.revise` 强化局部 `patches` 优先、结构性重写兜底；（4）`CoursewareProblemCard` 在 `drafting` 期间一旦 `hasVerifiedSolution` 变为 `true` 自动展开已核验结论。
- 2026-12-21　防配置静默漂移与去 opt-in 纯净化落地：（1）`app/agent_specs/mathstage.py` 定义 `LATEST_CONTRACTS` 与 `detect_contract_drift`，`ReleaseRuntime.accept` 加载落后配置时强制打 `WARNING [config-drift]`，`/internal/agent-admin/validate` 显式返回 `contract_drift`；（2）`mathstage_workflow.py` 在 OTel/Langfuse span 写入 `courseware.teaching_mode` / `grounding_mode` / `template_hit` / `template_id` / `used_shell_kit` / `runtime_libs` / `plan|author|review_contract`；（3）清理 `mentor_courseware_adapters.py` 中 `plan_primitives`/`draft_initial` 的历史 opt-in 兼容分支，始终执行最新路径；（4）`duxue-server/AGENTS.md` 固化激活检查红线。
- 2026-12-21　`StageKit` 几何/物理原语与按错误类型分流修复落地：（1）`vendor/mathstage-kit.js` 补齐 `world.polygon` 及 `midpoint`/`rotatePoint`/`rotatePoints`/`reflectPoint`/`reflectPoints`/`translatePoints`/`orderCCW`/`polygonArea`/`lerp`/`vecAdd|Sub|Scale|Len|Norm` 并注入 `PRIMITIVE_DOCS["kit"]`，降低 LLM 盲写几何变换出错率；（2）新增 `courseware.review.output.v3`（`ScientificReviewResultV3` 含 `repair_scope: local_patch | rewrite_logic | regenerate`）：沙箱语法/样式小错走 `local_patch`，几何/坐标错走 `rewrite_logic`（整块重写 `compute()+draw()`），科学模型根本错走 `regenerate`（丢弃坏底稿带反例重建），母版参数非法回退默认配置不进 HTML 修复；同时 `review_repairs` 上限放宽至 2、`MAX_MODEL_CALLS=8`。
- 2026-12-21　弹性碰撞链 a22c437a-8ffd-4ef2-b674-cebd4d627e2a v1 离线回放，第 3 问 k=1 和 6 均显示按 k=3 反弹，切换小问回到第 0 步。question_text 与 stem_text 仅有题干，prompt_text 才含三问。讲题验收需检查原题来源、推导进度与拓展参数隔离。
- 2026-12-21　[v4.1 开工评审](../../docs/technical/topic-mathstage-interactive.md)区分组件测试与实际启用。两份 v4 定向测试 16 项通过，测试 Admin rev 37 仍用 review.output.v1。新契约 scientific_status 缺省通过、重载混帧、沙箱失败静态回退、母版路由接入须分别验收。
- 2026-12-21　[讲题与探索的教学形态补充](../../docs/technical/topic-mathstage-interactive.md#四层-互动课件交互范式一种互动课件两种教学形态)已并入现行 MathStage 专题，并删除原独立重构文档与交互提案文档（单一事实源收口）。
- 2026-12-21　[教育产物架构评审稿](../../docs/technical/proposal-artifact-architecture.md)待评审，非现行契约。核对实现时区分指定版本投影与发卷实例绑定，前者不能证明后者已实现。
- 2026-12-22　[LiveTalk 整通混音录音与原声回放](../../docs/technical/topic-live-talk.md#75-整通混音录音与鉴权回放)：华东2（上海）新建独立私有录音桶 `johan-duxue-livetalk-sh` 并绑定上海 IMS 存储管理，新增整通录音模板 `duxue-livetalk-omni38-recorded`（`fd4b2c2caff141a6bd45cfff8166b975`，仅开启 `full_audio_record`、关闭逐句回调）；服务端通过 `LIVE_TALK_RECORDED_AGENT_ID` / `LIVE_TALK_UNRECORDED_AGENT_ID` 双模板路由（默认 `recording=False`，未配好录音时要求录音返回 409 不静默降级），`full_audio_record` 回调严格校验 `LIVE_TALK_OSS_BUCKET`+`LIVE_TALK_OSS_ENDPOINT` 白名单并剥离签名只存稳定 `(audio_bucket, audio_object_key)`，通过 `GET /v1/conversations/{tid}/live-talk/{sid}/audio` 重验权限与 `clear_version` 后签发 300s `no-store` 回放地址；Alembic 迁移 `20261222_58` 已落本地测试 PostgreSQL，后端 25/25 集成测试 + Guardian Web `next build` 通过。
- 2026-12-24　入口评审用内存替身强制新对话首轮纯文本作业返回 standard + respond，接口原样交付答案。已有题状态回归不能覆盖首轮误判，实模发生率未测。另查并发时注意 Coordinator 路由期间持有 Ward 行锁，历史图在主路由窗口中仅传了文字。

- 2026-12-24　统一入口在会话快照提交后规划，回写前重新验证历史代数、线程版本和材料授权。首轮误判、规划中清空和工具进度已有回归。实模曾在普通答疑中漏填教学策略而进入保护路径，现单列 Ward 必填字段，继续缺失时按作业保护处理。见[配置和排查路径](../../docs/technical/design-agent.md#同步答疑的维护入口)。

- 2026-12-24　[成人多页批改](../../docs/technical/design-agent.md#同步答疑的维护入口)复用会话消息和 Outbox。重放同一命令时读取原消息当前状态，报告尚未生成时也需要轮询。领取后先释放数据库事务，页检查点与显示进度一起提交，末页按领取次数和历史代次复核写入资格。

- 2026-12-24　主循环中裁图额度耗尽不应撤销核对提交权限。学生单图已选择整页核对时，只在原预算内补交一次，避免被改派到单题辅导。追问汇总只读取紧邻助手消息的已核验计数。

- 2026-12-24　学生路由在释放会话锁后执行，交付和写入在重新检查会话版本后执行。成人复合任务将产物和部分失败状态放在每轮独立的 TurnArtifacts 中。主模型和工具使用同一组本轮原图，裁图只进入后续模型输入。

- 2026-12-25　[Skill 与工具维护](../../docs/technical/design-agent.md#独立调试与慢请求定位)按运行代码定位。Git 的 SKILL.md 正文和简介优先，Admin 快照只收紧绑定。复现时需固定代码与草稿版本。批量读和单项调用共用 call_tool，写命令不能混入并行读取。

- 2026-12-25　[教育工具](../../docs/technical/design-agent.md#44-tool-契约与统一注册演进升级)从处理函数的 args 类型生成输入 Schema。测试替换处理器时用 functools.wraps 保留工具声明。复用计算引擎时仍须每次构造 MathInput，不能在第二次调用时跳过校验。

- 2027-01-01 动态讲解能力评估口径：区分运行库可绘制、已有学科组件、真实生成样例通过。Three.js 已接入不代表具体三维课题通过真机教学验收。见[运行库目录](../../duxue-server/app/infrastructure/media/html_sandbox.py)与[交互验收记录](../specs/mathstage-interaction-paradigms.md)。

- 2027-01-01 渲染评审注意区分[原始 HTML 与注入后预算](../../duxue-server/app/infrastructure/media/html_sandbox.py)，[沙箱](../../duxue-server/html_sandbox_executor/server.py)同时使用画布摘要和截图。画面变化不证明三维状态转换正确。

- 2027-01-01 视频引用评估：现有 [web.search](../../duxue-server/app/application/tools/atomic/search.py) 仅支持网页和图片，网页命中只作为视频候选，不能据此认定已核验画面、时间点或学生端适宜性。
- 2027-01-01 已扩展 [web.search](../../duxue-server/app/application/tools/atomic/search.py) 与 [LearningSearch](../../duxue-server/app/infrastructure/ai/learning_search.py) 支持 `mode="video"`（优先教育/科普视频站点，无命中时自动放宽全网，登记 `video_ref`），并在 `block_doc` 全链路（服务端、Web、App、共享契约 `contracts/render/contract.json`）新增 `video_ref` 参考视频块（不做作业防泄答隔离，避免误伤；严禁编造 URL 或未检索到的视频时间点）。同时在 [html_sandbox.py](../../duxue-server/app/infrastructure/media/html_sandbox.py) 为离线 `three` 注入 `preserveDrawingBuffer: true` 与 `touch-action: none` 防御性默认。
- 2027-01-01 后续修正取代上条的全网回退与 Three.js 默认值。见 [视频引用边界与 3D 控制](../../docs/technical/topic-mathstage-interactive.md#23-视频参考与互动作品边界)。IQS 实测央视详情页扩展名为 .shtml。视频审核拒绝不能再走未核验草稿回退。搜索枚举还影响 TalkPlan 和主 Agent 的 SearchStep，需一同[升级草稿](../../duxue-server/agent_specs/README.md)。定向视频与 WebGL 用例 7 项通过，未变更在线配置。
- 2027-01-02 已将 `courseware.review` 升级为黑盒视觉验收模式（有截图证据时不发送完整 JS 源码，改传 `_summarize_html_for_blackbox_review` 摘要，防止 Flash Review 盲审底层 3D 向量公式）；成人端 `web.search(mode="video")` 放开全网范围（学生端仍严格禁用），新增通用 Open Graph + oEmbed + 标准嵌入探测（[video_metadata.py](../../duxue-server/app/infrastructure/ai/video_metadata.py)），Web 与 App 双端升级为两态安全视频播放卡片（[VideoCard.tsx](../../duxue-web/src/renderers/VideoCard.tsx)、[block_registry.dart](../../duxue-app/lib/shared/renderers/block_registry.dart)）。
- 2027-01-01 Ward 视频检索在主对话、工具执行及辅导路径均受限，改由家长端或教师端搜索。MathStage3D 默认保留绘图缓冲并开启抗锯齿，不改原生构造器。实测跨两帧读取画布摘要、拖拽和复位，定向 11 项通过。前 2000 字符的摘要仍可能漏掉局部变化。见 [MathStage 专题](../../docs/technical/topic-mathstage-interactive.md#23-视频参考与互动作品边界)。
- 2027-01-01 [实时讲解技术方案](../../docs/technical/topic-live-teaching.md)待评审。首版播放进度和打断恢复只在本机，追问扩展单次快照。讲题按步配音，探索按能力启用。流式音频不能绕过可读消息授权。仅设计，未实现。见[实施清单](../specs/live-teaching.md)。
- 2027-01-02 [实时讲解首期](../../docs/technical/topic-live-teaching.md#21-制作时生成播放时复用)已接入。Ward 制作固定走探索模式，纯分步样本不能替代真实滑块验收。StageShell 动态生成的控件须在沙箱运行后登记到受审版本，不能只解析原始 HTML。步骤定位与快照各用独立请求通道，避免暂停命令取消追问快照。定向结果和未验收项见[清单](../specs/live-teaching.md)。
