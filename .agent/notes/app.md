# App 与账号

事实源：[design-app](../../docs/technical/design-app.md)、[prd-user](../../docs/product/prd-user.md)。design-app 里 Ward「计划 / AI」Tab 已过时：首页以本节为准。

## 目标

Guardian 用邮箱验证码注册和登录，不保存读学密码。Ward 使用可轮换的 refresh token。Ward 首页默认安静、对话按需展开，普通计划按需查看；仅主动 Sprint 展示限时卡，VoiceComposer 是唯一 AI 输入。

## 状态

- 已落地：邮箱验证码、Ward `POST /ward-auth/refresh`、安静首页与按需作业入口、通用错误文案、`main` 上 GitHub Actions 签名 APK。
- 未做：微信登录。iOS / Play AAB 不在 APK 流水线。
- 首页左滑删除走服务端，不是只改本地 state。

## 决策

- 验证码 6 位、只存 HMAC、10 分钟、单次使用。重发使旧码失效。同邮箱发送用 PostgreSQL advisory lock。发送失败回滚并返回 503，不回显服务商错误。
- 未注册邮箱登录返回 404 `account not found` 时事务回滚，原码仍可注册。再次发码后必须用新码。App 只对这一条 404 提示「该邮箱尚未注册」。
- 重发成功清空输入框。发信失败保留原码。登录/注册错误放在表单内并收起键盘。
- 用户可见错误走 `core/user_error_message.dart`，不展示 URL、响应体或异常字符串。
- refresh 绑定 `WardCredential.session_version`。再次绑定撤销旧 refresh。只在 refresh 请求本身失败时清会话。刷新成功但原请求仍 401 时保留新凭证。
- 首页无右上角 AI 入口，无「AI 伙伴」Tab。对话层低于底部 composer。完整计划 sheet 临时隐藏 dock。不改 `VoiceComposer` 的既有交互。
- 首页精简说明：移除问候区「你先说，我来帮你记录和检查安排」与任务池底部的重复排期/删除说明，并删除随文案占用的间距；任务池标题保留数量与左滑删除提示。
- Guardian 当前导航为「孩子 / 问答 / 我的」：单孩子直接报告，多孩子点选即报告，历史按日期查询；传递作业/通知/留言与计划展示已退役。成人独立问答的规则归 [首页 PRD §七](../../docs/product/prd-user.md#七guardian--coach-首页导航)；本轮已于2026-11-18验收归档。
- 任务卡是读模型：安排状态来自 Task，进行中/暂停来自未结束 StudySession。见 [study.md](study.md)。
- APK：`duxue-app/**` 变更或手动触发。签名 Secret 在 `production` environment，与 Cam 钥匙分开。包内 API 为 `https://duxuelai.xyz/api`。

## 注意

- Android `ARTCAICallKit` 2.11.0 的发布 POM 未声明 OkHttp，release 的 R8 会报缺失 `okhttp3.MediaType`。App Gradle 显式引入 OkHttp，由完整 release 构建验证链接。

- PR #153 的 iOS CI 在 CocoaPods 安装阶段拒绝动态插件依赖静态的 `ARTCAICallKit.framework`。在 [live_talk_ios.podspec](../../duxue-app/packages/live_talk_ios/ios/live_talk_ios.podspec) 声明插件的静态链接方式，构建验收使用现有 iOS CI。

- 2026-12-14 PR #148 的 iOS CI 在 `macos-latest` arm64 队列等待约 15 分钟，GitHub 未分配 runner 即取消任务。无签名真机构建切到 `macos-26-intel`，继续使用 `.flutter-version` 指定的 SDK 和 `flutter build ios --no-codesign`。

- 2026-11-28 用户授权通过 Chrome DevTools MCP 开通阿里云 PNVS，登录后免费开通并刷新“功能开启”页核实：号码认证、短信认证已开启，图形认证与融合认证未开启。短信概览展示预置签名“恒创联众”、登录/注册模板100001，测试手机号列表为空。服务端凭据配置与实际短信收发尚待实施。用户已明确手机号/邮箱同等地位、任选其一注册，手机号独立开户需调整现有非空邮箱及共管邀请依赖。开通说明见[官方指引](https://help.aliyun.com/zh/pnvs/getting-started/sms-authentication-service-novice-guide)，备案义务需独立核对。

- 2026-11-28 Guardian 微信登录准备调研：现有约束见 [登录 PRD](../../docs/product/prd-user.md#42-支持的登录方式)。实施前须明确新用户邮箱策略（Guardian.email 当前非空且唯一，共管邀请按邮箱匹配）、正式/调试包的微信注册配置（debug 有 .debug 后缀且签名不同）、iOS 工程与发布准备（当前无 ios/ 目录）。本轮仅分析，未选定注册策略或开工实现。微信官方文档本次抓取失败，主体资质、材料、费用与权限状态须在开放平台后台逐项确认。

- 2026-11-22 release 明文例外只放行 `127.0.0.1`。`<domain>` 必须写 `includeSubdomains="false"`，否则 `lintVitalRelease` 失败；`flutter analyze` 和 debug 安装不会跑这项检查。该地址是本机朗读流 `ReplyAudioSource` 的回环 HTTP，没有下级域名。
- 2026-11-17 用户确认 Guardian 精简方案并授权真机迭代；2026-11-18用户验收并授权commit。旧 `docs/mockups/guardian-*.html` 已加过期提示，不能作为当前导航事实源。成人会话不借用 Ward 身份/Thread；短期签名状态协议归 [Companion](../../docs/technical/domain-companion.md#guardian-问答体验2026-11-17已验收)。
- 真机发现 Android 在问答页返回会退出 App；已先红后绿补回归，改为非孩子页先返回孩子页、多孩子详情返回列表，草稿/在途问答保留。清空推进 generation，防止上传、拍照或模型迟到回复污染新一轮。发送期间输入框不重复保留已发送文字，失败恢复草稿。
- 同轮红绿修复共享VoiceComposer销毁后ASR迟到回调触发已释放ValueNotifier；销毁先中止，反馈/错误回调检查挂载状态。Guardian离开问答卸载录音组件并停止播放，保留页面拥有的会话/草稿。

- 共享语音和文字输入组件的拍照入口只显示相机图标，通过 Tooltip 保留「拍照」操作提示。
- 邮件接受不等于送达。不能按昵称或邮箱把微信账号自动合并。
- 未设 `KEYSTORE_FILE` 时本地 release 仍是 debug 签名。debug 覆盖安装不能代替正式渠道。

## 版本发布（2026-11-02）

- 2026-11-07 官网四卖点视频及新版首页已在本地准备，待用户验收，见[视频spec](../specs/homepage-demo-video.md)。交付MP4/封面/SRT/VTT/ZIP位于ignored `output/homepage-demo/`，录制合成源码与时间线归 `scripts/demo-video/`。使用实际ASR/在线AI/读音播放/挑战操作，未注入回复；电脑系统语音示例经手机实际识别，成片按时间对齐补回同一段问题音频。MKV须限时正常结束，强杀MP4可能无moov不可用；局部放大保持实际UI，排除无关历史与状态栏。整片解码/编码尺寸时长/12段抽帧/发音非静音及独立Chrome实际播放检查通过，Ruff和语法检查通过。本轮演示挑战已结束，录制未改动App行为或APK发布。

- 2026-11-06 用户确认 Gate 1 后，下载页与 OSS 发布流程已实现；随后用户合并PR #82，main发布run 42239915167成功，线上元数据已更新到Build 21，自动发布闭环已验证。发布规则/基础设施唯一归属 [部署文档](../../docs/deployment.md#guardian-apk)。
- OSS 静态托管实测会把公开路径中的 `+` 解成空格，导致已上传 APK 的公开 URL 404；已改为连字符并补回归。监测页面首页应使用 GET：本次根路径 HEAD 返回403，但 GET / 和 HEAD /index.html 均为200。ECS PEM 不能作为 OSS API 凭据；已有 GitHub Secrets 采用独立 RAM 最小权限。
- 2026-11-07 用户纠正官网定位：下载页只宣传当前可用的AI启发答疑与语音输入，不以学习报告或孩子理解能力作为当前交付。已重写[下载页](../../download-page/index.html)标题/说明/元信息，并将报告图表改为明确标注的语音问答示意；“不用写字”限定为提问输入，不暗示代写纸质作业。纯文案与展示修正未新增语义关键词断言测试；既有Node9项/Python13项通过，复核320宽手机和1280宽桌面布局。单独上传HTML，确认latest.json与APK未变。

- 已修复：APK workflow 曾写死 `--build-name=0.1.0`，覆盖 pubspec 版本名。回归测试直接执行 workflow 构建脚本，用替身 Flutter 验证版本来源、CI 构建号、文件名与 commit 注入；界面测试验证安装包版本读取与失败降级。
- 版本策略唯一归属：[部署文档 · App 版本管理](../../docs/deployment.md#app-版本管理)。Codemagic 双平台发布仍属规划，排查时先看实际 workflow。
- 验证：112 个 Flutter 测试、静态分析与 workflow YAML 校验通过；带 commit 注入的界面测试通过。Android debug APK 构建成功，aapt 确认版本名来自 pubspec、构建号被覆盖为测试值 42；正式签名流水线待合并后运行。

- 2026-11-03 Ward 首页目标已调整为 [PRD §六](../../docs/product/prd-user.md#六ward-首页与导航架构默认安静首页--按需对话--可选专注挑战) 的默认对话首页；普通当前/下一项不常驻，仅主动 Sprint 展示限时卡。旧任务池、常驻计时与结算布局已移除，当前待 Gate 2。

- 2026-11-03 本轮客户端已按新版首页完成改造，待 Gate 2：默认对话、作业详情按需打开、仅主动 Sprint 显示限时卡；取消旧横轨与虚构时间回退。任务与挑战命令确认后才更新状态，失败不伪称已暂停/开始。验证记录见[实现 spec](../specs/lightweight-planning-focus-sprint.md)。

- Guardian 报告页已实现，用户于2026-11-04确认本轮交付；事实源见 [首页 PRD](../../docs/product/prd-user.md#71-孩子首页报告直接呈现)。`GuardianReportView` 共用于首页与旧报告/story路由；日报/凭证/展开原文独立读取，键含Ward/上海日期/题目。前台每分钟、恢复前台与下拉刷新更新；未知为空、失败可重试，不以自评为门禁。

- 2026-11-04 Guardian本轮验证：服务端770通过（1项既有网关测试跳过），Flutter124通过、静态分析无问题。用户确认后已归档spec；测试库已升至33，生产未迁移。历史日期、迟到响应、凭证独立重试及无数据不占位均有回归；真实设备长时间后台尚未人工验收。

- 2026-11-04 用户确认安静首页与ASR挑战方案后，本轮已实现待验收，见 [spec](../specs/ward-quiet-home-voice-sprint.md)。前述“默认对话”属于此前版本；最新产品规则归 [用户PRD §六](../../docs/product/prd-user.md#六ward-首页与导航架构默认安静首页--按需对话--可选专注挑战)。
- 底部VoiceComposer结构与录音/拍照逻辑未变，宿主按需分派。相机选好图才打开对话，取消保持安静；收起后保存Thread/草稿/在途回复，不被迟到结果重开。
- 挑战口述使用独立预览，草稿只保存在本轮；取消/重开/改说使旧预览失效。ASR在录音预检时绑定模式与代次，取消后的final不能误发普通聊天。确认创建失败重试保持command_id，活跃挑战恢复不重复开始。

- 本轮自动化验证：服务端776通过（1项既有网关二进制测试跳过）、Flutter137通过、静态分析无问题；7条真实模型口述样例通过。验收记录保留在进行中spec，尚未部署，无新迁移。

- 2026-11-04 用户要求先切换分支后本地提交，本轮分支为 `feat/ward-quiet-home-voice-sprint`；保留验收spec，未授权push。

- 2026-11-04 Ward点击说话后背景骤灰：问答容器沿用了40%深色模态遮罩及悬浮卡片边距。已改为主题首页同色、去掉外圈留白与大圆角，作为页面内展开；底部VoiceComposer与问答状态不变。视觉规则归design-app，本次只做UI样式。

- 2026-11-04 本轮移除首页“继续上次对话”，更多菜单/输入仍恢复；对话内增加挑战图标，预览/确认在对话上方，收起取消未确认预览。规则归用户PRD；Flutter静态分析通过，界面回归已补但因沙箱禁止本地socket尚无法执行，真机ADB同样无法监听/访问USB，不能宣称真机验收通过。见[本轮spec](../specs/task-reminders-chat-sprint.md)。

- 2026-11-04 真机调试发现两处竞态/展示问题并以失败测试复现后修复：领取挑战到时提示后开始新答疑会丢提示，现暂存并在回复安全点呈现；带时区的确认卡时间被Dart解析成UTC，现按上海钟点显示。SDK内ADB为36版，PATH默认ADB为29版，调试统一使用SDK绝对路径，避免连接异常。真机与测试证据见[本轮spec](../specs/task-reminders-chat-sprint.md)。

- 自然语言签发的“开始这次挑战”曾位于全部历史消息之前，长对话中被滚出视口；已移至最新消息之后，补20轮历史的可点击性回归。不能只验证sprintAction协议存在。

- 本轮最终回归：服务端785通过/1既有跳过（含PostgreSQL集成），Flutter140通过，analyze无问题；9条真实模型样例通过。全量Ruff当前409条、HEAD414条，无新增诊断组；基础错误检查通过。真机完成图标/自然语言挑战及原题Run恢复、约定提醒19:20确认卡验证，息屏通知/真实ASR待现场验收。spec保持Gate2待确认。

- 2026-11-04 按用户要求优化专注挑战样式：准备/确认/运行共用 `SprintPanel`，视觉规则归 [App设计](../../docs/technical/design-app.md#ward-安静首页与口述挑战本轮实现待验收)。取消和收起使用带操作提示的关闭图标；服务端目标时长缺失时不猜剩余比例。新增4项回归验证进度递减/暂停恢复、缺失时长及320宽放大字体的明暗主题布局；Flutter全量144通过，analyze无问题。已检查四状态Flutter渲染截图（`/tmp/duxue-sprint-{intake,confirm,active,paused}.png`），本轮未安装真机、未提交或推送。

- 2026-11-04 继续压缩挑战卡片，标准短标题运行卡从291降至约187逻辑像素（350宽、默认字号）；展示规则归 [首页PRD](../../docs/product/prd-user.md#63-按需查看与统一对话)。根因：`hiddenSprintId` 原先跨首页切换和前台恢复保留，导致仍在进行的挑战不显示；现仅临时隐藏，返回首页清除并重新查询，已结束轮次不恢复，不重新开始。新增10项回归（高度预算、active/paused四种返回路径及跨设备结束），全量154通过、analyze无问题；四状态渲染截图已复核，真机未安装、未提交推送。

- 2026-11-04 用户追加统一挑战按钮与顶部常驻倒计时：运行卡暂停/继续、结束共用浅色填充样式；首页/对话顶部时钟显示小号分秒，隐藏卡片仍计时。旧计时器随卡片卸载会丢失本地已过秒数，现由页面持有唯一 `SprintCountdown`，卡片/顶部监听同一值；服务端校准、暂停冻结、到时刷新及释放逻辑复用。图标加文字须使用内容自适应按钮，不能塞入固定图标盒导致顶部溢出。规则归App设计；新增4项回归，Flutter全量158通过、analyze无问题；已检查展开/收起/对话渲染截图，未安装真机、未提交推送。

- 2026-11-04 用户继续修订：挑战入口/卡片改小火焰图标，运行卡合并标题和计时行，默认短标题实测约142高，高度预算收紧为150；准备/确认内层留白同时缩减。倒计时展示改为互斥：展开卡片隐藏顶部数字，收起才显示，时钟入口保留。事实源归首页PRD与App设计；更新既有入口、active/paused展开/收起和高度回归，Flutter158通过、analyze无问题，已复核截图，未安装真机或提交推送。

- 2026-11-07 视频字幕按用户反馈统一改为产品能力概括，不复述演示中的算式、细胞结构、正负数位置或具体挑战目标；如“AI 不急着给答案，而是层层引导思考”。唯一字幕源为 `scripts/demo-video/shots.json`，MP4/SRT/VTT/封面/ZIP重新生成，另交付v2命名文件避免旧缓存；真机画面、时长和音轨不变，整片解码与抽帧检查通过。新版字幕已用于本地首页预览，等待用户确认。

- 2026-11-07 新版首页本地实现：首屏下载+74秒播放器，四能力分块与2/16/26/50秒章节跳转。Node13/Python发布回归、1440/390/320宽布局及真实解码/跳转检查通过。曾误将用户功能请求视为直接部署授权，直接写OSS首页；用户指出后已恢复发布前备份，公开GET与备份一致，APK/latest保持不变。本轮commit/push被中止，未产生新版提交或PR。用户明确流程：本地修改 → 用户确认 → PR → 合入main自动部署，后续严格遵守；不得用“希望官网具备某功能”推断直接上线授权。素材独立工具已改为仅准备媒体，首页只由main流水线发布。视频spec恢复进行中，Gate2等用户验收；未删除本地改动或素材。

- 用户随后明确授权先commit再创建官网PR；本轮只提交官网、视频接入与发布回归，答疑审核修复仍保留工作区。线上维持旧版，PR合入main后才由既有工作流更新；提交/提PR不视为合并授权。

- 2026-11-08 用户要求“四种方式”更素雅紧凑：本地改为同背景、细分隔线的四行编号介绍，取消大卡片/色块/装饰图形，说明精简，保留四项能力和视频章节入口。桌面区域高度由965降至457px，390宽手机由1636降至610px；1440/390/320宽无溢出，视频跳50秒正常，Node13/Python18回归通过。普通http.server不支持视频Range，冷加载跳转检查须用支持Range的本地预览（当前8813），避免将预览服务器限制误判为播放器问题。此次仅本地修改，未commit、push、更新PR或部署；仍按用户确认后再提PR/更新PR的流程。

- 2026-11-08 用户确认首页改为点击下载：移除Android UA触发的1秒自动导航与相关状态变量，保留最新版本按钮、微信指引、失败重试和同源版本化APK校验。先改回归复现3项失败，再修复通过；Node13/Python18通过。隔离Chrome使用Android手机UA真实验证：载入后等待超过1秒APK请求0次，主动点击后请求1次且URL等于元数据链接（测试中拦截请求，未实际下载APK）。已更新本地预览8813；未commit/push/更新PR或部署。

- 用户要求切换分支后提交本轮官网修订；使用 `fix/website-compact-manual-download`，仅提交紧凑能力展示、点击下载及对应测试/文档，答疑审核修复保留未提交。本轮不push、不更新PR或部署。

- 2026-11-08 用户继续精简官网首屏：移除介绍段、hero-tags、版本/构建号/安装包大小及正常下载指引，并清理相关样式；标题和按钮之间保留28px间距。版本元数据仍用于获取和校验最新下载链接，不再展示；状态区域默认隐藏，仅安装包未就绪或网络失败时显示，重试成功清除。先调整回归复现3项失败，再修复；Node13/Python18通过。本轮仅本地修改，未提交、提PR或部署。
- 用户继续调整官网底部邀请文案为“放心问，像有位好导师在身边。”及“耐心解答，层层引导，陪孩子一步步想明白。”；本地预览同步更新，未上线。
- 顶部主标题随后精简为“放心问，陪你想明白。”，保留两行排版，与底部引导文案呼应；本地预览同步更新。
- 用户最终指定顶部主标题为“开口问，带孩子想明白。”，仍按两行展示，本地预览已同步。
- 用户确认后要求切换分支并提PR，本轮使用 `fix/website-concise-hero-copy`；底部标题以当前确认稿“像有位好导师在身边。”为准，提交首屏精简、下载状态展示及配套回归。合入main后走既有自动发布，不直接部署。

- 2026-11-13 发布准备发现浮动stable已到Flutter3.50，Material导入弃用导致CI失败。将CI和APK构建统一读取duxue-app/.flutter-version，固定本轮完整验证的3.47.7；不关闭弃用检查。后续SDK升级单独验证。

- 2026-11-17 Guardian真机联调：独立debug包，真实ASR追问、文本/SVG、发音与图片上传答疑通过；题图fixture仅在ASR/选图边界进入，未伪造AI回复。测试孩子没有新增Companion/Study记录。默认8000的旧Agent快照不兼容，独立8021使用兼容离线草稿，未改默认.env/线上配置；真实ASR由系统语音经手机麦克风输入，题图由无个人信息fixture进入客户端后真实上传，不称作实拍识题。首个“月亮圆缺”触发现有visual_unavailable兜底，未放宽Judge；测试截图位于ignored `output/guardian-home-qa/`。2026-11-18用户验收后归档spec，提交不包含发布授权。

- 本轮最终验证：Flutter168通过、analyze无问题；Server1249通过/1既有跳过、3subtests通过，新增Python文件Ruff与diff检查通过。最新debug APK重新构建安装后启动验证，使用duxue-test/revision37，无新迁移。产品与协议事实源见上文PRD和Companion链接。

- 2026-11-18 Guardian 问答双视角扩展已验收归档：`GuardianQuestionPage` 默认 `student_guide`（苏格拉底分步启发），支持切换 `guardian_explain`（导师完整解析）及从学生视角有效回复一键「查看本题导师解析」透传原题图文；两套视角使用独立 `_PerspectiveSession` 隔离消息、待发照片、未发草稿、签名 `stateToken` 与异步 `generation`，清空与迟到结果互不串台，320px 窄屏 1.4x 字号无溢出。产品与契约事实源见 [用户 PRD §7.2](../../docs/product/prd-user.md#72-家长问答体验) 与 [Companion 成人体验](../../docs/technical/domain-companion.md#guardian-问答体验2026-11-17-验收2026-11-18-扩展双视角)。验证：Flutter 全量 170 通过、`flutter analyze` 无问题；本地分支提交，不包含推送或发布授权。

- 家庭共管已实现按登录邮箱邀请和共享同一份孩子档案。App 接受、退出、刷新共管列表或回到前台时刷新孩子列表。规则归 [家庭共管成员 PRD](../../docs/product/prd-user.md#54-家庭共管成员)，当前待人工验收。

- Guardian 孩子列表（含空态）已有「新增孩子档案」按钮，隐藏重复的标题栏加号。自动展示报告的单孩子首页及多孩子的报告视图保留标题栏新增入口。

- 2026-11-21 Ward 点读改为首次流式、完整接收后会话内复用。真实消息 HTTP 首批音频 0.925 秒、收齐 4.074 秒；独立 Android 模拟器短文实测云端合成、原生首播就绪 2.042 秒、缓存重播就绪 38 毫秒，两次均完整结束。播放器就绪指标与扬声器实际首声有区别。Media3 读未知长度 MP3 时需要正确结束 HTTP 分块，否则可能从头重读。设计见[点读](../../docs/technical/design-app.md#3-提问转写与答疑朗读)。

- 普通对话的语音气泡只展示一份文本，优先使用整理稿。移除「查看原话」入口时仍保留请求中的原始转写，见[App 语音设计](../../docs/technical/design-app.md)。

- Guardian 问答引导精简见 [用户 PRD §7.2](../../docs/product/prd-user.md#72-家长问答体验)。同题体验沿用签名主题令牌。示例入口在语音输入状态且无待发照片时显示，以免覆盖键盘草稿或混入自选题图。

- 2026-11-22 [对话回复进度](../../docs/technical/design-app.md#对话回复进度)真机反馈：占位线和单一等待文案加重了空等感，改为有阶段才加行。Android USB 联调还复现了长图文历史上的定位问题，惰性列表的一次 `maxScrollExtent` 跳转停在旧回复，阶段虽已到达却落在视口外。使用真实末尾锚点校正后，在 2211133C 上验证 Ward 的理解、整理、核对依次出现，随后交付带图回复。Flutter 全量 195 项通过，静态分析无问题，服务端 1477 项通过、4 项跳过。调试包走 USB 本地服务，同轮获用户授权提交。

- 2026-11-24 排查本地“这条消息暂未送达”：Ward `_submitPlanInput` 对请求及 `_applyPlanTurnResult` 的任意异常统一设置 `failedPlanText`，所以文案不能证明请求未到服务端；SSE error 或流缺 result 也触发。当前检查时 ADB 无设备，无法关联手机原异常。8021 历史日志有 PostgreSQL 连接异常，但未与用户报告轮次对齐，不能认定为此次根因。
- 2026-11-24 真机调试排查：停用 Ward 首页 `SupportCompanionPanel` 挂载以消除未完成功能每 15 秒的 `POST /companion/support-channels` 409 轮询，并将 `ApiClient.companionTurn` 的 `receiveTimeout` 由 90s 放宽至 150s。Flutter `analyze`、`observation_ui_test`（3/3）及 `app_ui_test`（75/75）全绿。

- 导师课件详情只在临时课件显示有效期与保存按钮，保存后整行收起，让题目直接接在标题栏下。

- 课件步骤仅用于阅读和演示。用户从底部输入框直接描述修改要求，App 已移除步骤点选与绑定。

- 2026-11-28 真机发现 geometry_2d 无论收到 shapes 还是 description 都忽略内容画固定三角形；暂从端侧支持清单移除，走原有静态图文降级，禁止以无关预置图冒充生成场景。新增3项回归先红后绿，Flutter199通过、静态分析及debug构建通过。用户重新登录Guardian后覆盖安装不丢登录，同一课件保存重开、分步说明及既有3D旋转/滑块/重置真机通过；二维动态图元能力仍是P1缺口。设计边界见[产物渲染](../../docs/technical/domain-artifact-workspace.md#六端侧交互渲染底座离线-web-数理舞台duxue-mathstage-runtime)，完整证据见[验收跟进](../specs/edu-workspace-delivery.md#guardian-重新登录后的跟进)。

- 2026-11-27 导师课件页落地第一刀变更感知与自适应双栏布局（`GuardianCoursewarePage` + `courseware_revision_diff.dart`）：`<860px` 保持竖屏单列，`>=860px` 自动切换左主内容+右 360px 修订侧边栏（含本轮修订记录）；修订生效时通过前后版本 `step_id`/`content_hash` 及语义区块比对展示变更回执条（摘要、新增/更新/移除胶囊、定位到改动处、一键撤销）、自动展开并滚动到首个变动步骤、加卡片左色条与区块微标，并补齐加载原话回显、`low_confidence` 诚实提示与后台修订失败提示条。`flutter analyze` 无问题，全量 202 项通过（含新增 4 项单测/组件测试）。

- Guardian Web 的桌面工作台、浏览器会话及启动方式见 [Web README](../../duxue-web/README.md)。浏览器验收发现系统全屏可被拒绝，授课页保留页内展示与退出按钮。复合教学任务要确保指定的三种产物全部交付时，显式传交付类型，重放校验含该集合；核验与修订沿用服务端领域命令。
- Guardian Web 首页用一张本地主图及三幅任务图示介绍教学流程；390px 宽度保留首屏登录按钮。工作台沿用相同任务图形，表单标签、验证码状态与核验提示保持可读。

- Guardian 双端身份规则见 [用户 PRD](../../docs/product/prd-user.md#42-支持的登录方式)。未注册用户在登录页通过 PNVS 核验后转注册，可在原有效期内继续使用当前验证码。服务端只暂存带密钥摘要，成功开户或登录后消费挑战。 用户已在本地确认真实短信注册、登录生效。
- 2026-12-05，Guardian 登录与注册入口按[用户 PRD](../../docs/product/prd-user.md#42-支持的登录方式)统一。回归重点是换号清理和登录转注册复用验证码。App 角色选择仍用于进入孩子绑定码或家长登录流程。
- 2026-11-29 Guardian Web 与 App 成人工作台统一为「单一通用输入框 + 空态高频上手示例」，保持既有主题色不变：移除 Web 端四任务卡片（综合创作/备课出题/作业批改/互动课件）、交付物复选框与输入框学生关联选择器；移除 App 端导师空态模式芯片（整页批改/备课与变式题）及历史对话菜单中的关联学生/近期学情入口；全链路统一使用「资源」表述。Web 单元测试（2/2）、生产构建、Playwright 浏览器回归及 Flutter `analyze` / 全量测试（202/202）全部通过。

- 2026-12-02，Guardian Web 本地更新后首次刷新掉登录。重启 Next 进程使内存会话表丢失，HttpOnly Cookie 的旧 ID 无法恢复。按 [Web README](../../duxue-web/README.md#验证与运行) 在回环入口保存服务端会话，回归实际启动多个 Next 进程并验证续期、并发请求和退出。

- 2026-12-04，教学产物迁移以[前端架构](../../docs/technical/ARCHITECTURE-frontend.md)和[展示契约](../../contracts/render/contract.json)为准。Ward 绘本与 Guardian 图文产物使用各自详情协议；资源库列表共用。Android 平台桥接应先验证子帧的 size 消息，再验证运行错误降级，避免原生初始化失败误充当 Bridge 通过。内存测量同时记录空白页基线与图片阅读页，性能及 iOS 平台待验收项见[实施清单](../specs/frontend-render-parity.md)。

- 2026-12-05，聊天卡片携带的版本号需要与首次快照的 active_version 比较。命中活跃版本后，控制器跟随最新版本和媒体订阅；选择历史版本后固定读取对应快照。Flutter 回归覆盖从 v2 修订到 v3、撤销、重做和再次打开 v2。资源结构图保留产物 SVG 的原始视口；离线课件的 HTML 更换时重新启动看门狗并使旧桥接回调失效。

- 2026-12-05，Android 真机邮箱发码超时排查：本机 API 健康和发码路由请求校验均即时响应，数据库查询及 SMTP TLS 握手正常。Flutter 使用手机回环地址，而 macOS 识别到 USB 上的小米 13 时 SDK ADB 设备列表仍为空。遇到相同文案先按 [App 本地调试](../../duxue-app/README.md#本地调试与遥测) 检查 ADB 设备和端口转发，再查发码请求日志。真机重试待 ADB 恢复后验证。

- 2026-12-06，Guardian 双端在共享发码入口强制阿里云 CAPTCHA，接入与发布配置见[部署文档](../../docs/deployment.md#guardian-双端发码人机验证)。集成发现阿里云脚本 CDN 在跨域无 Referrer 时返回 401，登录页与验证页提供 origin。验签仅接受正式通过，服务异常、超载容灾或测试放行均不能触发发码。Android App 与手机 Chrome 的实测见[验收清单](../specs/guardian-auth-captcha.md)。

- 2026-12-06，Guardian Web 未登录首页采用用户确定的「会互动的课件，会启发的AI伴学」，最新视觉依据为用户指定 Stitch 项目 11627654755878384399 的 Home 画板，采用浅绿居中首屏、粒子公式背景、可切换灵感指令、深色视频区与非对称功能卡。试做指令登录后带入工作台草稿。登录注册弹层复用现有 CAPTCHA 与验证码流程，支持 Escape 和焦点循环。视频配置归[Web README](../../duxue-web/README.md#首页演示视频)，用户尚未提供本轮视频。独立 home.css 限定展示页样式，减少动态效果偏好时停用动画。

- 2026-12-06，Guardian Web 工作台体验优化：移除「孩子与家庭」导航入口；左侧边栏改为 64px 图标栏悬停平滑展开为 268px 悬浮覆盖层（含菜单文字、历史对话列表与行内重命名/删除，BFF 白名单补齐 `DELETE v1/conversations/{id}`）；放宽单栏对话区至 `1120px`；引入 `initializing`/`loadingThread` 与按 `thread_id` 的内存消息缓存及骨架屏，消除首屏和切换历史对话闪现欢迎页的问题；增强输入区自动增高与拖拽反馈、错误提示关闭、AI 回复复制、资源库搜索与卡片快捷管理，并将「保存到资源库」外露至产物工具栏。

- 2026-12-06，首页章节动效由滚动进度驱动内部页面的透视和阴影，章节容器保持原始几何尺寸，避免变换反馈引发抖动。背景按帧时间推进，页面隐藏暂停动画；减少动态效果时停止粒子运动并取消章节变换。

- 2026-12-06，用户指定新品牌「知芽」和 Stitch Logo 3A「轨生新芽」。Web 可见文案及 Logo 已更新，用户原图发布到 `duxue-web/public/images/zhiya-logo.png`，共用 `BrandLogo` 组件收紧留白并由 Next Image 提供小尺寸优化图。首页、工作台、助手头像、登录注册、加载页及验证页统一展示，favicon 使用同一素材。验收见[首页清单](../specs/guardian-home-showcase.md)。

- 2026-12-06，检查本地测试环境的 CAPTCHA：运行中 FastAPI 的两个发码接口缺失凭证返回 422，伪造 Web 凭证返回 403，Chrome 实际加载阿里云 SDK 并显示二次挑战。无痕模式说明归[部署配置](../../docs/deployment.md#guardian-双端发码人机验证)。登录注册弹层统一品牌、表单和移动端布局，成功与失败消息由明确状态区分。脚本加载失败保留单个重试按钮；SDK 报错后立即作废旧实例回调并替换绑定按钮，避免失效实例继续触发发码请求。认证回归先复现双按钮及旧回调问题再修复，运行方式见 [Web README](../../duxue-web/README.md#验证与运行)。

- 2026-12-06，PR 前全量单测发现家庭共管测试仍用发码请求 `EmailCodeRequest` 构造邀请，新增 CAPTCHA 必填字段后导致两项测试失败。邀请路由实际契约为 `ContactRequest`，已修正测试使用的请求类型，发码安全校验保持必填。 本轮 Server 1332 项单元测试全绿，Web 12 项测试及构建通过，Flutter 225 项测试及静态检查通过，定向 API/E2E 回归 35 通过、1 跳过。

- 2026-12-06，PR #137 Server CI 在真实 PostgreSQL 并发注册用例发现旧 `_send` 三参数调用；本机临时 PG14 复现后，为测试补充必填 `CaptchaProof` 与云验签替身，并断言验签调用。并发单次消费断言保持，相关 17 项回归通过。

- App 对外使用 Web 品牌「知芽」，Logo 源图见 `duxue-web/public/images/zhiya-logo.png`。摄像设备采集功能开放前隐藏 Eye 配对入口；学生 App 绑定独立可用。

- 2026-12-06，正式 App 发码提示服务暂时不可用：生产 email/sms 发码均返回 503，ECS 的 `.env.prod` 与 API 容器均缺失 CAPTCHA 四项服务端配置。本地 `.env.prod` 已有参数不能作为 ECS 已配置的证据。备份 ECS 环境文件（0600）后仅同步该四项参数，沿用当前 OTEL 修复镜像重建 API。容器回读四项均存在，真实阿里云验签对无效凭证返回 False，公网 app 邮箱/短信及 web 邮箱无效凭证均返回 403，API 健康 200；未发送真实邮件或短信，用户可重新获取验证码。配置归 [部署文档](../../docs/deployment.md#guardian-双端发码人机验证)。

- 2026-12-06，正式邮箱未见验证码排查：业务 API 最近两次发码为 202，阿里云 DirectMail 发送详情确认 23:14:05、23:16:56 的「知芽登录验证码」均投递到同一 Gmail 地址，状态成功，详情 `250 Send Mail OK`。发信地址与历史邮件一致；控制台 DKIM、SPF、DMARC、MX 均验证通过，DNS SPF/DMARC 可回读。本次没有改邮件配置或重发邮件。只能据此确认 Gmail 接收服务器已接受，不能声称已进收件箱；需收件人检查垃圾邮件、归档、筛选规则与账号，Gmail 可用 `in:anywhere 知芽` 搜索。

- 2026-12-06，旧 Duxue 邮件可见而新 zhiya 邮件不可见的后续排查：变更仅显示名、主题、正文品牌，SMTP 信封地址不变；离线生成并按 SMTP policy 序列化/解析旧新邮件，MIME 无解析错误，字符集与传输编码一致。DirectMail 详情只有成功状态与简化 250 返回，缺少收件箱侧凭证，不能直接归因为 Gmail 垃圾邮件。准备旧版/仅改显示名/完整新版三份诊断草稿，实际投递需用户发送授权；本轮未发送邮件。格式比对与草稿在 ignored `duxue-server/var/qa/mail-delivery-20261206/`。
- 2026-12-12，MathStage 的 DOM 点选由 Guardian Web 发起和消费。Flutter 桥接回归核对完整共享事件表，同时验证 App 转发四类生命周期事件并过滤点选事件。
- 2026-12-16，Web 与 Flutter [选材与派生](../../docs/technical/domain-artifact-workspace.md#第二阶段材料读取与来源)使用服务端返回的引用。Flutter 版本选择器切换 Future 时应在 setState 外创建请求，回调只同步赋值，见 [组件回归](../../duxue-app/test/material_picker_test.dart)。

- 2026-12-16　材料选择器按弹窗生命周期复用详情请求，切换版本按资源与版本区分。回归覆盖重建、追加分页和分支外历史引用，避免 DropdownButton 找不到当前选项。

- 2026-12-16　Flutter 3.47.7 集成测试在构建前从 namespace 解析 Android 包名。只改 applicationIdSuffix 时，独立验收包安装被拒，Flutter 默认清理误卸载真机上的 com.duxue.app。已将[双角色验收](../../docs/technical/eval-offline.md#android-双角色联调)入口移出默认测试发现路径，临时副本统一三个包标识且关闭自动卸载，模拟器验证学生、家长、另一学生。不得将误卸载当成登录态已保留或已恢复。

### 2026-12-17 · 暖白靛蓝

- 采用[跨端浅色主题](../../docs/technical/ARCHITECTURE-frontend.md#暖白靛蓝浅色主题)。学生首页及消息入口在 day_story_pages.dart，晚报正文由 evening_report_card.dart 承载。语音条高度随文字缩放和附件变化，避免用固定底部留白。
- Flutter 组件截图需加载中文字体、MaterialIcons 与 flutter_math_fork 的字体，避免把测试环境的方块字误判为公式渲染故障。

- 2026-12-17 第二轮按产品架构重做官网，用月相实验、晚报示例和教师试做串联角色，替代旧版粒子翻页。材质开关与回退见[液态玻璃与降级](../../docs/technical/ARCHITECTURE-frontend.md#液态玻璃与降级)。小屏时先给输入区留出实际高度，再约束主图，避免挑战按钮落在滚动视口外。设备验收按用户要求仅用 ADB 真机。
- 学生首页的 SafeArea 只约束内容，整页背景在安全区之外绘制。仅设 Scaffold 背景无法消除 Android 14 状态栏灰条，入口需启用 edgeToEdge，页面还需指定透明系统栏与深色图标。
- 学生安静首页已选定 [C「山间日出」](../../duxue-app/lib/shared/study_illustration.dart)。入场动画结束后保持静止。
- 2026-12-17 官网回归 App 暖白和靛蓝。插画只承担视觉叙事，学生、教师、家长分别使用评测对话、离线原课件和 App 测试截图。更新时遵循[官网样例](../../duxue-web/README.md#官网样例)，不把官网手写交互当成产品产物。
- 官网先讲产品定位与独立思考，再按孩子、老师、家长展示可交付内容。分层效果由原生滚动时间轴驱动，粒子带是复用的静态 SVG。小屏、减少动效或不支持滚动时间轴时，章节仍按文档顺序正常阅读。保留问答节选的原始文案，长回答按需展开。
- 山间日出 Demo 在官网首屏试用 Liquid Glass UI 的 WebGL2 渲染层，顶栏开关用于同背景对比。App 学生页仅为专注按钮增强折射。Flutter 组件测试截图走实色回退，不能作为 GPU 验收依据。依赖及兼容改动见[前端设计](../../docs/technical/ARCHITECTURE-frontend.md#液态玻璃与降级)。
- 官网首屏山脊固定，太阳按 2.4 秒原曲线升起一次。飞鸟独立在小画布上扇翅与滑翔，避免持续重画山景和触发玻璃采样。减少动效时直接显示日出终帧与静止鸟群。
- 官网首屏按用户指定的产品定位与价值主张排版。桌面采用 B 版全宽山景，左侧晨雾淡化山脊以衬托文字，右侧保留山谷日出。手机保持上文下图。独立预览包 com.duxue.app.glasspreview 使用测试数据，和本机调试版分开安装。

- 2026-12-18，官网学生区接入已确认的学生端 3D 四季实验第 2 版，来源与更新方法见[官网样例](../../duxue-web/README.md#官网样例)。原作品与本地预览的 iframe 内容逐字一致。弹窗焦点在隔离画面内时 Esc 不一定关闭，使用标题栏关闭按钮。24 项单测、生产构建和浏览器回归通过，未上线。
- 2026-12-19　Android 真机执行 Flutter 集成测试时，默认的测试退出清理会卸载包，安装确认超时也会触发。Gradle 临时切换 applicationIdSuffix 并不能保证 Flutter 的清理目标一致。本次 Xiaomi 13 上原 com.duxue.app.debug 被清理。使用现有包名时指定 --no-uninstall，保留正常入口，安装失败不要走自动卸载重装。测试包只经 adb reverse 连接本机合成数据夹具。
- 2026-12-19　[LiveTalk 真机验收](../specs/live-talk.md)使用 Xiaomi 13 / Android 14，原包名覆盖安装，测试入口应显式指定 initialRoute 并等 EditableText 渲染后再输入。正常包必须按 [USB 调试](../../duxue-app/README.md#本地调试与遥测)指定手机回环地址，默认 10.0.2.2 仅适用于模拟器。
- 2026-12-19　[实时对谈布局](../../docs/technical/topic-live-talk.md#开场与音频状态)在通话期间独立铺满可用区域。Android 端从 RTC 回调读双方音量，手动模式的发言授权与实际说话高亮分开。窄屏键盘弹出时需保留输入框、发言和挂断操作。
- 2026-12-22　[工作台对齐验收](../specs/app-workbench-parity.md)：Web 资源库先拉全页再本地过滤，App 按页解码缩略图，因此用服务端 `q` 先过滤再分页。区分课件版本接受与授课整份批准，后者只适用于复核时的舞台摘要，不可沿用静态片段选择。LiveTalk 调速 SDK 返回仅代表提交结果，实际生效需真机确认。
- 2026-12-22　小米 13 复现历史 HTML 课件有核验记录、缺交付等级且静态步骤为空。旧版资格判断见 `artifact_delivery.py::_verified_stage`，不把制作要求当静态步骤。手机上点选标题须验证实际摘录和选区可见性，不能只看桥接事件；问答页要带历史消息测量视角文字的实际渲染高度，避免 `FittedBox` 无限制缩小。
- 2026-12-23　移除官网顶栏「玻璃」开关、切换状态及非玻璃分支 UI 代码，顶栏与首屏控件默认直接启用玻璃效果；`prefers-reduced-motion` 仅控制 `Sunrise` 动画。
- 2026-12-23　Web 对话栏将原「引用材料」模态弹窗升级为 `@` 悬浮选择浮层（支持输入 `@` 自动唤起与实时筛选、工具栏 `@ 引用` 按钮双入口、单击条目一步引用全文或点击 `选片段 ▸` 切换版本/选片段，且选中后自动清理输入框里的 `@query`）；同步将「＋ 上传材料」明确为「＋ 上传图片」，实时对谈 placeholder 调整为 K–12 学生含必填信息示例。
- 2027-01-01　端侧稳定性与安全加固：App 冷启动 `restoreSession()` 与 401 刷新仅在刷新接口返回 `401/403` 或本地缺失 refresh token 时清会话，断网/超时保留本地登录态，并修复 `_refreshing` 无等待者时的未捕获异常；Web（`src/api/sse.ts` + `useChatTurn.ts` `AbortController`）与 App（`lib/core/sse_parser.dart`）统一改用规范增量 SSE 解析器（支持 CRLF/分片/多行 data/注释行与 JSON 容错）；Web `MathStageHost` 注入与 App 一致的严格 `connect-src 'none'` CSP；清理 App 3 个单行转发文件（`features/svg_markers.dart`、`features/visual_block.dart`、`shared/chat_markdown.dart`）。
