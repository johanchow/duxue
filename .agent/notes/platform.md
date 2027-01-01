# 平台

- 2027-01-01 技术盘点加固（依据 `tech-review-2026-12.md` 落地）：
  - **Celery 单实例与摄像头调度下线**：删除重复的 `app/workers/celery_app.py` 与 `memory_tasks.py`，将 `duxue.maintain_memory_lifecycle` 并入 `celery_tasks.py` 并纳入 `beat_schedule`；移除 `beat_schedule` 中全部退役摄像头/观察任务，去掉 `purge_expired_frames` 的 `training_candidate` 豁免；删除 `duxue-gateway/`、`.github/workflows/gateway-ci.yml`、`scripts/create_gateway_credentials.py` 及 `tests/integration/test_gateway_binary.py`，同步清理 `server-ci.yml` 与 `AGENTS.md`（存量数据库表与 OSS bucket 待业务确认后再执行不可逆清理）。
  - **连接池、沙箱与存储限额**：`DB_POOL_SIZE` / `DB_MAX_OVERFLOW` 默认提至 `20/20`、`pool_timeout=10`；`companion_message_speech` 同步 DB 查询移入 `run_in_threadpool` 并在等待 TTS 前 `rollback()` 归还连接；`TutoringWorkflow` 将 `stale_problem` 放弃延迟到写阶段并在 `release_db_before_model=True`（由 `bootstrap/math_engine.py` 开启）下仅对干净只读事务执行 `rollback()` 释放连接（绝不提前 `commit()`）；`html_sandbox.py` 与 `math_engine.py` 进程内回退改为白名单 `APP_ENV in {"local", "test"}`；`OssStorage`/`S3Storage.read_limited` 增加读前 `head_object` 大小拦截，全量 `storage.read_bytes` 业务读图（含 `image_data.data_url`）切换为 `read_limited(..., MAX_UPLOAD_IMAGE_BYTES)`。
  - **授权依赖收敛与全路由越权门禁**：`owned_ward` 迁入 `app/api/deps.py` 作为唯一事实源，11 处纯 Guardian 路由统一接入 `Depends(require_owned_ward)`；新增 `tests/contract/api/test_authorization_matrix.py` 覆盖 75 条跨用户/跨家庭资源探针与 OpenAPI 参数化路由登记门禁。
  - **CI、依赖锁与告警**：`admin-ci.yml` 增加 `duxue-server/app/**` 触发；清理 `requirements.txt` 5 个死依赖并由 `uv pip compile` 生成 `requirements.lock`（`duxue-server/Dockerfile`、`duxue-admin/Dockerfile.executor`、`server-ci.yml`、`admin-deploy.yml` 均切换/纳入 `requirements.lock`），移除 `duxue-web` 死依赖 `three` 并同步 `package-lock.json`；`ops/observability/grafana/alerts/duxue-server.yaml` 替换退役 `mark_offline_devices` / `duxue-batch-fallback` 为 `expire_study_sprints` 与 `duxue-agent-turn-p95-latency`，同步更新 `docs/observability.md`。

- 2027-01-01 K-12 教育深度检索 P1 落地与黄金用例实测迭代（设计见 [topic-edu-deep-search.md](../../docs/technical/topic-edu-deep-search.md)）：
  - 新增 `app/infrastructure/net/retrieval_context.py`（4 档位解耦的线程安全 `RetrievalBudget` + 当轮共享 `RetrievalContext` + 服务端 `source_ref` 引用绑定与下游 `lesson_pack` 原文装配）与 `app/infrastructure/net/web_fetcher.py`（DNS 级逐跳 SSRF、`lxml` 轻量 MathJax/KaTeX 公式与表格保活、SPA 空壳识别 `dynamic_render_required`、`pymupdf` PDF 文本/扫描页区分与 `source_ref` 无损分段续读）。
  - 升级 `learning_search.py` 与 `atomic/search.py` 吃满阿里 IQS `/search/unified`（`CNAuto`、`contents.markdownText/mainText`、`timeRange`、`includeSites/excludeSites`、`query_groups` 并发扇出与去重），同时解耦 `agent_specs/web_search.py` 保持 `tutoring.web_search` 4 字段契约零破坏；新增原子只读工具 `web.fetch` 并接入 `read_batch.py` 并发池、`loop.py`（网络并发超时放宽至 25s）、`native_tools.py`、`role_policy.py`、`adult_turn.py` 与 `education_workspace.py`（检索指引统一在通用入口单一事实源维护，不写入 `lesson-pack/SKILL.md`）。
  - 黄金用例（`最近有哪些关于高考备考（模拟考、联考）的信息和试卷`）多轮实测迭代：修复了 `HtmlComment` 解析异常、`MainAgentStep.off_sprint_topic=None` 校验、以及成人 `web_search` 必填 `teaching_policy` 导致的重试；最终单轮 20.6s 内完成 5 组并行 IQS 扇出 + 4 路并行 `web_fetch` 正文抓取，产出 8 场联考真实链接汇总表 + 天一大联考 12/29-30 精确分科时间表/范围/难度表。相关单测 77 passed + `ruff` 通过。

- 2026-12-31 Alembic 新建表迁移必须幂等检查存在性：`tests/integration/test_gateway_postgres.py` 的共享 fixture `migrated_engine` 会先执行 `Base.metadata.create_all()` 再 `stamp 20261121_39` 并 `upgrade head`。因此所有晚于 `20261121_39` 的迁移在 `upgrade()` 建表/建索引前须通过 `sa.inspect(op.get_bind())` 检查是否已存在（`downgrade()` 亦做存在性保护），否则会在 PostgreSQL 集成测试里触发 `DuplicateTable`（如 `20261230_62_adult_tasks.py`）。

- 2026-12-29 本地测试 Redis ACL 修复与 `dev_local.sh` 完善：Redis ACL 要求 `PSUBSCRIBE` 模式与 `&pattern` 字面精确匹配，`start_local_redis.py` 旧规则 `&duxue:test:* &duxue:test:/1.celery.pidbox` 会拒绝 Celery Worker Gossip 订阅 `duxue:test:/1.celeryev/worker.*` 导致 Worker `ready` 后立即 `auth:NoPermissionError` 退出。`start_local_redis.py` 改为 `~duxue:test:* &*` 并写入 `redis.config.sha256` 指纹，发现旧进程配置过期时自动优雅重启（支持 `--restart`）；`dev_local.sh` 集成自动确保本地 Redis、`alembic current --check-heads` 预检、启动后 `/readyz` + Worker 子进程存活校验及子进程异常退出联动清理（`test_shared_debug_redis.py` 等 53 passed，本机实测 `dev_local.sh` 启动与停机通过）。

- 2026-12-26 [深圳维护窗口自动激活配置与 ACR 重试](../../docs/deployment.md#2-正式维护窗口发布停服约-12-分钟)：`production-cn.yml` / `scripts/deploy-cn.sh` / `scripts/deploy-cn-node.sh` 新增可选 `promote_digest` 输入，在 `beat migrate` 后、`preflight` 前自动于 `admin` 容器内执行 `activate-promotion --region cn --min-instances 0 --wait-seconds 0` 并校验三机 `preflight` 摘要一致，解决破坏性配置契约升级时的停服鸡生蛋问题；`scripts/sync-cn-acr.sh` 单镜像增加最多 3 次自动重试以抵御跨区 HTTP/2 `PROTOCOL_ERROR`。

- 2026-12-26 作业核对工具收敛（`check_written_page`）：合并原 `check_written_arithmetic` 与 `check_written_page` 为单一 `check_written_page` 工具（`MixedPage` 支持仅填 `written`、仅填 `responses` 或混填，至少填一项）；学生端激活原生核对工具时从 `skills` 过滤 `edu.worksheet_review` 消除双轨入口冲突；`proposal()` 区分 `NativeToolValidationError`（用 `tool_choice="required"` 纠偏重试函数参数，不再把 `MainAgentStep` JSON 字段塞进 `validation_error`），`correction` 补救步同步传 `tool_choice="required"`。

- 2026-12-23 [深圳 ACR 内网加速与并行拉取](../../docs/deployment.md#三当前需要改造的事项checklist)：为避免 1 Mbps 公网串行冷拉 GHCR 耗时 30+ 分钟，CN 发布在 Runner 侧用 `scripts/sync-cn-acr.sh` 并行同步 6 个镜像到深圳 ACR 个人版（固定 `:cn-latest` 防止 200 Tag 上限），三台 ECS 在 `deploy-cn.sh` 并行 `prepare` 且从 VPC 内网按精确 digest 拉取。阿里云 ACR 个人版会拒收 BuildKit 默认附带的 OCI provenance attestation（`application/vnd.oci.empty.v1+json`），同步前须从源 index 中剥离并仅复制 `linux/amd64` 镜像 manifest。

- 2026-12-23 [深圳首发](../../docs/deployment.md#深圳维护窗口操作)：[预检日志](https://github.com/johanchow/duxue/actions/runs/51218092342/job/158208065070) 中同一 651.5 MB 层在三机分别下载 58、1116、578 秒，串行冷拉不计入停服时间。首次维护标记须由 `duxue` 创建，仅目录可写不能保证 `touch` 已有 root 文件成功。

- 2026-12-23 [首次拆机](../../docs/deployment.md#深圳维护窗口操作)：候选镜像预检与停服分离，未明确选择模式必须拒绝执行。旧 API/Web 的维护标记与 Admin 分开，否则切换后重新开放 Admin 会让 DNS 缓存用户访问已退役的上游。

- 2026-12-23 [深圳入口检查](../../docs/deployment.md#深圳维护窗口操作)：新 API 仅主域及 `create` 共用证书。`/run` 挂载为 `noexec`，不能直接存放可执行 Certbot 钩子。计时器启动不代表能续期，切流后需切换验证方式并演练。首次 `prepare` 前注意初始化维护标记。

- 2026-12-23 [三机预检](../../docs/deployment.md#三当前需要改造的事项checklist)：候选配置与运行配置分开；Compose 静态检查不验证镜像拉取和容器运行。工作流校验 `main` 不等于 GitHub 环境已限制分支。

- 2026-12-23 [逻辑库分配](../../docs/deployment.md#本地调试与测试环境约定)：默认账号不再通过业务库启动校验；逻辑库编号不能替代频道前缀。三机独立验证托管账号不等于服务已切换，首次切换按[部署清单](../../docs/deployment.md#三当前需要改造的事项checklist)执行。

- 2026-12-23 [Redis 隔离与验收](../../docs/deployment.md)：发布排空检查与应用必须使用同一命名空间；托管实例账号不是按键隔离的 ACL，未验证权限时不能给本地分发生产实例的读写账号。

- 2026-12-23 [深圳维护窗口](../../docs/deployment.md#深圳维护窗口操作)：三份构建成功不等于上线；只以统一发布结果与线上验收为准。发版预检须实时访问 Admin，业务运行仍保留 last-good 恢复。角色脚本未在 ECS 上执行，首次拆机、维护开关及备份需先核实。共享部署公钥不等于共享主机密钥；本机 SSH 成功也不能证明 Actions Secret 匹配。初始化验收见[部署清单](../../docs/deployment.md#三当前需要改造的事项checklist)。

- 2026-12-23 [部署清单第 3、4 项](../../docs/deployment.md#三当前需要改造的事项checklist)：行锁在提交时释放，批内报告函数不得自行 commit；丢失付费提交回执后不能按“未提交”重试。Server 需显式选择 Compose profile，Admin 私网叠加文件尚未接入单机流水线。

- 2026-12-23 [三节点部署清单](../../docs/deployment.md#三当前需要改造的事项checklist) 第 6–8 项完成仓库基线。课件入队异常不代表消息未送达；禁止本机补跑。Compose 2.29.2 不识别 Web 网络 `gw_priority`，不应删除网络约束绕过校验。

- 2026-12-23 [维护窗口发布](../../docs/deployment.md#24-维护窗口发布目标流程)：不兼容迁移后仅回退镜像可能无法启动；当前自动发布工作流尚未实现维护窗口门禁。

- 2026-12-23 [双队列部署基线](../../docs/deployment.md#三当前需要改造的事项checklist)：预取限制不能抢占已运行的课件任务；按短任务等待和业务时效决定是否拆队列。Compose 配置通过不等于三机已切流。

- 2026-12-14 移除代码层按 `DEPLOY_REGION` 隐式猜测供应商的兜底分支（51 passed + `ruff` 通过）：
  - `settings.py`（`AI_DEFAULT_PROVIDER`）、`captcha.py`（`CAPTCHA_PROVIDER`，并恢复 `_client` 命名修复 `test_guardian_captcha.py`）、`identity.py`（`SMS_PROVIDER`）全部改为纯环境变量显式驱动，消除「`.env.prod.cn` / `.env.prod.us` / 代码兜底」三套维护问题；`.env.example` 与本机 `.env` 显式补齐 `DEPLOY_REGION`、`AI_DEFAULT_PROVIDER`、`CAPTCHA_PROVIDER`、`SMS_PROVIDER`、`IMAGE_PROVIDER`。

- 2026-12-14 国际化 Phase 4 前端双端 i18n 基础设施、全量工作台双语化与请求头透传闭环（`duxue-web` 18 passed + `tsc` + `next build` 通过；`duxue-app` 228 passed 通过；零 DB 迁移）：
  - **`duxue-web`（Next.js）**：新建零依赖强类型 `src/i18n/`（`messages.ts`、`I18nProvider`、`useI18n`、`pick` 与全局唯一 `<LanguageToggle />`，`localStorage` 持久化 `duxue_ui_locale` 并同步 `document.documentElement.lang`）；`src/api.ts` 与 BFF `pages/api/[...route].ts` 自动携带并透传 `Accept-Language` / `X-Timezone` / `X-Response-Locale` / `X-Content-Locale`；`Workspace.tsx` 导航态去中文化（`'workbench' | 'library'`），并将 `Landing.tsx`、`Workspace.tsx`（含侧栏底部「下载知芽 App / 绑定登录方式 / 退出登录」、输入框「说说你想做什么 / 上传材料 / 开始生成」、推荐卡片、资源库、弹窗与状态提示）、`Artifact.tsx`、`CaptchaButton.tsx`、`MaterialPreview.tsx`、`BlockRenderer.tsx`、`MathStageHost.tsx`、`ChatMediaGallery.tsx`、`workbench.ts`、`useArtifactWorkbench.ts` 全部纳入中/英双语切换；`pages/index.tsx` 与 `pages/auth-captcha.tsx` 页面标题/错误态双语化。
  - **`duxue-app`（Flutter）**：`pubspec.yaml` 接入 `flutter_localizations`（`intl ^0.20.2`、`generate: true`），新增 `l10n.yaml`（`nullable-getter: true` 保证既有无代理单测不回退）与 `lib/l10n/app_zh.arb` / `app_en.arb` 生成 `AppLocalizations`；新增 `lib/core/locale_provider.dart`（`APP_REGION` 编译期常量，非 `cn` 默认 `en-US`，`flutter_secure_storage` 持久化）；`ApiClient` 拦截器自动注入 `Accept-Language`；`guardian_report_view.dart` 移除 `UTC+8` 硬编码改为设备本地时区；`login_page.dart` 接入顶部语言切换与双语文案。

- 2026-12-14 国际化 Phase 3 后端多语言上下文与去东八区硬编码落地（`duxue-server` 63 passed + `ruff` 通过）：
  - **6 维本地化上下文与 LLM 语言便签**：新建 `app/infrastructure/i18n/locale_context.py` 定义 `LocaleContext(deployment_region, ui_locale, response_locale, content_locale, timezone, curriculum)` 与 `ContextVar`；`app.py` 挂载 HTTP 中间件解析 `Accept-Language` / `X-Timezone` / `X-Response-Locale` / `X-Content-Locale`；`components.py:invoke_json_component` 保持 `system` Prompt 字节完全不变（保护 KV Cache），在 `user` 侧（兼容纯文本与多模态列表）自动附带语言便签；`html_sandbox.py` / `scene_spec.py` 动态注入 `<html lang>`。
  - **用户表扩展与去东八区硬编码**：新增 Alembic 迁移 `20261214_52_user_locale_timezone_curriculum.py` 为 `users` 增可空列 `ui_locale`/`timezone`、`user_wards` 增 `curriculum`；`calendar.py` / `tutoring_evidence.py` 按用户/观察/请求时区计算本地日期，`celery_tasks.py` 切为 `UTC` 时区。
  - **邮件与晚间报告多语言**：`email.py:send_email_code` 按 `ui_locale` 发送中/英验证码邮件；`evening_reports.py` 持久化 `summary_code`、`content_locale` 并按语言渲染 `summary`。

- 2026-12-14 国际化 Phase 2 海外基础设施适配落地（Cloudflare Turnstile + 海外邮箱优先登录 + 非 LLM 优雅降级 + `.env.prod.cn`/`.env.prod.us` 规范）：
  - **Cloudflare Turnstile 前后端抽象**：`duxue-server/app/infrastructure/messaging/captcha.py` 支持 `CAPTCHA_PROVIDER=aliyun|turnstile`（国内默认 `aliyun`，海外配置 `TURNSTILE_SECRET_KEY` 走 Cloudflare `siteverify`）；`duxue-web` 新增 `src/lib/captcha-config.ts` 并扩展 `CaptchaButton.tsx` 支持 Turnstile `managed` 显式执行模式（`next.config.ts` CSP 放行 `challenges.cloudflare.com`）。
  - **海外邮箱优先与非 LLM 能力降级**：`identity.py` 新增 `SMS_PROVIDER=pnvs|disabled`（非 `cn` 默认 `disabled`，清晰提示仅支持邮箱验证码）；`image_tools.py` 新增 `IMAGE_PROVIDER=dashscope|openai|disabled` 防止海外无 `VLM_API_KEY` 误拼 DashScope 原生路径；`aliyun_tts.py` 支持独立 `TTS_ACCESS_KEY_ID`/`SECRET` 并无凭据时稳定返回 `not_configured`。
  - **部署配置与环境文件规范**：`duxue-web/deploy/docker-compose.yml` 与 `deploy.sh` 参数化域名与 Captcha（支持宿主机 `web.env`，保留容器内网地址契约）；新增 `.github/workflows/server-deploy-us.yml`（仅手动触发 `production-us`），`server-deploy.yml` 兼容 `.env.prod.cn` 与旧 `.env.prod`；本机环境文件统一为 `.env.prod.cn` / `.env.prod.us`（均被 `.gitignore` 忽略、字段顺序对齐）。验证：`duxue-server` 24 passed + `ruff` 通过，`duxue-web` 16 passed + `tsc` + `next build` 通过。

- 2026-12-13 国际化 Phase 1 底座落地（S3 对象存储 + AI 多 Provider 网关 + Admin 二维发布指针与 Model Profiles，设计事实源见 [topic-internationalization.md](../../docs/technical/topic-internationalization.md)）：
  - **S3 存储抽象**：`duxue-server` 新增 `boto3` 与 `S3Storage`（`object_storage.py`、`STORAGE_BACKEND=s3`，支持 IAM Role 免密与显式 AK/SK，`immutable=True` 签入 `If-None-Match: *` 条件写）；App / Web / Go Gateway 保持预签名 PUT 零改动。
  - **AI 多 Provider 网关**：新建 `app/infrastructure/ai/providers.py`（`ProviderAdapter` / `ProviderRegistry` / `DashScopeAdapter` / `BedrockAdapter`，预留 `OpenRouterAdapter` 扩展点）；`BedrockAdapter` 走 `boto3 bedrock-runtime` `converse`/`converse_stream`（自动处理 Claude 思考预算、省略 `temperature`、过滤 `reasoningContent` 与 base64 图片块）；`settings.py` 新增 `DEPLOY_REGION`（非 `cn` 默认 `bedrock`），不再无条件强校验 `VLM_API_KEY`。
  - **Admin 单一 Bundle + 二维指针 `(environment, region)`**：`definitions.py`/`admin_bundle.py` 支持可选 `routing/model-profiles.json`（不限定槽位数量）、`ModelDefinition` 可选 `provider`/`profile`/`region_overrides`，`compile_bundle(bundle, region=...)` 按区展开且不破坏 `compatibility` 指纹，100% 兼容历史无 `profile`/`provider` 快照；`ReleaseRuntime` 新增 `expected_region` 并严格保留 `expected_environment == "prod"` 的 `image_review.require_configuration` 生产保护；`duxue-admin` 落地 `010_region_release_pointers.sql`（保留单库单环境名触发器，存量指针平滑回填为 `region='cn'` 并初始化 `us`/`sg`，`/internal/release` 无 `region` 参数默认回退 `cn`）及发布页/调试抽屉区域切换。
  - **验证与迁移**：本机测试 Admin 库 `duxue-admin-test` 已应用 `010_region_release_pointers.sql`（原 `(test, cn)` 指针 `generation=34` 无损保留，新增 `us`/`sg` 指针）；`duxue-server` AI/`agent_specs`/新增单测全绿、`duxue-admin` 75 passed + `tsc` + `next build` 通过。海外首台 AWS 机器已开在 `us-west-2`（`duxue-us`，RDS PG 18.3，S3 `duxue-us-objects`/`duxue-us-camera`），待挂 IAM Role / EIP / 域名证书 / SES / Turnstile 后进入 Phase 2 部署。

- 2026-12-09 互动课件多模态原图透传、双区解析规范与模型升档（Admin `working-draft` `rev=17`，digest `f06785b0695ea855a86881e9ba8f7eba5ce1f637a5bc23076b432ed90e33e22e`，`preflight` 通过）：
  - **模型与超时收敛**：`thinking_policy.supports_json_object_with_thinking` 放开 `qwen4-max` 与 `glm-5.3`/`glm-5.4`；`parallel_routes.collect_solve_routes` 预算上限升至 `150s`；Admin 中 `tutoring.blueprint-planner` 用 `qwen4-max`（`thinking_effort=medium`, `120s`）、`tutoring.blueprint-backup` 用 `deepseek-v4.1-flash`（`thinking_effort=high`, `32768`, `120s`，精简 3 字段 Prompt）；`courseware.author` 与 `courseware.revise` 均切为多模态 **`qwen4-max`（`thinking_effort=medium`）**（实测 `deepseek-v4.1-flash-1017` 开 `high` 写大 HTML 会把 24K 输出全耗在思考中导致截断）。
  - **修订空补丁自愈与修复容错**：`ModelDirectorAdapter.draft_revision` 将 `search == replace` 空补丁与空返回纳入自动重试并保留原题图片 `image_parts`，同时新增 `_preserve_referenced_runtime_libs` 按确定性 JS/DOM 符号自动保留仍在使用的运行库（不改 Prompt，且不影响显式 `[]` 移除未使用库）；`mathstage_workflow.py` 在 `review_repair` / `sandbox_repair` 异常时不直接中断整条任务，回流循环或保底交付已过沙箱草稿 / `fallback_only`。
  - **原图透传与双区布局**：`mathstage_workflow.py` 与 `ModelDirectorAdapter.draft_initial`/`draft_revision` 全链路透传原题图片（`source_image_urls`）。Prompt 与 `courseware.review` 固化“具体习题采用动态舞台 + 默认可见分问完整解析与答案区、内置过程时间轴与图层开关且禁改原题已知数值；仅概念理论课开放参数修改”。

- 2026-12-08 互动课件根因修复与 Admin 模型升档（Phase 1 + Phase 2）：
  - **Admin 运行配置同步（`working-draft` rev=6, digest `a9333bf283218248ac32f9bf9fb0e2e4345f8da01d36fc2721b63692e1131e96`，`preflight` 通过）**：`tutoring.blueprint-planner` 主模型升档为 `deepseek-v4-pro`（`timeout_ms=120000`），`tutoring.blueprint-backup` 升档为 `qwen4-max`（`timeout_ms=90000`）；`courseware.plan` 同步至 v2 契约（消除 `contract_error` 与 `runtime_libs` 丢失）；`edu.skill-planner` 同步补齐 `source_image_refs`；`courseware.author`/`courseware.review` 增补原图几何拓扑对照与参数方程采样绘图约束。
  - **代码门禁与可观测性**：`telemetry.record_llm_failure_audit` + `QwenProblemSolverGateway._invoke_once` 与 `plan_primitives` 补齐 `invoke_failed` 审计落盘消除超时黑盒；`mentor_baseline_cache.build_baseline_from_solution` 修复 `missing_problem_context` 被“无法作答”解释性 `final_answers` 绕过的漏洞；`html_sandbox_executor/server.py` 与 `html_sandbox.py` 新增 `require_direct_interaction` 确定性门禁（非纯 `arith` 课件拦截仅含翻页/重置按钮的静态 PPT，同时支持 `<select>` 探活）；`mathstage_workflow.py` 与 `ModelPedagogicalJudgeAdapter.review` 透传原题图片给审稿裁判，`ModelDirectorAdapter.draft_initial` 对无解法基线的 `low_confidence` 注入诚实红线提示。

- 2026-12-08 MathStage v2.0 架构收敛（原生 Web 生态优先 + 原生 DOM 真交互烟测 + 强路径）：
  - **必读需求与演进复盘**：在 [topic-mathstage-interactive.md](../../docs/technical/topic-mathstage-interactive.md) 顶部置顶【必读 · 核心需求目标】（清晰讲解、分步不剧透、改参/拖动立刻实时联动类 GeoGebra、高首通率、真实交互门禁）；实测确认冷门库 JSXGraph（`board-v1`）与上游 `plan` 预编 `learning_actions` 是拉高失败率的主因。
  - **代码收敛**：`PRIMITIVE_CATALOG` 移除 `board-v1`/`reactive`（`SUPPORTED_RUNTIME_LIBS` 与既有运行时仍保留兼容历史版本）；`plan_primitives()` 仅对确定性 `arith` 走快路径，其余动态 2D/3D 交互统一路由至强路径 `courseware.author` 且不再向下游强绑上游编造的 `learning_actions`；`ModelDirectorAdapter.draft_initial` 直接注入原生 SVG/Canvas 2D + Pointer Events + 11 类标准 K12 交互指引；`html_sandbox_executor/server.py` 新增 `_exercise_native_controls` 自动探测并真实驱动原生 `<input type="range">`/`checkbox`/`<button>`/`[data-draggable]` 并保留 `pageerror` 调用栈回传。

- 2026-12-07 MathStage 全学科互动双轨离线内核（Phase 1 + Phase 2 核心）落地（63 passed + Playwright 交互烟测通过，零 DB/Admin 快照破坏）：
  - **全理科通用反应式基座**：新增 `vendor/mathstage-reactive.js`（零依赖 MIT，`window.MathStageReactive`），实现 `createStore`/`derived`/11 类标准交互原语（`slider`/`toggle`/`stepper`/`playback`/`presetButtons`/`resetButton`/`predictVerify`/`bindDrag`/`bindHotspots`）与全局注册表 `window.__MATHSTAGE_CONTROLS__`；在 `assemble_sandbox_html` 中作为基础运行时始终前置注入，因此不改动 `mathstage.py` 的 `Literal` Schema（避免破坏现有 Admin 快照 `compatibility` 摘要），且任一学科课件零遗漏可用。
  - **动态几何约束内核（JSXGraph）**：引入离线 `jsxgraph@1.10.1`（MIT，`jsxgraphcore.js` + `jsxgraph.css`），在 `mathstage-geom.js` 新增声明式 `window.MathStageBoard`（自由点 `point`、路径动点 `glider`、交点/垂足 `foot`/中点/函数曲线与 `onUpdate` 联动，自动注册控件并接入 `resetAll`）；`mathstage-physics.js` 的 `optics` 支持 `draggableObject: true` 直接拖动物体并在 $F/2F$ 临界点吸附。
  - **Playwright 交互行为自动验收**：`html_sandbox_executor/server.py` 放宽 `MAX_WIRE_BYTES` 至 `4_000_000`，在首屏健康检查后自动枚举至多 6 个非重置标准控件执行 `applyTestStep()`，断言零报错且值或画布确有变化，随后 `resetAll()` 恢复初态截首屏图；新增 `tests/unit/tutoring/test_mathstage_interactive_engine.py` 覆盖真实拖拽约束、光学拖物及假控件/崩溃控件拦截。设计事实源见 [MathStage 全学科交互引擎专题](../../docs/technical/topic-mathstage-interactive.md)。

- 2026-12-07 修复互动课件在 Celery Worker 离线沙箱预运行报 `ModuleNotFoundError: No module named 'html_sandbox_executor'` 并纳入独立 HTML 沙箱正式部署（11 passed + `ruff` + `bash -n` + `docker compose config` 通过）：
  - **根因**：正式与本地 Worker 此前以裸 `celery -A ...` 脚本启动，Celery 加载应用时用 `cwd_in_path()` 临时插入工作目录、加载完即移出 `sys.path`，导致任务运行期懒导入顶级包 `html_sandbox_executor` 必败；且 `server-deploy.yml` 未部署 `docker-compose.sandbox.yml`。
  - **修复**：`duxue-server/docker-compose.yml`（`worker`/`solving-worker`/`beat`）、`scripts/dev_local.sh` 及 `README.md` 统一改为 `python -m celery ...`，业务代码保持零侵入；`html_sandbox_executor/Dockerfile` 补装 `fonts-noto-cjk` 防止中文截图变方框；`.github/workflows/server-deploy.yml` 纳入 `duxue-html-sandbox` 镜像构建推送与 `docker-compose.sandbox.yml` 拉起。
  - **验证**：新增 `tests/unit/test_celery_entrypoint_import.py` 用真实 Celery 子进程与隔离 `filesystem://` 队列证实旧入口复现 `ModuleNotFoundError`、新入口通过；更新 `tests/unit/test_server_deploy_services.py` 锁定 `python -m celery` 与 `html-sandbox` 发布契约。部署上线后须在正式 `worker` 容器经 `HTML_SANDBOX_SOCKET` 预运行最小中文 HTML 验收。

- 2026-12-06 互动课件前端轮询容错与中长期架构优化（服务端 79 passed + `duxue-web` 12 passed + `tsc` 通过，零 DB 迁移）：
  - **前端轮询瞬断退避重试**：`duxue-web/src/api.ts` 在抛出的 `Error` 上附带 `status`；新增 `duxue-web/src/features/artifact/hooks/pollingPolicy.ts` 并接入 `useArtifactWorkbench.ts`，对生成/修订中的互动课件遇到网络断开、5xx 或 429 时执行最多 5 次递增退避重试（`1.5s→8s`），4xx 确定性错误不重试，避免单次热重载或网络抖动导致轮询永久中止。
  - **课件生产迁入 Celery Worker + Redis 状态共享**：`app/workers/celery_tasks.py` 新增 `duxue.produce_courseware_initial` 与 `duxue.produce_courseware_revision`（透传 W3C `traceparent` 保持 OTel/Langfuse 链路连通），`guardian_courseware.py`（含 `start_courseware_from_turn`）优先投递 Celery、broker 异常时优雅回退本地后台任务；`mentor_courseware_store.py` 补齐 `_resolve_redis_url()` 回退 `settings.redis_url`，修复 `REDIS_URL` 为空而使用 `REDIS_HOST/PORT` 时 API 与 Worker 状态存储隔离的问题。
  - **长输出流式防误杀 + 前置求解基线复用**：`app/infrastructure/ai/components.py` 对 `max_tokens >= 8192` 的非思考 JSON 调用同样启用 `stream=True`（保持 `enable_thinking=False` 与 `response_format=json_object`），避免 `deepseek-v4-pro` 生成 24K 互动课件跨过 120s 非流式读超时误触发 fallback；新增 `app/infrastructure/persistence/mentor_baseline_cache.py`（Redis + 内存 30m TTL），`guardian_mentor.py` 写入、`ProblemSolvingAclAdapter.solve_and_verify` 命中即复用，消除从讲解切互动课件时的重复双路求解。

- 2026-12-06，测试 Admin 草稿 rev2 发布为序号 23（运行版本 30），完整 85 文件同步为正式序号 13（运行版本 14），摘要 `c0604fda03596353865b4372550f3b2b3eea6ec011aff990c3e124bacb27a834`。与上一版相比，唯一配置差异是 `edu.creative-author` 的工具调用契约与提示词。两库备份已校验，完整包逐项回读一致，工作草稿均已发布。为避免旧部署流程的固定地址冲突和 OpenTelemetry 依赖问题，常规 Server 任务在部署之前取消；运维任务 47585409884 用已验证依赖层构建 `606ac3a`，临时容器验证后切换，新镜像 `sha256:c94c8e51c1ee…`。切换时公开 API 短暂返回 502，最终 API、Admin、Guardian Web 均返回 200，正式 API 与两类 Worker 共 5 个进程回报 R13 `loaded`。备份及回读证据在忽略目录 `duxue-server/var/qa/admin-promotion-20261206.Vc1jSw/`。

- 2026-12-06，PR 前用全新 Python 3.12 跑全量时，导师距离证据契约偶发拿不到应触发备用求解的证伪。该契约测试通过真实符号计算核验公式与回退路由，隔离进程、超时和网络限制由数学执行器专项测试覆盖。

- 2026-12-06 异常/超时治理规范与 `edu.creative_studio` 路线 B（`EduAgentOrchestrator` Tool-Calling Loop）落地：
  - **统一错误翻译与超时预算**：[design-agent.md §六](../../docs/technical/design-agent.md) 新增异常、重试与超时治理章；`app/agent_runtime/primitives.py` 新增零业务依赖 `ToolExecutionError`，`registry.py`（`ToolExecutor`）拦截并翻译为闭集 `ToolErrorCode`（写入 OTel `agent.error_code`）；`image_tools.py` 捕获 `httpx.TimeoutException`/`HTTPStatusError`/`RequestError` 翻译为 `tool_timeout`/`tool_unavailable`（不再吞为 `execution_failed`）并消费 `remaining_model_time()`；`media.generate_image`/`media.edit_image` 上限升至 `205000ms`、`artifact.create_or_revise` 升至 `200000ms`（`tool.schema.json`/`ToolSpec` 上限 `300000ms`），App `api_client.dart` 对应接收超时提至 `210s`。
  - **`creative_studio` 切入 LLM Tool-Calling Loop**：`CreativeDraft` 新增 `action="call_tool"|"respond"` 与 `tool_call`（`contracts()` 保持历史 Admin 快照向后兼容）；`media.generate_image` / `media.edit_image` 在 `persist_asset=True` 时返回轻量 `asset_key` 句柄而非 base64；`build_creative_document` 由 `EduAgentOrchestrator`（`loop.py`）驱动，LLM 可直接同步生图、在 `tool_timeout`/`tool_unavailable` 回流后自主改调 `web.search(mode="image")` 诚实交付 `photo` 参考图，且强校验 `image_asset.asset_key` 只能引用本轮工具生成或既有版本资产（防编造）；`delivery_summary` 对未生成 `illustration` 占位块明确提示“插画正在后台生成”；`artifact_media_async.py` 映射 `ToolErrorCode` 为可读中文。
  - **Admin 测试草稿同步**：通过 `scripts/upgrade_edu_workspace.py` 更新并回读验证本地 Admin `working-draft`（`id=87a5475a-1798-4d53-934a-9599e9018372`, `revision=2`, `digest=c0604fda03596353865b4372550f3b2b3eea6ec011aff990c3e124bacb27a834`），`python -m app.agent_specs preflight` 通过。

- 2026-12-05 Agent 可迭代交付（Draft-First, Honest-Labeling）与 3 层 4 核心目录收编（服务端 `1298 passed`、`duxue-web` 构建 + `7 passed`，零 DB 迁移）：
  - **运行原语统一与分级 Gate**：新建 `app/agent_runtime/primitives.py` 唯一定义 `ToolErrorCode`、`ToolResult`、`GatePolicy`、`GateVerdict`、`GateOutcome`；`agent_specs/verdicts.py`、`agent_runtime/registry.py`、`agent_runtime/gates.py` 共用同一协议；`definitions.py` 允许 `standard` Gate 配置 `deliver_with_warning`（`protected` 代码硬锁禁止放宽），`runtime.py` 支持 `allow_unknown_gates`。
  - **动态 Loop 错误回流与保底收敛**：`app/agent_runtime/loop.py`（`EduAgentOrchestrator`）将 `tool_error` 回流下一轮 planner 而不再提前 `return failed`；`protected` Gate 拒绝（`deny`）回流 `gate_feedback` 改写至多 2 次（`unknown` 仍直拦）；`standard` Gate 附带 `warnings` 放行；步数耗尽执行 1 次 `force_respond=True` 保底收敛步。
  - **产物交付成色拆分与草稿降级**：新建 `app/contexts/artifact_workspace/domain/delivery.py` 定义正交值对象 `DeliveryGrade`（`verified|draft_needs_review|fallback_only`）、`ReviewWarningCode` 与收缩后的 `ProductionFailureReason`；`mathstage_workflow.py` 在内容安全通过前提下，审核未过/裁判 `unknown`/预算触顶发布 `draft_needs_review`，沙箱耗尽且有静态骨架发布 `fallback_only`（`"publishing"` 条件仅对 `verified` 强制要求双门禁）；`creative_studio.py` 软验收未过保留最后可用草稿并附 `能力与校验说明` 不再抛 422；`duxue-web/src/Artifact.tsx` 新增非阻塞审校提示条、「按提示继续修复」按钮与静态降级展示。
  - **Flutter App 内联媒体与 Admin 工具绑定收口**：`duxue-app` 按 L0–L4 新增 `chat_media.dart`、`chat_media_gallery.dart` 并接入 `guardian_question_page.dart`（支持 base64/https 图片点击缩放查看大图及 audio/video/unknown 前向降级）；`selected_skill.py` 自动清洗正文中的 `![...](photo_ref:...)` 内部标记并将 `_collect_inline_media` 上限提至 5 张；`education_workspace.py` 与 `upgrade_edu_workspace.py` 对齐 Admin 真实 Tool ID（`tutoring.web_search`/`tutoring.inspect_image`/`tutoring.math`）并覆盖清理 `edu.skill-planner` 旧 Prompt 残留（测试 Admin `working-draft` 已更新至 `revision=4`）。
  - **顶层编排 `edu-skill-runner` 与 `edu.general-agent` 拆分**：将 `edu.skill-planner`（纯路由）与 `edu.general-agent`（独立 Prompt/模型 + Admin 可配只读 `tools`，受 `unit.tools ∩ RolePolicy.base_tools` 约束）拆开，并新增多节点顶层 Workflow `workflows/edu-skill-runner.json`；`education_workspace.py` 新增按工作流粒度映射的 `superseded_single_node_workflows()` 保证未升级旧快照继续兼容；改造 `scripts/upgrade_edu_workspace.py` 与 `duxue-admin/scripts/setup.ts`（`import-upgrade -`）直连 Admin 读写与回读校验（零本地 JSON 落盘，含 `_normalize_json_numbers` 对齐 Python/Node 摘要）；已升级本地测试 Admin `working-draft`（`id=c5a1bb07-23bd-4fd8-92ef-0ed020d3b80c`, `revision=2`, `digest=40ff93296a6c2dfb7164a9015c6a270297a1ad1616a032bc6211ced264a5c7cd`）并回读核验通过。
  - **对话内联可扩展媒体（`reply.media[]`）**：在 `agent_entry/selected_skill.py`（`_collect_inline_media`）打通 `general` 模式 `web.search(mode="image")` 自动下载校验并直出 `ChatMediaItem[]`（同时前向兼容 `audio`/`video`），不再强行路由到 `edu.creative_studio` 创建多余 `EduArtifact`；`duxue-web` 按 L0–L4 新增 `src/api/chat-media.ts`、`src/renderers/ChatMediaGallery.tsx` 并接入 `Workspace.tsx` 聊天气泡（未知 `kind` 降级为来源卡片、拦截非安全 URL）。
  - **照片局部降级与一键本地调试**：`creative_photos.py` 移除多图多余的整篇总审，单张照片失败仅移除该块并记录 `partial_media_dropped` 交由 `creative_studio.py` 附 `能力与校验说明` 交付剩余内容（仅澄清或 0 块可交付时才抛 `PhotoUnavailable`）；新增 `duxue-server/scripts/dev_local.sh` 一键启动 FastAPI + Celery `celery`/`solving` 双队列 Worker。
  - **物理目录收编**：36 个文件 + 3 个声明目录迁入 `app/agent_runtime/`、`app/application/agent_entry/`、`app/application/capabilities/{courseware,creative,workspace,tutoring,observation,shared_tools}/`，彻底移除旧目录 `application/{agent,process_managers,workflows,tools}/`；`app/agent_specs/` 保留为 Admin 配置快照加载与 CLI 调试兼容面；`creative_tools.py` 的 mermaid 资产路径同步升为 `parents[3]`。事实源见 [design-agent](../../docs/technical/design-agent.md)、[design-server](../../docs/technical/design-server.md) 与 [domain-artifact-workspace](../../docs/technical/domain-artifact-workspace.md)。

- 2026-12-04 服务端应用层边界与旧路由清理：在 `duxue-server/AGENTS.md` 固化 `app/application/` 七个子目录（`commands`/`queries`/`workflows`/`process_managers`/`tools`/`agent`/`ports`）硬边界及 `LEGACY / DO NOT EXTEND` 禁令；为仍被客户端依赖的过渡期路由（`evaluation.py`、`behavior.py`、`companion.py`、`guardian_experience.py`、`guardian_courseware.py`、`creative_works.py` 及 `study.py` 的 `start-cues`）添加文件头/端点 `LEGACY / DO NOT EXTEND` 标注；删除已退场/无调用的旧端点（`memory.py` 整文件、`behavior.py` 3 个、`device_ingestion.py` 4 个、`study.py` 7 个、`companion.py` 4 个、`guardian_experience.py` `/turn`、`guardian_courseware.py` 与 `creative_works.py` 旧列表端点）并同步迁移受影响测试至 `/v1/agent/turns` 与 `/v1/artifacts`。

- 2026-12-04 作业批改超时根因修复与 K-12 四态批改/红半勾补齐：`artifact.create_or_revise.json` `timeout_ms` 由 `30000` 提至 `90000`（解决 VLM 读图后 `collect_solve_routes` 仅剩 ~13–16s 导致 `T2_alternative` 超时降单路）；`image.annotate_overlay` 新增红半勾（`partial` / `half_check`）；`edu.answer-compare` 扩为四态 `correct|partial|incorrect|uncertain` 与可选分值 `score_earned`/`score_possible`，`verified_blocks` 透传用户 `request`，`workspace_documents.honest` 允许 `partial`；同步补充 `verify(stem)` 与 `problem_solving._invoke_once` 失败诊断日志。事实源见 [domain-artifact-workspace](../../docs/technical/domain-artifact-workspace.md)。

- 2026-12-03 成人工作台逐题核验准入收敛（`education_workspace.verify`）：不再为乘号 `x` 等算式印刷格式写正则特例，改由通用证据规则判定——`ready + high` 直接采信；或 `status in {"ready", "low_confidence"}` 且满足双路独立求解一致（`route_count >= 2`、`comparison == "consistent"`）、无题干争议（`not stem_disputed`）、无小问缺失且无锚点矛盾（`anchor_verification != "contradicted"`）时形成参考基准（解决模型未产出引擎可执行锚点导致 `anchor_verification="unknown"` 被 `DossierConfidencePolicy` 压成 `low_confidence` 的误杀）；不改变 `Tutoring` 学生答疑的 `high`-only 门禁。事实源见 [domain-artifact-workspace](../../docs/technical/domain-artifact-workspace.md)。

- 2026-12-03 补齐四项 K12 核心教育资源与工具收编（318 passed + `duxue-web` 生产构建通过，零 DB 迁移）：
  - **PPTX / DOCX 确定性导出**：新增 `app/application/tools/office_export.py`（`python-pptx` / `python-docx`），支持将 `EduArtifact` 结构化块导出为 16:9 `.pptx`（含封面、题目卡、演讲者备注、图片嵌入与复核标注）与 A4 `.docx`，并经 `compile_artifact_bytes`、`/v1/artifacts/{id}/export?format=pptx|docx`、`artifact.compile_export.json` 及 `duxue-web/src/Artifact.tsx` 一键导出接通；导出后均执行 ZIP 魔数与回读校验。
  - **多格式附件解析 Tool（`media.parse_attachment`）**：新增 `app/application/tools/attachment_parser.py` 与声明 `tools/media.parse_attachment.json`（纳入 `_OPTIONAL_PHASE1_TOOLS` 兼容旧快照），基于 `pymupdf` / `python-docx` / `python-pptx` 实现 PDF（文本 + 页码切片 + 低文本扫描页自动光栅化 PNG）、DOCX（段落/表格/内嵌图）、PPTX（逐页文本/表格/演讲者备注）受控只读解析与 Zip 炸弹/体积上限防护，并挂入 `edu.worksheet_grading` / `edu.lesson_pack` / `edu.creative_studio`。
  - **统一 Agent Tool Placeholder 收编**：移除 `app/application/tools/core_tools.py` 中的 `_unimplemented_placeholder`；`math.compute` 默认回退 `app.bootstrap.math_engine.math_engine()`，`problem_solving.solve_and_verify` 默认校验成人角色并调 `education_workspace.verify`，`artifact.get_view` 默认走 `workspace_documents` / `artifact_workspace` 只读视图，同时保留 `ctx.extras` 注入覆盖以兼容现有编排与单测。
  - **初高中数理化视觉原语（`geom` / `physics` / `chem`）**：在 `app/infrastructure/media/vendor/` 新增离线零依赖原语 `mathstage-geom.js`（坐标系/函数/三角形辅助线/圆周角）、`mathstage-physics.js`（受力分析/串并联电路欧姆定律/透镜成像光路）与 `mathstage-chem.js`（发生与集气装置/1–20号原子离子结构/酸碱滴定 pH 曲线），接入 `html_sandbox.py` 渐进披露目录与 `mathstage.py` 契约；直接切为统一 6 原语契约（不再兼容旧 3 原语快照），并同步更新 `scripts/upgrade_mathstage.py` 与 `tests/fixtures/mathstage-admin.json`。

- 2026-12-03 评测三组失败定向修复：`media.generate_image.json` / `media.edit_image.json` `timeout_ms` 由 `30000` 提至 `90000`（`call_image_model` HTTP 超时 `85s`）以覆盖百炼 `qwen-image-3.0` 约 40s 实测耗时，单图 `illustration` 补 `direct_image_export=True`；`creative_studio.py` `review_delivery` 对 `source_op=="image_annotate"` 原图批改跳过 `check_arithmetic` 全等式误杀（避免学生错答被当 AI 算错）并把 `invalid_model_candidate` 转为可重试反馈；`creative_photos.py` 在 `photo_ref` 下载失败切备选图时同步重绑 `caption` 与相邻 `markdown` 块中的 `source_url`/`source_title`，避免元数据张冠李戴，且 `render_artifact_html` 在照片来源栏附带真实 URL。

- 2026-12-02 图像工具体系补齐与原图交付优化：落地 `app/application/tools/image_tools.py` 四个确定性/编辑工具（`image.inspect_crop` 只读放大看图、`image.crop_region` 无损裁片、`image.annotate_overlay` 原图红笔叠加与防重叠校验、`media.edit_image` 语义改图），并在 `tool_catalog.py`/`role_policy.py`/`core_tools.py` 注册；`CreativeBlock.kind` 收紧为 8 种闭集 `Literal`（移除 `inspect_crop`/`bbox`/`mark_anchor` 旧快照兼容垫片）；`creative_studio.py` 同步物化裁图与批注块并跳过纯待生成 `illustration` 的前置占位符验收死循环；`creative_tools.py` 对 `direct_image_export=True` 的单图资产直接返回原 PNG 字节而非 HTML 卡片截图；`media.generate_image` 与 `media.edit_image` 默认复用百炼 `VLM_API_KEY` + `VLM_API_BASE_URL` 域名派生 `/api/v1/services/aigc/multimodal-generation/generation` 并默认模型 `qwen-image-3.0`，无需单独配置 URL/Key。注：线上 Admin 模式需将新 Schema/Prompt 同步更新至 Admin 草稿并校验发布。

- 2026-12-01 MathStage 离线原语库（`arith` + `mhchem`）、方式 A 渐进披露与复杂度分级路由：在 `vendor/` 补入 `mhchem.min.js` 与确定性算术竖式原语 `mathstage-arith.js`（`window.MathStageArith`：`longDivision`/`verticalMul`/`verticalAddSub`/`fractionBar`/`numberLine`，固化标准“厂”除号与数位对齐，内置确定性分步计算）；`mathstage.py` 新增 `courseware.plan`（方式 A 语义多选原语与复杂度，严禁关键词正则）与快路径 `courseware.author-fast`（主 `deepseek-v4.1-flash`、备选 `qwen3.8-flash`，24K 非思考），强路径 `courseware.author` 保持主 `deepseek-v4-pro` / 备选 `glm-5.2-fast-preview`，两路均强制经 `sandbox` + `review` 双门禁；设计事实源见 [domain-artifact-workspace](../../docs/technical/domain-artifact-workspace.md)。

- 2026-12-01 MathStage 模型主备切换实测：`mathstage.py` 与 `mentor_courseware_adapters.py` 支持 `courseware.author`/`courseware.revise` 双槽（主 + `-backup` 顺序自动 fallback）。实测 DashScope 上 `glm-5.3` 强制 `enable_thinking=True`（关思考 400、开 `low` 思考超 192s 未完）；`deepseek-v4-pro`（非思考 24K）一次过沙箱与审稿但单次生成约 115s；测试 Admin working draft 现已切为主 `deepseek-v4-pro` + 备选 `glm-5.2-fast-preview`（均实测支持非思考 + 24K），审稿保持 `qwen3.8-flash`。

- 2026-12-01 MathStage 24K 上限、初稿精简自愈与闭集失败提醒：`definitions.py` 将 `max_output_tokens` 校验上限放宽至 32768，`upgrade_mathstage.py` 与 `mathstage-admin.json` 将 `courseware.author` / `courseware.revise` 升至 `24576` 并新增 `interactive-courseware.author_compact` 节点与 `author_succeeded`/`author_compact_retry`/`author_failed` 条件边；`components.py`/`errors.py` 透传 `ModelGatewayError.outcome`，`mathstage_workflow.py` 对初稿 `length_truncated`/`json_parse_error`/`contract_error` 复用基线自动触发至多 1 次 `compact_mode` 精简重生成（兼容新旧 Admin 拓扑）；`mentor_courseware_orchestrator.py` 按闭集 `ProductionFailureReason` 区分初版/修订失败提示且仅在 `final_answers` 非空时写 `degraded_text`；Web `Artifact.tsx`/`Workspace.tsx` 提供「精简版重试 / 原样重试 / 修改要求 / 先生成文字讲义」与修订失败非阻塞提示条。设计事实源见 [domain-artifact-workspace](../../docs/technical/domain-artifact-workspace.md)。

- 2026-11-30 MathStage 沙箱互动 HTML 课件升级（Phase 1）：互动课件由 P0-1 3 组件白名单升级为「整页自包含互动 HTML 舞台 + 离线 Three.js/KaTeX + Playwright 禁网预运行门禁 + 报错自动修复（最多 2 次）+ 精准 Patch 修订 + 独立常驻禁网 UDS 沙箱容器（`html_sandbox_executor` / `docker-compose.sandbox.yml`）+ `MathStageBridge` 双向受控桥接（`size`/`error`/`prompt`）+ Guardian Web `<iframe sandbox="allow-scripts">` 容器」。设计事实源见 [domain-artifact-workspace §6](../../docs/technical/domain-artifact-workspace.md) 与 [design-agent §4.4-4.5](../../docs/technical/design-agent.md)；服务端 27/27 单测与 UDS 集成测试、Web 构建/单测/Playwright 浏览器回归及真实 LLM 乘法竖式/3D 正方体截面实测通过。坑点：macOS `AF_UNIX` 路径有 104 字节上限，测试 UDS socket 需放短路径；`three@0.149.0` 保留 UMD `three.min.js` 可在 `iframe sandbox="allow-scripts"` 内零 CORS 离线运行。

- 2026-11-29 工作台能力边界调研：本机 WorkBuddy 安装包包含可读 Harness JS 与提示词，入口为 `/Applications/WorkBuddy.app/Contents/Resources/app.asar.unpacked/cli/dist/codebuddy-lite-wb.mjs` 和 `resources/plugins/workbuddy-builtin/welcomemode/work/prompt.tpl`；可定位 `doCheckPermission`、`doExecuteToolWithHooks`，工作模式允许直接 ImageGen，同时连接器写入提示词要求走对应 Skill。Claude Code 公开镜像 STRInGLab/claude（调研 commit `b9046ec2e40472911b2949fdc070b5fca0a9ae73`）中 `src/tools.ts` 并列注册 Edit/Write/Skill，`FileEditTool` 自行检查写权限与读后修改冲突，Skill 可注入上下文与工具许可。镜像来源完整性未经独立验证，本轮为静态阅读，未运行第三方代码；三层解耦仍为讨论建议，尚未变更产品设计或运行时。

- 2026-11-18 用户授权正式 Admin 发布数学裁判修复，已以 R3 为基线发布 R4 并核验 5 个加载回执。范围、对照和实际限制见[正式发布记录](../../docs/deployment.md#2026-11-18-正式数学裁判配置发布)。

- 2026-11-18 测试 Admin R13 `00127e13-4573-44bc-8e9f-a98eb21a0dde` 基于 R12，仅恢复 `tutoring.leak-judge` 的 `[math.v1]` 提示词。原样追加旧段落未通过真实用例，前置数学阶段及 `problem` 的对象／JSON 字符串解释后，概念结论为 true、错误计算为 false，诗句和分数均返回正文。权威校验及86项相关测试通过，受控事务发布与两个本地实例回执确认。真机分数 `f4e85ed0ea140b4f00b8111ede5a3fde` 7.583秒，诗句 `a4672c71254f46439400f43664698b92` 5.684秒。发布前分数有单次裁判65.381秒长尾。旧体验快照对比 R12 共50个同名文件（44相同、6不同）及4个新增；保留主模型和蓝图。后续需评估裁判长尾、导师数学工具/证据协议、带推理的选择题与按需配图，避免整包回滚。隔离证据在 ignored `duxue-server/var/guardian-judge-repair/`。

- 2026-11-18 本地业务联调改为轮询测试 Admin。`8021` 和 `8000` 均回执已加载 R12，`8021` 的真实问答 trace 确认主生成使用 `deepseek-v4.1-flash-1017`。缓存由运行时生成。诗句候选通过结构校验，但 R12 裁判未返回 `math_consistent`，命中 `math_check_failed`；英语发音问答正常。未编辑或发布配置。配置入口见[本地联调](../../duxue-server/agent_specs/README.md#本地联调)。

- 2026-11-18 Admin Workflow节点导览及布局调整沿用现有图组件，以同一组件支持配置查看和执行回放。新增代码步骤时同步核对Admin处理器的展示摘要。交互和名称规则见[管理台设计](../../docs/technical/design-admin.md#五界面与真实调试)。

- 2026-11-17 用户授权切分支并commit：本轮提交范围为独立解题Worker部署修复/回归、数据库联调验收约定及正式升级记录；并行Guardian首页讨论和spec、编辑器配置与外部PDF不纳入。不包含私有配置快照、数据库备份或ECS凭据；本地提交不触发main自动部署。

- 2026-11-17 用户授权完成正式配置升级与部署，现已执行；唯一正式验收状态及模型/版本/质量限制见[部署记录](../../docs/deployment.md#2026-11-17-正式升级验收)。全量Server1233通过/1跳过/3 subtests，新增部署服务集合回归先红后绿（复现pull漏solving-worker）；Ruff F/E9/I与diff检查通过。正式Admin旧登录备份已失效，操作改用ECS受控CLI及有有效admin身份审计的事务，未重置密码或伪造会话。升级首次因CropBox Schema的0.0/1.0被Node序列化为0/1导致摘要不符而拒绝；确认逐字段仅数字表示差异后，按管理端序列化重算并通过权威编译，未更改全局摘要算法或历史产物。曾提前报告草稿写入，实际成功导入以后续校验回执为准。部署流程修复与文档留工作区，未提交/推送；不把手动恢复宣称成失败GitHub流水线已成功。

- 2026-11-17 约22:33正式复查：Admin/Executor d1483f2 healthy、Deploy Admin成功；Admin配置仍R2/50文件/无草稿，缺蓝图Agent，3活跃业务实例继续加载R2。业务库已37，但API/Worker/Beat/math仍fd9ba802，solving-worker未运行；Deploy Server 44098384610于22:25明确因Admin发布及缓存不兼容预检失败，旧容器保留。当前是“新数据库+新Admin代码+旧配置+旧业务容器”，不能报新功能上线完成。下一步须以正式R2生成兼容升级草稿、审阅模型/Prompt/协议后发布，补部署solving-worker再重跑Server部署并验收回执/解题任务；此次只读核查，未发布或重启。

- 2026-11-17 用户授权补齐测试库与开发验收：显式使用`.env`/duxue-test，先运行`alembic current --check-heads`复现非零退出，再完整pg_dump备份并验证归档目录，执行Alembic 34→35→36→37，最终同命令通过。新增19表、tutoring_problems四列齐全，升级前后全部原有业务表行数一致；备份与结构验证结果在ignored `duxue-server/var/environment-audit-20261117/`。观察/档案真实一次性PG与配置回归5通过；diff检查通过。README新增统一“数据库与联调验收”，AGENTS铁律链接该规则，索引移除过期“测试34/生产未迁移”描述。SQLite来自tests/conftest的内存fixture与Admin隔离调试设计，架构仍明确业务PostgreSQL；问题是把隔离测试通过混同联调库已升级。此次未修改正式库或本地Agent离线快照，未提交。

- 2026-11-17 用户质疑测试库迁移落后，按指定文件再次直连确认：`.env`确为duxue-test/34，缺observation_jobs、problem_dossiers及蓝图4列；`.env.prod`为duxue-prod，审计间自动流水线已从35推进至37，相关表/列存在。当前shell未继承DATABASE_URL/ENV_FILE，无此次环境覆盖证据。原因机制已核查：普通pytest用内存SQLite/create_all，真实PG集成测试用一次性本机cluster或duxue_gateway_test_*并覆盖DATABASE_URL、ENV_FILE=/dev/null，测试通过不迁移.env业务库；本机AUTO_CREATE_SCHEMA=false，服务启动不自动执行Alembic；正式流水线显式使用.env.prod执行upgrade head。因此历史“真实PG迁移通过”不能作为duxue-test已升级证明。此前只报迁移版本未解释测试隔离，后续验收应明确区分临时测试库与.env联调库。此次仅查读，未升级测试库。

- 2026-11-17 正式/测试只读审计（约22:03，期间main自动部署进行中）：Admin两库001–009迁移、列/索引/约束一致；正式R2（9bcf14d1…）50文件/无草稿，3个活跃回执loaded，测试R12（4e487c82…）54文件/无草稿/无活跃回执。测试独有蓝图Agent、science/inspect_image工具、tutoring-blueprint流程；其余10文件有模型/Prompt/静态正文等差异，不能按R号或直接复制库同步。业务RDS测试迁移34/56表，正式35/70表（正式多18观察表，测试独有4张LangGraph checkpoint表；共同表另有25列默认值差异）。代码head37，正式缺36/37、测试缺35/36/37；本机默认snapshot仍R9，非R12。正式API/Worker/Beat/math镜像fd9ba802，Admin/Executor在审计期间自动从9e6cef7更新至d1483f2，非本次手动部署。正式R2用当前本地编译器校验报compatibility mismatch；上次Deploy Server 43997343730明确因发布/缓存不兼容而预检失败保留旧容器，最新44098384610仍CI中。新solving-worker虽已在Compose声明，但server-deploy显式pull/up列表漏该服务，需补齐才可交付独立解题任务。凭据未输出，未读写业务行或修改远端；元数据与完整配置证据仅存ignored `duxue-server/var/environment-audit-20261117/`。建议按测试迁移+固定快照→正式基线配置升级review→兼容预检→部署/迁移及实例回执顺序推进，不同步业务数据、账号会话或整个Admin数据库。

- 2026-11-17 用户明确授权发布R11基线草稿：本地test草稿revision6经重新校验、固定digest、只读Workflow基线、并发及当前发布检查后，经本地受控数据库事务发布为R12（e9d8d70c-e7f8-4137-8c30-3cb59556075c），完整保留同包既有修改，记录release.publish审计。内部发布HTTP接口回读ID/digest一致，草稿published；完整快照导出至ignored `duxue-server/var/admin/blueprint-R12-20261117.json`。两槽模型同上条，发布证据在ignored `.local/blueprint-manage-20261117/publication.json`。测试库仅有历史实例回执，无当前运行实例加载R12的证据；未重启业务实例、改其snapshot配置或操作生产。

- 2026-11-17 用户授权管理蓝图两槽：实际本地test Admin当前为R11，工作草稿`a8ed1bf1-4747-4f15-be22-92eb03e8eaf4` revision6已含规划器及独立复读，无需重复升级；规划器deepseek-v4.1-flash-1017、复读qwen3.7-plus-2026-05-26。已导出私有备份`duxue-server/var/admin/blueprint-before-20261117.json`，经Python控制API校验valid/runtime_ready并按revision保存校验结果（digest 4e487c8233fc4b8a8f8a90c613bbfa24f098ad6cad17b58d78a530c26e6a5ba4）；两槽各一次真实文本模型调试成功，配置回归2通过。调试证据在ignored `duxue-admin/.local/blueprint-manage-20261117/`，由控制API执行，未写Admin调试记录，未覆盖真实图片复读质量。草稿另含既有task/planning/tutor修改，已异步询问整包测试发布或保留草稿，未收到选择前保留R11。现存本地bootstrap登录凭据失效，未重置账号或创建绕过会话。

- 2026-11-17 蓝图配置核查：`gaokao_contracts.py`将`blueprint-planner`与`stem-reread`定义为同一个Agent文件内的两个model component，后者不是独立Agent文件。`upgrade_math_bundle.py --gaokao`首次创建时两槽均取主答疑模型名；独立复读模型须导入后显式配置。当前studio按数组下标将第二槽标成“备用模型”，但ProblemSolving按component ID专门调用它进行独立复读，不能据该标签理解为故障备用。升级脚本会重建规划器配置，已有手调值的包不应盲目重复升级。现有代码未强制两槽模型名称不同，本次未核查R11或修改Admin数据。

- 2026-11-17 产品与Agent设计熟悉：系统架构概览仍有Admin“待建设”旧描述，管理台设计中的35文件/组件数量及部分调试门禁文字也有历史残留；判断当前机制应对照本文最新记录、[管理台发布规则](../../docs/technical/design-admin.md#三数据表与并发)、[观察配置清单](../../docs/technical/domain-behavior.md#104-admin-workflow-与-agent2026-11-13)及实际代码。已核对快照加载与发布实现；本次未查询线上发布或实例状态，不据文档推断当前线上版本。

事实源：[design-server](../../docs/technical/design-server.md)、[ddd-overview](../../docs/technical/ddd-overview.md)、[design-agent](../../docs/technical/design-agent.md)、[agent_specs/README](../../duxue-server/agent_specs/README.md)、[管理台设计](../../docs/technical/design-admin.md)。

## 目标

服务端按 Interface → Application → Domain → Infrastructure 分层。AI 调用走组件网关。Workflow / Agent / Gate / Tool以完整JSON描述运行装配；Admin拥有可编辑配置与完整Workflow，运行只使用不可变发布产物或显式导出；Git仅保留执行代码/协议/权限与安全约束，领域规则留在代码。

## 状态

- 已落地：根目录 `app/` 分层、按 Context 拆 router、组件网关、声明式 Workflow、生产库 `duxue-prod`。
- `design-agent.md` 若写「目标契约，不是当前 JSON」，以文首「迁移已实现」和 `agent_specs/` 为准。
- 具体模型名以当前Admin发布产物的`models`为准；本地使用Admin显式导出快照，不记在这里。

## 决策

- 2026-12-13 海外业务 Cell 定为美国西部，不再使用新加坡：区域码 `us`，AWS `us-west-2`（俄勒冈），Bedrock 推理配置前缀 `us.*`，时区兜底 `America/Los_Angeles`。事实源见 [国际化专题](../../docs/technical/topic-internationalization.md)。
- 2026-12-13 美国西部第一套资源按阿里云的拆法落地：应用机是 EC2 `t3.medium`（`duxue-us` / `i-096be07b349558dae`），PostgreSQL 单独走 RDS 免费额度小规格 `db.t4g.micro`、单可用区、20 GiB gp2、不开放公网，只允许该 EC2 访问；对象存储是两个私有桶 `duxue-us-objects`、`duxue-us-camera`。Redis 和课件沙箱仍计划放在这台 EC2 上，与国内现状一致。RDS 引擎是控制台沙盒模板给出的 PostgreSQL 18.3，国内 CI 仍是 `postgres:16`。
- 2026-12-13 这台 EC2 已挂实例角色 `duxue-us-ec2`（内联策略 `duxue-us-runtime`：两个桶的读写，以及 `bedrock:InvokeModel` / `bedrock:InvokeModelWithResponseStream`），不落长期访问密钥。弹性 IP `44.233.101.39` 已绑到实例。SES 发信身份是 `us.duxuelai.xyz`，仍在沙盒。2026-12-14 已在阿里云 DNS 加上 `us` / `create-us` 的 A 记录（弹性 IP）和三条 SES DKIM CNAME。同一天在 EC2 装好 Nginx 与 Certbot，一张证书同时覆盖 `us.duxuelai.xyz` 与 `create-us.duxuelai.xyz`，有效期至 2027-03-13，续期演练通过；443 已终止 TLS，应用未部署前站点返回 503。Turnstile Widget `duxue-us` 已建好（managed，域名 `us.duxuelai.xyz` 与 `create-us.duxuelai.xyz`），Site Key 与 Secret Key 在本机 `~/.config/duxue/us-west-2-turnstile.txt`。
- 不引入 `src/duxue` 包。ORM、OSS、鉴权、Outbox、遥测、Celery 归 infrastructure 或 workers。表名与 `duxue.*` task 名不变。
- 一个 path/method 只注册一次。共享 HTTP 辅助放 `v1/common.py`。应用装配只在 `bootstrap`。
- 测试环境全部组件优先使用Admin完整发布快照，按[管理台设计](../../docs/technical/design-admin.md)加载；代码仅维护固定契约与权限/安全边界。安全裁决、答案保护、事务不进 JSON。Workflow 只编排 Agent / Gate / 代码步骤。`models` 数组顺序即尝试顺序。
- 模型返回的闭集每个取值只对应一种结果。失败映射到已有的「不可用」值，不另造同义词。
- 模型名写进 JSON。端点、密钥、超时、总开关留环境变量。`AI_MODEL_OVERRIDES`已退役；本地与线上均不得通过环境变量覆盖发布模型。
- JSON 组件关闭思考（`enable_thinking=false`）。线上已设的 `VLM_MODEL_NAME` / `ASR_MODEL` 不被代码默认值覆盖。实时 ASR 保持 `qwen3-asr-flash-realtime`，钉到 `2026-02-10` 会在北京空间把会话断开。
- 非 production 时服务端读、查、删 OSS 走公网 endpoint。预签名上传始终公网。生产继续内网。
- DDD 管业务语义与用例事务。Workflow 的节点、恢复、模型失败由 agent 设计管。

## 注意

- ECS 根盘满时，`/var/lib/containerd` 占用约 30 GiB。经授权按旧发布 SHA 删除 18 个镜像标签，逐项核对容器引用并保留当前、在途与最近回滚版本。根盘从 100% 降到 61%，可用 14.8 GiB，业务 API 健康检查通过。镜像实际释放量以主机 `df` 为准。

- 2026-12-22，Deploy Server `50947150576` 在 `cf978a7` 通过 R17 预检和公网健康检查。先备份正式 Admin 管理库并校验生产草稿，待新版 Server 上线后将测试 cn R33 原包发布为正式 cn R18。两边发布包和 digest `2c104cdbdf39…` 一致，正式校验零契约漂移，5 个实例回执加载 R18。证据和备份在忽略目录 `duxue-server/var/qa/admin-promotion-20261222.Sd9uuG/`。

- 2026-12-22，PR #153 合并后的 Server 部署在配置预检阶段被拦截。对正式 cn 的 R17 做只读回放，旧镜像可验证发布摘要，新镜像因 `edu.main-agent` 新增可选产物路由字段而改变旧快照的契约指纹。兼容逻辑从快照重建历史字段集合，原发布摘要继续校验。预检失败只输出固定诊断码和 HTTP 状态码。

- 2026-12-16，PR #150 的 Server CI 使用 `ubuntu-latest` 分配到 Ubuntu 26.04，预置的 Microsoft APT 软件源返回 403，导致 FFmpeg 和 Noto CJK 的安装步骤在测试前退出。Server CI 固定到 Ubuntu 24.04，与 Guardian Web CI 使用相同的系统版本。升级 runner 时先验证系统依赖安装和 Chromium 回归。

- 2026-12-16，PR #149 的 Guardian Web 浏览器回归在提取 Chromium 打印 PDF 的文字时因缺少 PyMuPDF 失败。浏览器任务需显式安装测试依赖，本地和 CI 共用 [依赖清单](../../duxue-web/tests/requirements.txt)。PDF 内容断言继续核对公开内容存在、私有内容未进入学生版。

- 2026-12-14 Guardian Web 国际化后，英文浏览器会按 `navigator.language` 将首页登录按钮显示为 `Sign In`。依赖中文无障碍名称的 Playwright 用例需在创建页面时显式设置 `locale: 'zh-CN'`。CI 启动时首次 `curl` 被拒绝后重试成功，本次失败发生在登录按钮定位。

- 2026-12-14 `SMS_PROVIDER` 改为显式配置后，Server CI 未启用 SMS，手机号注册、验证码风控和 PostgreSQL 并发注册共四例提前返回 400。PNVS 合约和集成测试使用 `enable_pnvs` fixture 设置供应商，测试结束后恢复环境变量。

- 2026-12-01 Phase 1 多模态创作与路由同源已实现并测试全绿（185 passed + `duxue-web` 构建通过，零 DB 迁移）：
  - `edu.skill-planner` 路由契约同源：`ADULT_PLANNER_SKILLS` + `planner_allowed_skills()` 保证传给模型的目录 ⊆ active schema 枚举 ⊆ 编排可执行集合，兼容旧 Admin 快照；`components.py` 补齐 `contract_error` 详细 `detail` 日志。
  - 新增并注册正交原子工具 `diagram.render_and_verify`、`artifact.compile_export`（Playwright 禁外网导出 PDF/PNG/SVG + 版本化缓存键）与 `media.generate_image`（未配置外部生图密钥时诚实降级不抛 500）；`tool_catalog.py` 兼容旧 11 工具快照。
  - 复用既有 Celery（`duxue.produce_artifact_media`）与三层幂等/CAS 分工（命令 `command_id` 幂等、Worker `artifact_id + revision_id` 去重、冻结 `base_version_no + state_revision` 做 CAS）；成人 `creative_work` 写 `payload.owner_role="guardian"`，绝不触发 Ward `CreationFootprintRecorded.v1` Outbox。
  - 接通成人端 `edu.creative_studio` 编排、`GET /v1/artifacts/{id}/export` 与 `duxue-web` `creative_work` 安全 SVG 预览（`<img src="data:image/svg+xml...">` 零 XSS）及 PDF/PNG 导出。

- 2026-12-01 多模态 K12 教育材料扩充与架构修订：保留渐进式加载（L1 默认 `general` 严格只读，L2 `edu.creative_studio` 承接长尾多模态创作，L3 承接强教学责任场景且按任务决定是否建产物），将**角色权限、教学核验责任、输出格式**正交解耦并在执行/交付处强制核验与防泄题；复合任务由本轮交付契约决定 `artifacts[]`（区分中间证据/素材与最终交付产物）；交付验收建立四类校验（安全合规 / 技术与真实交互 / 客观真值 / 需求契合与教学质量）并显式绑定独立裁判依据（Oracle），严禁以 Planner 转述摘要作唯一依据；区分可复用的上游生成素材与须重算的下游派生结果；从 Phase 1 首项耗时不稳定能力起即复用既有 Celery 与既有三层幂等/CAS 分工（用户命令 `command_id` 幂等、Worker `artifact_id + revision_id` 去重、发布冻结 `base_version_no + state_revision` 做 CAS）。事实源见 [Agent 设计](../../docs/technical/design-agent.md)、[Conversation Domain](../../docs/technical/domain-conversation.md) 与 [ArtifactWorkspace §七](../../docs/technical/domain-artifact-workspace.md#七多模态教育材料扩充架构目标演进)。同期定位到线上 Web 端“任务暂未完成”源于 `choose_skill()` 传给 `edu.skill-planner` 的可见目录包含 `edu.creative_studio` 但 `SkillSelection` schema 未收录导致 `contract_error`（尚未改代码，待后续按新目标修复）。

- 2026-11-08 管理台UI与单草稿收敛已实现：首页直接到Workflow，主要菜单Workflow/Agent/发布管理，调试记录次级；删除工作概览（无效统计/通用步骤）和操作审计页，后台审计保留。Agent编辑在页标题右上角，内容操作统一右侧，单组件去掉冗余文件栏，版本有独立详情/下载/回滚。005迁移将历史草稿只读保留并只选最近已校验的兼容未发布项为working，数据库partial unique index保证每环境最多1份working；幂等POST跨Agent/管理员共用，发布后published、放弃后archived，revision仅并发证据号。创建基线在工作草稿锁内读取；发布同时检查基线仍为当前发布，避免回滚后覆盖旧基线。调试创建时冻结base_release_id，列表显示对象名称/ID、流程或组件类型、基线与digest、结果；历史未知不猜测。近期加载回执放发布管理按需展开，与发布成功分开。17项Node/真实PG约束测试、类型检查/构建、HTTP权限/并发/单草稿/协议保护与浏览器25组件/右上编辑/版本详情/调试对象均通过。真实调试后发布R6/R7并确认加载、最终回滚R4；补齐跳转后版本详情的明确成功提示，浏览器后半流程续验通过。只操作测试库，历史记录未删除，未提交/部署生产。当前唯一设计见[管理台设计](../../docs/technical/design-admin.md)。

- 2026-11-08 用户明确扩展为全部Agent由Admin编辑发布优先生效，已纠正此前只开放Tutoring的范围限制。完整format_version=2产物包含35份JSON（25组件/9只读Workflow/1协议），所有模型Agent和Judge可调模型/Prompt/片段/已有授权工具，代码Agent/Gate及动态Tool可改展示元数据；固定实现/协议/安全边界不开放。运行目录只从产物构建，不用本地默认值补包；本地文件仅初始化和代码契约校验。Admin模式无兼容快照时AI不可用，不悄悄回退默认；未配置Admin才为显式本地模式。Companion/Planning/任务/Sprint/复盘等入口均固定快照，修复计划/任务启动缓存Prompt及复用导师备用网关的旧spec；嵌套保留外层版本。界面默认显示Admin当前发布值及版本，原v1草稿/发布保留但不兼容，需从默认值新建完整包。非Tutoring变更需该模型单元同revision/digest真实调试，不能用导师单次调试替代。已真实修改意图Prompt→先拒绝缺对应调试→意图模型成功→发布R4（35文件）→实例加载→重启恢复R4，证据在ignored `.local/full-release-smoke.json`。服务端844通过、1跳过、3 subtests；管理台16测试/类型/构建通过；浏览器真实发布R5/加载/回滚R4通过。无新增DB迁移，生产仍未接入/部署。技术事实唯一归属[管理台设计](../../docs/technical/design-admin.md)。

- 2026-11-08 管理台Agent列表按用户反馈压缩筛选区域：搜索与类型筛选并排同一行，移除分类数量及代码基线说明段，分类数仍保留在类型选项中。仅展示调整，不改变组件目录或发布协议。

- 2026-11-08 管理台三轮反馈已实现：Workflow菜单移到Agent上方，列表仅Workflow/版本/简介/配置，简介元数据仍归inventory.py。Agent菜单统一展示25项组件（10 Agent/11 Gate/4 Tool）并按模型Agent、代码Agent、模型Judge、代码Gate、Tool五类筛选；旧agents接口仍仅10项，新增components不混淆计数。此前Gate缺失来自列表过滤，并非执行配置丢失。组件详情开放已接入Tutoring的2模型Agent、2 Judge、1静态工具可调字段；动态Tool处理器不因文件在包内而标可编辑。移除配置草稿菜单，待发布列表并入发布与回滚，草稿/整包校验/调试/不可变发布机制保留。服务端838通过、1跳过、3 subtests通过；管理台15测试、类型检查/构建及Ruff通过；浏览器遍历25详情/5类型筛选/菜单顺序与表头，实际保存并Python校验导师、Judge、静态正文通过，未发布这些测试修改。无DB迁移或生产改动；唯一设计见[管理台设计](../../docs/technical/design-admin.md)。

- 2026-11-08 管理台二轮验收反馈：Agent/Workflow菜单改为table与真实独立URL详情（/agents、/agents/<id>、/workflows、/workflows/<id>），详情可直接打开/刷新。原“配置工作台”移除，Agent详情编辑明确草稿（?draft=uuid），完整包依赖/校验/调试/发布归“配置草稿”，两处操作同一份数据，无复制配置源。节点按登记定义显示模型/代码Agent、Judge/代码Gate和固定代码Action；保留有界重试回路，不强称DAG。编辑范围仍沿用首期Tutoring，其他Agent完整只读，协议/处理器/安全边界未放开。管理台15项测试、类型检查/生产构建通过，浏览器验证表格总数、9流程深链接、节点/边/完整JSON、Agent编辑保存刷新、同草稿全包校验与移动端；无新增DB迁移/生产发布。唯一设计见[管理台设计](../../docs/technical/design-admin.md)。

- 2026-11-08 管理台Gate 2反馈已补齐系统Agent总览与只读Workflow交互图；服务端目录动态返回10个Agent（7模型/3代码）、9个Workflow、11个Gate、4个Tool，作用元数据只影响展示。关联按invocation_agent/Node.ref提取；目录明确为代码基线，不能当成在线发布状态。React Flow+Dagre保留平行条件边/回路，孤立子节点parent用独立虚线，不伪造控制流；节点/边/引用组件及完整Workflow均可查看。新增目录接口先红后绿；最终服务端837通过、1跳过，管理台13项认证/真实PG/全部拓扑与平行边测试通过，类型检查/构建通过，浏览器逐一验证9个流程及点击节点/平行边、完整JSON、移动端。Next已升至16.4.5，npm audit为0；升级后重启本机两个服务。设计见[管理台设计](../../docs/technical/design-admin.md)，无新增DB迁移，未启用流程编辑或生产发布。

- 2026-11-08 Tutoring管理台首期已实现并完成本机真实联调，唯一设计见[管理台设计](../../docs/technical/design-admin.md)，启动见[README](../../duxue-admin/README.md)。已创建独立`duxue-admin-test`并应用4份迁移；Next.js负责认证/生命周期/审计，Python负责权威校验/隔离调试与单轮快照，流程及协议只读。真实题目→导师/Judge→发布R3→实例回执→回滚R1已通过，重启实例恢复R1成功；生产未启用，尚未提交/部署，Gate 2见[spec](../specs/tutoring-agent-admin.md)。私有账号/密钥与截图证据仅在ignored本地文件中。最终服务端全量836通过、1跳过、3个subtests通过；管理台3项测试、HTTP鉴权/并发/发布门禁、TypeScript/生产构建及Ruff检查通过。
- 2026-11-08 管理台联调坑：Next内部Request URL可能归一为localhost，Origin应与配置的公开origin或真实Host校验，不能把合法127.0.0.1误拒；已有回归。隔离答疑调试的题面必须同时进入主模型与Judge历史，只给Judge会得到无题面的澄清，已先红后绿修复。兼容摘要对注册集合排序，避免跨进程hash漂移；组件/片段/静态工具必须从ContextVar快照读取，禁止改全局注册表。发布证据用数据库复合FK绑定草稿/修订/digest，草稿基线持久化，旧记录不猜测回填。

- 2026-11-08 TL-IPC43CL-V2 2.0真机短测通过：系统终端完成真实RTSP→JPEG→OSS→测试库，5帧/5份OSS摘要/5条事实，队列、重连、丢弃和缺口均0；随后独立重读OSS再次核对摘要。子码流实际为H.264，基础接入兼容。Codex启动FFmpeg报`No route to host`，系统终端同一路径成功，具体系统权限/网络策略原因未证实；不得据此误判摄像头故障。机位、3h及故障验收仍未完成，状态事实见[网关spec](../specs/go-camera-gateway.md)。

- 2026-11-08 OSS现场踩坑：oss2将裸endpoint默认签成HTTP，网关正确拒绝；摄像头桶在杭州、通用endpoint在深圳，PUT返回区域不匹配。先红后绿修复公网HTTPS归一与摄像头桶独立区域配置，配置方法唯一归属[摄像头手册](../../docs/camera-setup-guide.md)。测试环境已修正，生产未动。真实凭证、图片与现场运行资料留在忽略Git的私有目录，不能提交。

- 2026-11-08 用户确认管理台首期：项目归`duxue-admin`，使用Next.js/React全栈（不新增管理台FastAPI），复用服务端数据库连接参数但数据库分别为`duxue-admin-test`/`duxue-admin-prod`，首期只操作测试环境；独立管理员、禁止注册，30秒拉取不可变发布版本/失败保留旧版/按答疑轮次固定快照/回滚按此前建议实施；不做流程编排。Next.js只管配置生命周期与管理数据，`duxue-server`拥有最终Python契约校验及隔离真实调试，禁止在JS复制答疑执行逻辑。方案进一步收敛为Tutoring完整配置包（主备模型、Judge、工具、片段/静态正文及固定协议引用）原子发布；Git拥有代码/协议/初始配置，管理台库拥有在线草稿/发布历史/环境指针，服务端缓存仅为运行副本。生产发布尚未授权；本条是实施前的确认记录，实施结果见本节最新记录。

- 2026-11-08 Tutoring管理台可行性核查（实施前历史分析，在线快照现已实现）：模型/Prompt及片段/Tool权限与静态正文/JSON输出契约已配置驱动，Python契约仍是第二层校验；不能宣称全部Flow可仅改JSON重排。`tutoring-vet`/`tutoring-retry`通过`execute_workflow`执行配置边，顶层`TutoringWorkflow.invoke → _turn`仍按Python顺序执行，`workflows/tutoring.json`兼有组件定位/观测/流程描述用途。若开放顶层可视化编排，须先补通用执行器接入与安全/事务回归。参考`sa2/multi-agent-admin/src/lib/store.tsx`为localStorage/seed演示，发布只改本地状态、调试返回预置输出；可复用页面交互，不能复用为真实运行能力。其DAG限制/任意代码文本节点不适配读学的有界重试和受控Agent/Gate/Action。建议读学首期真实配置浏览、草稿校验、隔离调试、Trace查询和Git配置导出/发布；运行时缓存及全局注册表当前不支持安全在线切换，发布沿用随代码部署。本文仅分析，未创建管理台或改变发布策略。

- 2026-11-08 已按用户确认实现具名Prompt片段及只读静态Tool，字段与运行边界唯一归属[Agent设计](../../docs/technical/design-agent.md#421-具名指令片段已实现)。修复/图片/自述/Planning窗口指令和SVG正文已迁移；逐字对照旧实现并加入固定摘要回归，主Prompt正文未变。组件版本已提升，`definition_digest`覆盖片段及引用Tool并进入CLI/Trace/离线评测；不要再只用主Prompt摘要判断完整配置相同。新增契约先红后绿，相关426通过；当前工作区服务端全量830通过、1项既有跳过，配置校验及本轮Python的F/E9/I检查通过。未部署、未迁移摄像VLM，Gate 2验收清单见[本轮spec](../specs/agent-prompt-fragments.md)。

- 2026-11-08 后续配置化初次审计（当时建议，后续实现见上条）：优先纳入现有Agent的修复/条件指令，以及Tool静态规范，勿按提示词片段新增Agent。代码证据：`tutor_loop.py`修复模板、`tutoring_workflow.py`图片核验追加指令、`tutor_turn.py`自述使用提示、`plan_intake.py`/`utterance_window.py`窗口指代与任务提取规则、`tutor_tools.py`的`SVG_WIDGET_GUIDELINES`。这些语义内容影响行为却未完整进入当前Prompt版本/摘要，宜随所属Agent/Tool版本管理；当时Schema只支持单个Prompt且Tool无静态内容字段，故需先补受限契约及校验，不能直接塞未知字段。动态事实/图片授权/错误诊断、修复触发/次数/必经审核及领域写入仍归代码。摄像VLM应在[Behavior目标实现](../../docs/technical/domain-behavior.md)时纳入配置和追溯，Batch/实时传输仍由适配器执行；迁移旧Prompt不等于新观察管线落地。ASR/TTS是基础设施能力，无须为了统一目录包装成Agent。

- 2026-11-08 配置覆盖核查：简化前`agent_specs`有9个Workflow、11个Agent（8模型/3代码）、11个Gate（3Judge/8代码）及4个Tool，定义校验与相关69项单测通过。答疑修复话术仍见[`tutor_loop.py`](../../duxue-server/app/application/workflows/tutor_loop.py)，摄像VLM的Prompt/参数仍见[`inference.py`](../../duxue-server/app/infrastructure/ai/inference.py)且不走组件目录，不能认定全部AI处理均已JSON化。随后用户授权移除计划审阅调用，现为10个Agent（7模型/3代码），见[Planning笔记](planning.md)。配置声明与代码执行/领域规则须区分。

- 2026-10-31 用户确认采集产品化路线改为标准网络摄像头 + 共享本地网关；单摄像头/家庭 Wi-Fi/电脑先验证。技术事实源已重写为 [采集设计](../../docs/technical/design-gateway.md)，旧手机实现不再作为目标方案。网关、机构能力尚未完成。注意现有心跳只反映云端连通，时间修正会改写超过24h的历史帧，元数据重试必须复用同一 OSS key。
- 测试分层见 design-server。SQLite 不能代替 PostgreSQL 约束与迁移测试。测试必须在导入应用前 `OTEL_SDK_DISABLED=true`，并 mock 外网模型。
- `alembic check` 里 LangGraph checkpoint 表与应用 ORM 的差异不要当成业务表缺失。
- `ENV_FILE` 相对 `duxue-server` 根解析。纯文本组件会把图片 part 换成占位文字。
- 答疑首字延迟在非流式下不满足 P90&lt;1.2s。流式、成本归集、provider 回退未作为完成项。

- 2026-11-01 用户授权移除旧采集实现：删除 Android 采集工程、专用 CI/发布流程及构建脚本依赖，同步接入/部署/产品导航。服务端设备、帧、校时与 OSS 能力为新网关复用，不删除兼容字段或历史迁移；网关仍待实现。移动端构建脚本用隔离的 Flutter 替身做回归测试，避免删除 Cam 后仍访问旧目录。

- 2026-11-01 家庭验证接入简化：用户确认人工配置 camera_id、RTSP 地址/本地账号与 ward_id，取消绑定码/逐摄像头云端 Token，改为预配置网关凭证与 Ward 白名单。已按仓库 DDD skill 重写 [采集架构](../../docs/technical/design-gateway.md) 为唯一目标事实源；网关、新认证/幂等上传/健康 API 与迁移均待实现。不要将旧逐设备认证接口视为支持新配置。

- 2026-11-01 网关设计复核：入口重命名为 [design-gateway](../../docs/technical/design-gateway.md)，按网关自身调用与云端间接数据关系区分领域依赖；移除本次无须新增的分析事件/任务设计，保留现有云端Memory事实契约。模型清单显式列出根实体、值对象、服务/Factory、Repository和事件；不为齐全而虚构Domain Service。

- 2026-11-01 用户要求统一聚合根命名：网关文档与仓库 DDD skill/template 使用 Aggregate Root（聚合根）及其设计，不再使用设计卡片作为表头；聚合仍表示一致性边界，聚合根表示唯一修改入口，两者语义保持区分。

- 2026-11-01 用户确认采集网关采用Go + FFmpeg + SQLite，在同仓库独立module实现；服务端继续Python。技术选型已同步[网关架构](../../docs/technical/design-gateway.md)，实现计划见[进行中spec](../specs/go-camera-gateway.md)，Gate 1已确认，现已实现；实际测试证据与家庭现场验收进度保留在该spec。

- 2026-11-01 产品目标与采图链路分析：现有 `legacy_services.analyze_and_generate` 缺模型结果时仍写默认在座字段并标记 analyzed，`RuleClassifier` 使用关键词且默认归为走神/玩耍，不能作为可靠客观报告的依据；后续行为分析设计需保留未知/缺失，开放语义交模型判断。现有每日批处理不足以支持学习中卡壳提示；无计划观察学段应与显式 StudySession 区分。另需协调 [Evaluation](../../docs/technical/domain-evaluation.md) 的自述确认后报告流程与[产品架构](../../docs/product/ARCHITECTURE.md)的零自述晚间必达要求；本轮仅分析，未修改业务行为或确认新实现方案。

- 2026-11-01 按 DDD skill 编写云端观察目标方案，事实源：[Behavior Analysis](../../docs/technical/domain-behavior.md)。窗口解释/观察日分别为事务边界；接入依赖目标证据 Query，不增加网关分析事件；求助邀请归 Study，零自述报告归 Evaluation，交互协议归 Companion。DDD 总览已改为单层 Domain 命名。设计未实现，默认阈值待标注验证；后续实施需独立 spec，勿将本轮文档或并行中的网关改动视为云端能力完成。
- 2026-11-01 用户要求 Aggregate Root 统一用域内数量及边界/职责汇总，取消逐 Root 的 Identity/子实体等清单；已同步 [DDD skill](../../.cursor/skills/domain-driven-design/SKILL.md) 和模板。观察设计已明确分钟解释、当天连续归并与故障对账的区别；帮助候选扩展为 SupportCandidate，语义判断与阈值累计分开，细节仍归对应领域设计。
- 2026-11-01 观察方案复核：术语统一为分析任务；取消独立五分钟全量比对，正常链路以原子任务/Outbox 即时推动，每分钟仅恢复到期或失效租约任务。连续性累计、语义评估与实际呈现门禁分开，详见 [Behavior §2.5/§3.2](../../docs/technical/domain-behavior.md#25-持续状态累计与帮助机会判定)；新增的是设计与伪代码，服务端尚无自动递梯子/回归邀请实现。
- 2026-11-01 用户要求直白说明持续时间筛选；已补时间顺序示例及[帮助机会模型 inputSchema/outputSchema](../../docs/technical/domain-behavior.md#帮助机会评估的-inputschema-和-outputschema)。Schema 区分真实多模态图片与 image_ref，模型只给候选建议；来源/评估版本由服务端维护，仍非已实现组件。
- 2026-11-01 用户要求在方案末尾补充[上线前测试验证方法论](../../docs/technical/domain-behavior.md#九上线前测试验证方法论)：代码规则、独立真实回放、静默观察、封闭试用分阶段验证；标注“适合/不适合/无法判断”，禁止未来信息泄漏，指标按机会去重并区分拟邀请与实际呈现。该方法尚待实施，不代表已有验证结果。

- 2026-11-01 Go网关落地：统一网关principal/白名单、幂等预约与不可覆盖OSS对象、本地SQLite/JPEG恢复、CLI及三平台包；实际入口与运行方式见[网关架构](../../docs/technical/design-gateway.md)和[接入手册](../../docs/camera-setup-guide.md)。现场RTSP/OSS长测待验收，不能以合成快照测试替代。新增迁移20261101_31只在临时PostgreSQL验证，未动开发/生产库。
- 网关迁移测试发现历史migration 02从空PostgreSQL重建Guardian表会遭遇已有FK依赖；本次未改无关旧迁移。新增迁移测试以当前schema降到30形成前一版本基线，再升31，覆盖并发幂等和Frame/Outbox原子回滚。云端新代码遵循独立聚合Repository ports，旧设备撤销入口仍属于兼容ORM路径。

- 网关数据清除边界：原 `/wards/{id}/data` 只清数据、保留Ward身份，不能仅删Device后让长期网关凭证自动重建同一登记。现保留gateway_erased停用标记并隐藏于设备列表，拒绝自动登记；保留purging上传预约作为晚到PUT的删除跟踪。不可覆盖网关URL有效期最多300s，孤儿清理晚于签名窗口。顺带修复原清除路径PlanDraft ORM被同名API DTO覆盖导致500的既有问题；均有回归测试。

- RTSP实际路径测试发现通用rw_timeout参数不适用于当前RTSP取图路径，已改用FFmpeg RTSP demuxer支持的timeout（微秒）。新增本地合成H.264 RTSP/RTP握手与解码测试走SourceFactory生产路径；lavfi解码测试不能替代RTSP协议测试，真实机型/固件仍须现场验收。

- 网关发布打包只枚举二进制、示例配置、systemd模板和依赖说明四类公开文件；不能递归打包可能已运行过的目录，避免携带照片、私有配置与凭证。Application显式决定FrameAccepted审计与既有采集事实发布，Repository负责同事务持久化。

- 2026-11-01 网关复核修复：接收Frame/审计/Outbox与删除预约同事务，重复接收先查Frame；预约清理以500行游标分页，并退役旧成功预约而不删其图片。损坏孤儿manifest只丢该帧，先写幂等缺口记录；无法确定来源不猜Ward。SQLite schema 2兼容升级保留队列，新增脱敏诊断和持久鉴权状态。
- RTSP凭证不再出现在FFmpeg argv：使用单文件concat描述经FD3管道输入，逐文件TCP/timeout选项；不落地凭证，不继承应用密钥/FFREPORT。stderr完整行脱敏后保留2KiB，丢弃超长行；诊断仅本地status/log。403取消对应源上下文并关闭FFmpeg；心跳403逐路核验。单次API401暂停上传后退避探测，成功恢复；连续3次401以78退出并关闭全部采集，systemd禁止对此自动重启。对象401/403只续签。已补各项复现/回归及带特殊字符密码的实际合成RTSP认证测试。

- 上述复核验证：服务端全量742通过，Go全量竞态/静态检查、三平台重建通过；真实摄像头/OSS长测仍待现场验收。
- 2026-11-01 摄像头帧改入 `OSS_BUCKET_CAMERA`，对象键为 `{ward_id}/{UTC日期}/{frame_id}.jpg`。`OSS_BUCKET_NAME` 继续给陪伴附件等对象。网关帧的读取、到期删除和数据清除走摄像头桶；旧逐设备帧仍在原桶。

- 2026-11-04 报告页 `frames.gateway_id does not exist` 排查：默认 `.env` 指向远端 `duxue-test`（APP_ENV=test），只读核实当时仍为 revision30，尚缺31网关帧列、32挑战表、33教学关联。打开新首页自动查询报告会立即触发缺列；不是只补33即可。所有环境更新代码后均需以与API相同配置先运行Alembic升级；`create_all`不会ALTER既有表。已补README启动顺序，本次只读诊断、未修改远端库。

- 2026-11-04 用户随后明确授权操作 `.env` 测试库，已执行 Alembic upgrade head：远端 `duxue-test` 从30升级至 `20261104_33`。只读复核全部应用表/列完整，Frame count及Task/Sprint/TutoringMessage ORM查询通过。仅测试库；生产库未操作。

- 2026-11-09 用户确认无需兼容旧数据：当前Admin产物格式3，移除手工组件/模型version，Prompt身份稳定；内部运行与观测统一用包digest，旧本地version变化不影响契约摘要。Agent/Workflow页仅显示待发布修改，不显示v/R；R只在统一发布历史。006已应用测试库，旧格式不转换/不加载。发布证据精确到主/备component，静态工具覆盖所有消费者；纯名称/简介发布无模型调用，已有发布禁止无改动重复发布。真实R8完整包、R9元数据免模型、R10备用实际调试/发布及回滚R9均通过；845服务端、19管理台测试、类型/构建、HTTP与全目录浏览器通过。当前指针R9，测试草稿保留为未发布修改；未提交/部署生产。后续质量评测/备用与Judge同模型/草稿基线整理等设计不足统一记录于[管理台设计](../../docs/technical/design-admin.md#七后续设计改进)，不在笔记复制方案。

- 2026-11-09 管理台按用户要求增加visitor/admin：007迁移原有账号admin、新用户默认visitor；会话每请求读取role/active，降权立即限制API。visitor仅查看/下载/真实隔离调试，禁止创建/保存/校验/放弃配置、发布/回滚，UI隐藏写入口、已有草稿只读。新增已发布快照调试，读取DB固定产物，不接收浏览器bundle、不新建草稿；记录明确发布基线。CLI支持user:create/user:role，setup显式初始化admin；无新增用户管理菜单。21测试/类型/构建/HTTP/管理员与访客浏览器通过，访客真实意图模型调用成功且配置不变；测试账号已停用。存储结构与权限唯一说明见[管理台设计](../../docs/technical/design-admin.md)，测试环境007已应用，生产未动。

- 2026-11-09 按用户确认优化调试首阶段：正常详情调试发布包，草稿页调试已保存完整包；未保存阻止，图与运行固定同一快照。Agent固定自身模型，不能选其他Agent，代码组件未适配明确拒绝；完整包草稿页保留集中目标选择。008保存debug来源/目标/完整bundle，结果留代码摘要及失败证据。5个Workflow接入正式入口，Tutoring/Reflection仅用隔离SQLite内存库读写；Companion/Planning暂不独立调试，审核/重试子流程随Tutoring留痕。可选ContextVar追踪实际Node/Edge、输入输出、重复尝试与失败，普通调用不启用。851服务端/22管理台/类型构建/HTTP及管理员和访客浏览器通过；真实发布Agent与Workflow/草稿Workflow/受保护Tutoring、图节点数据及自述确认隔离写入均通过，未发布配置。当前边界和下一步唯一说明见[管理台设计](../../docs/technical/design-admin.md)。测试服务8011已重启到本轮代码，生产未动。

- 2026-11-09 调试体验反馈修复：详情/草稿顶部点击打开右侧原生dialog抽屉，移动端全屏；自动焦点、背景锁滚动、Escape/返回原处，同快照保留输入与结果。Workflow结果按钮返回图检查Node；集中目标选择移入抽屉。未接入对象在入口说明实际上下文依赖并定位已有所属Workflow，不再展示笼统“适配器”提示或有效调试按钮。23测试/类型构建、抽屉桌面手机、原全目录与访客真实模型回归通过，截图已目视核对；无迁移/发布/后端执行变更。事实源见[管理台设计](../../docs/technical/design-admin.md)。

- 2026-11-09 用户授权Admin正式站点同台ECS/Docker/main自动部署：增加test/prod独立管理库和每库唯一环境指针，prod要求显式连接与HTTPS origin，本机setup拒绝prod；私有Python控制进程仅校验/调试，不持有业务DB/Redis/OSS凭据，不启动业务API。ECS容器/正式库初始化/真实联调通过，R1为正式初始发布；既有业务API来源不变。DNS/首次TLS仍待用户添加解析，未宣称域名可用；自动工作流待本分支合main生效。当前验收见[spec](../specs/tutoring-agent-admin.md)，部署唯一说明见[部署文档](../../docs/deployment.md#admin正式站点)。独立正式凭据只存ignored本机文件。

- 本次运维发现现有Worker/Beat自2026-11-08部署起持续Redis认证失败；容器Up不代表Celery可工作。证书工具安装触发needrestart自动重启Docker，后续安装用NEEDRESTART_MODE=l；未改Redis配置，API健康。证据与待验收项见上述spec。

- 2026-11-09 Admin域名验收完成：用户授权Chrome DevTools MCP配置阿里云DNS，独立HTTPS证书及自动续期演练通过，公网正式管理员登录/目录通过；当前运维事实源见[部署文档](../../docs/deployment.md#admin正式站点)。按用户最新要求未提交/推送/合并代码，自动部署待其后续合main。此前DNS待办已解除。

- 2026-11-09 用户授权ECS磁盘清理：删除51个旧Server镜像及1个无挂载失败临时容器、悬空镜像；保留全部运行镜像和两个最近Server回滚版本。磁盘从96%/剩余1.8GiB降到28%/剩余28GiB；Docker无构建缓存可清。逐一核对5个运行容器ID/镜像/启动时间不变，Admin与业务API公网health200；未改环境、业务数据或代码部署。只含镜像引用及容器身份的清理记录在ECS /root/duxue-image-cleanup-20261109.json（0600）。

- 2026-11-09 用户要求简化本地Admin配置：唯一文件改为duxue-admin/.env，显式ADMIN_DATABASE_URL，不再读取.env.local或Server连接兜底，移除本地.env.example且setup不再生成隐式环境。既有本地私密参数一次迁入0600忽略文件；Node/CLI与本地Python隔离控制入口共用.env，后者不启动业务API/配置拉取或连接业务DB/Redis。28项Node测试、类型/构建、2项Python测试、真实本地模型调试及数据库初始化通过，发布未改；生产未操作。配置与启动唯一说明见[README](../../duxue-admin/README.md#本机启动)。

- 2026-11-09 合并前只读核查：Server全量853通过/1跳过/3 subtests；生产业务库已34，Admin来源未配置且production代码仍禁自动拉取，故站点发布不会自动切换业务Agent来源。Redis ping仍认证失败，是既有后台故障；不能用API health或CI通过宣称全部线上功能正常。App Release无路径过滤，任何main push均触发APK构建/下载发布；Admin/Server工作流各自更新容器，Server Compose非滚动发布有短暂重启窗口。本次仅分析，不提交/推送/更改线上配置。

- 2026-11-09 用户授权Chrome DevTools检查并恢复线上Redis：实际为Tair Serverless KV，ECS用户名错误，改为控制台真实账号duxue后PING通过，但继续暴露MULTI未启用、Lua同槽以及BRPOP/PubSub不支持，无法承载现有Celery。验证后已将云端txn/Lua参数恢复原值。改用同ECS独立标准Redis7.4 Docker（固定digest、密码、私有网络、AOF持久化/noeviction/资源限额），只更新ECS环境和重建原版本API/Worker/Beat，不发布新代码。33条旧待处理任务已复制执行成功且保留源/私密快照；实际Celery投递消费回写、Worker pong、API/Admin health和AOF检查通过。既有Redis认证异常现已解决；运维唯一说明见[部署文档](../../docs/deployment.md#业务redis与celery运行环境)，不可重复重放旧队列。

- 2026-11-09 单源配置改造完成并确认提交：Admin独占可编辑Agent值，删除生产agents/gates/tools默认JSON；代码契约与固定Workflow/schema保留，历史回归夹具显式安装且不进入镜像。Admin从DB快照生成目录，空库需显式导入，CLI/网页导出完整身份；本地/评测使用固定导出，不轮询，记录完整digest，AI_MODEL_OVERRIDES退役。production API/Celery接入私有发布、环境隔离、原子持久缓存及每轮固定；部署前预检失败保留旧容器且不伪造在线回执。860服务端/28管理台、真实本地/CLI/隔离Docker/正式私有预检通过。ECS连接和R1缓存已预备但现有容器未重启、当前来源不变，合main部署后启用。操作与参数见[配置入口](../../duxue-server/agent_specs/README.md)及[部署步骤](../../docs/deployment.md#生产server接入admin配置)。真实模型离线评测只运行1条companion.intent用例（1/1），尚未完成答疑/Judge/多轮/对话的全量评测，不能把860项单测视为模型质量结论。

- 单源实现注意：组件/Prompt注册须延迟读取，避免冷启动在首包加载前依赖配置；缓存使用随机临时名防不同容器PID碰撞，预检只验证/缓存、不回报在线实例。完整PG测试需使用同一套postgres/initdb，本机曾混用libpq18工具与PostgreSQL14 server，指定匹配目录后通过。

- 2026-11-09 PR #90合并e20bb357后线上核验：Deploy Server/Admin、Admin CI和APK发布均success；五个应用容器均为合并SHA、Redis保持原实例，重启0/OOM无。公网API/Admin health200、内部发布公网404，管理台经原私网访问Executor生成35文件目录200。API及两个Worker子进程均持续回执prod R1 loaded、digest与Admin发布/持久缓存一致；业务数据库34可读、Redis认证PING/AOF正常、队列0、Worker pong，五分钟Beat派发29/Worker完成29且六容器日志无错误。正式发布快照真实意图模型调用返回tutoring。磁盘33%剩26GiB。本轮未重启/改配置/发布；未覆盖App真机完整交互或全量模型评测。

- 2026-11-09 Workflow单源修正：原load_catalog仍全局缓存仓库目录，已删除生产9份Workflow副本；完整包编译时验证并持有流程目录，运行/管理目录/调试/离线线程统一读取固定快照，发布回滚下一轮切换。调用预算从当前快照读取，代码仅留注册/安全上限/门禁/协议；Admin保存与发布按DB草稿基线禁止改流程，不开放编排。兼容指纹中的Workflow改从传入包读取，不需改写现有R1（正式只读获取并本机编译，digest原样通过）。未知处理器/条件/引用、伪装门禁、缺预算等编译拒绝；保留原工具授权子集编辑能力。最终Server全量872通过/1跳过/3 subtests，Admin29测试（含真实PG拒绝保存/发布流程修改）、类型/生产构建、Ruff、CLI快照/数据集校验通过；HTTP拉取/固定/断网缓存冷恢复及实际流程切换回滚均有回归。历史夹具仅测试且不入镜像。设计唯一归属[管理台设计](../../docs/technical/design-admin.md)。用户已确认本轮结果并授权分支提交/PR；不部署，不代表全量真实模型评测通过。

- 2026-11-12 摄像头行为链路只读核查：采集/OSS/Frame接入已有实现与五帧真机短测；云端仍走`celery_tasks`每日Batch→`inference`单图描述→`legacy_services`关键词分类/报告，不能视为[Behavior目标设计](../../docs/technical/domain-behavior.md)完成。部分模型结果缺失时按整日遍历补默认在座字段、标记analyzed并落入走神兜底；提交只扫目标UTC日且默认当天，历史补传缺自动补扫；现有分段按帧数乘周期、平滑不看缺口，缺少目标方案的unknown/missing及版本化覆盖契约。本次行为/分类/网关API定向32项通过，只证明现行契约，未运行真实视觉模型或现场采集；未修改业务实现。

- 2026-11-12 用户认可新版行为观察设计与分钟多图/按需帮助评估流程并要求实现；已准备[实施spec](../specs/realtime-behavior-observation.md)，覆盖证据Query、可靠分析任务、观察版本、Study/Companion/App邀请回执与零输入晚间报告。具体计划待feature Gate 1；默认shadow，真实模型质量与现场验收独立于工程测试，尚未修改业务实现。配置须接入Admin唯一发布源并处理旧包兼容；优化与详细验收以spec及领域设计为准。

- 2026-11-12 用户已确认 Gate 1；新观察主链路本地落地，运行入口、配置/迁移、回放及限制统一见 [Behavior §十](../../docs/technical/domain-behavior.md#十实现与运行状态2026-11-12)。真实多图合成冒烟已通过；旧 `.env.test` 的 qwen3-vl-flash 及带日期版本在账号返回 model_not_found，候选包改为已存在视觉组件使用的 qwen3.8-flash，未修改当前发布。默认 shadow，生产未迁移/发布。测试结果与尚未验收项保留在进行中的 spec，不能把帧级回放或合成图通过当成儿童场景质量验收。CLI兼容回归测试应调用 historical_main；macOS子进程可能注入 __CF_USER_TEXT_ENCODING，隔离测试仍禁止数据库及HOME变量。

- 本轮最终验证：Python全量1101通过/1跳过/3子测试通过，Flutter160通过且analyze无问题，真实PostgreSQL迁移与接收提交顺序通过。模型失败已有图片区间记unknown，未接收区间才是missing；旧上传API缺少采集时归属证明，不写新观察证据账本。未提交、未部署；完整限制与待验收范围见观察spec。

- 2026-11-13 用户要求观察链路遵循Admin Workflow/code/LLM Agent标准：新增配置的五条Workflow及六个code Agent，正式模型调用和三个持久化命令均走统一execute_workflow，保留事务/重试边界；详细清单与调试输入见[Behavior §10.4](../../docs/technical/domain-behavior.md#104-admin-workflow-与-agent2026-11-13)。代码仅注册handler及强制协议顺序，节点身份和实际边取自发布包。隔离debug支持合成图片、只读真实证据和一次性SQLite写入。
- Admin显式import-upgrade需更新只读Workflow基线，同时保留原组件baseline与发布id，否则新增流程无法保存/发布，或误免除新LLM调试。当前测试Admin旧草稿72缺少既有数学工具/评测契约，补齐结构后原草稿升级至74；原Prompt/模型编辑保留，仅原Judge新增math_consistent结构字段，数学工具未新增授权绑定。已发布R9不变。目录在新增组件或旧发布契约不可加载时明确展示待发布草稿，避免将草稿显示为已发布。

- Admin观察改造最终验证：Server1117通过/1跳过/3子测试通过，Admin41测试/类型/生产构建通过；五个Workflow真实HTTP隔离调试成功（合成图，两个LLM各调用一次）。测试草稿74，R9未切换；原草稿模型/Prompt保留。3021管理台与8011执行器已启动；内部HTTP证据仅本地保存，发布仍需Admin持久调试记录及后续质量验收。

- 2026-11-13 用户授权提交本轮观察链路与Admin配置工程实现；现场样本、实机体验和正式发布仍按进行中spec单独验收，不因commit视为已上线。



- 2026-11-13 业务Workflow整合与目录筛选：主入口behavior-observation，晚间报告单列；按持久任务恢复图阶段并标记continuation；阈值两分支测试通过。测试草稿76，R9未切换。Agent列表新增Workflow/类型/关键词联合筛选。详细设计见domain-behavior §10.4及design-admin。
- 实拍短测：192.168.10.106摄像头5帧接收及OSS哈希校验通过，调整机位后识别书写/面对材料静止，多人及遮挡保留unknown。一次失败重试后全部任务done；未满足帮助阈值，仍需长测，默认shadow。
- 发布准备：正式Admin只读导出R1（35文件），存在当前基线所需数学工具/评测契约缺口。升级提案以正式R1为基线，保留正式模型/Prompt；新增15文件，仅原Judge增加math_consistent输出字段，未启用数学工具。不能直接合并触发Server部署；需先升级Admin执行器、审阅/发布兼容配置，再部署Server。GitHub认证可用，本机SSH暂未获授权。

- 2026-11-14 按用户要求补齐草稿目录下普通Agent详情的调试入口，并取消前后端真实调试覆盖发布门槛；当前发布条件和后续Evaluation方向统一见[管理台设计](../../docs/technical/design-admin.md#三数据表与并发)，入口规则见该文§五。不要再用历史调试门禁记录判断当前发布规则。保留配置/协议校验、角色、并发及基线保护，无新增迁移或Evaluation门禁。先红后绿回归通过，Admin43测试、类型/构建与格式检查通过；浏览器用本地只读配置快照验证task.intake→草稿调试抽屉及无调试时发布按钮可用，真实PG隔离schema验证无调试发布及旧generation拒绝。未修改当前草稿/发布指针，未部署。

- 2026-11-20 答疑子流程节点及历史回放按配置快照解析，旧发布按旧拓扑读取。导入方法及回放语义见[管理台设计](../../docs/technical/design-admin.md#五界面与真实调试)。
- 答疑主图直接展示当前快照完整拓扑，回放按尝试事件隔离审核。展示和计时口径见[管理台设计](../../docs/technical/design-admin.md#五界面与真实调试)。

- 家庭共管迁移 `20261120_38` 已在 `duxue-test` 备份后执行，验收详情见 [功能清单](../specs/guardian-co-management.md)。历史单绑定档案回填创建者，历史多绑定档案须先核实归属，日常鉴权继续复用 Guardian–Ward 绑定。

- Guardian 导师图的 retry 是讲解自环。Dagre 给自环返回的折线端点可能落在卡片外；Admin 保留它分配的标签位置，并从实际出口绕回入口。条件标签按起点解释，同名 deliver 在准备节点代表安全拦截或澄清，在讲解节点代表进入交付处理。横纵布局均有端点回归。

### 2026-11-21 摄像头学习行为分析简评

- 设计边界合理。采集域按采集时的工位归属接收证据，Behavior 区分可见活动、有图难判和缺帧，Study 决定是否邀请，Evaluation 发布带覆盖度的晚报。窗口与观察日分别管理解释版本和日汇总版本。见[领域设计](../../docs/technical/domain-behavior.md)。
- 主链路已有实现，DDD 封装仍有缺口。观察日版本在[应用命令](../../duxue-server/app/application/commands/behavior_observation.py)的两条路径直接递增，建议集中为一次发布行为。[报告命令](../../duxue-server/app/application/commands/evening_reports.py)直接读取观察域 ORM，建议改用领域设计中的 GetObservationDay 查询契约。
- 本轮行为单测与观察 API 契约测试 74 项通过。已有五帧真机短测；真实标注、多晚静默验证、邀请误漏率、现场延迟和网关故障恢复仍待验收。默认邀请为 shadow。本轮未核查线上开关或重跑实机；完整验收项见[观察清单](../specs/realtime-behavior-observation.md)和[网关清单](../specs/go-camera-gateway.md)。

- 2026-11-21 本机 App 的配置源已切回测试 Admin 工作草稿。搜索、配图交付审核、有据选择题核验与多学科工具说明已在测试 Admin 草稿 revision 18 回读；此前用于搜索联调的独立 JSON 已删除。草稿、发布、离线导出的维护与验收统一见[配置维护与验收](../../duxue-server/agent_specs/README.md#配置维护与验收)。

- Workflow 和 Agent 的配置归属及单测基线更新顺序统一见[Agent 设计的配置铁律](../../docs/technical/design-agent.md#配置铁律)。
- 2026-11-22 核查最近 17 例复测（`langfuse-recheck-086d16a0-20261122000225305`，快照 `07cfe5d5...`）仅 2 例失败：`omni-politics-008` 为旧快照缺 `[reasoned-choice.v1]` 致 `choice_verdict` 误拦高质量首答，`omni-chinese-010` 为主模型过度窄化整题考点标签。已在[Agent 设计配置铁律](../../docs/technical/design-agent.md#配置铁律)补充 Prompt 通用性原则（禁止单题特例），并基于测试 Admin 工作草稿 `da210b2f-d24e-40cf-9e4f-db60ef3c99e5`（revision 18 已含 `[reasoned-choice.v1]` 与并行 `tutoring-vet`）追加通用考点归类范围规则至 `tutoring.turn`，升级写入 revision 19 并回读校验通过（digest `7b8aee46e6120399088ea0ad51483bf8a26b8489d433aff6dd54fba840de8a5e`，未发布、未跑付费复测）。
- 2026-11-22 CI 三例失败：`historical_main` 的 `run` / `run-episodes` / `run-judges` 在未给 `--config-snapshot` 时会直连 Admin，无密钥的单元测试因此报错；网关冒烟子进程继承 pytest 的 `AGENT_CONFIG_SOURCE=snapshot`，业务 API 拒绝快照模式后无法监听。离线单测必须显式传入 `tests/fixtures/admin-release.json`。冒烟子进程要单独设 Admin 模式、32 字符密钥，以及一个会立刻拒绝连接的本机地址，避免启动去读开发者 `.env`。
- 2026-11-22 收紧配置铁律与离线评测配置入口：本地 JSON 配置副本仅用于单元测试（及评测输出目录的只读 `config-snapshot.json` 留痕）；本地联调、隔离调试和本地离线评测一律直连 Admin 内部接口。新增 `app.agent_specs.configuration.fetch_admin_snapshot` / `load_evaluation_snapshot`，并将 `evals`（托管）、`evals.local`、`evals.exams.run` 改造为默认通过 `--config-channel working-draft|release` 在启动时一次性从 Admin 拉取并冻结（`manifest.json` 同步记录 `config_source` / `config_id` / `config_kind` / `config_revision` / `config_digest`）。已通过 61 项单元测试及本机 `127.0.0.1:3021` 测试 Admin 双渠道只读拉取实测。
- 2026-11-22 基于测试 Admin 工作草稿 `da210b2f-d24e-40cf-9e4f-db60ef3c99e5`（rev 19）运行 `scripts/upgrade_tutoring_turn.py` 并通过 `config:import-upgrade` 升级写入 rev 20，回读校验一致（`digest: 6b8b7a6aa52b22de05ca9604ab2f5b6e7597a402c336a8dbba12e5fd7a8caa2f`；仅 `workflows/tutoring.json` 变更：`execution="turn_graph"`、`rollout_percent=0`、27 节点 30 边，未发布）。确认 `tutoring.science` 已严格覆盖旧 `tutoring.math` 全部操作，不对 Admin 执行 `upgrade_math_bundle.py`（该脚本本身无未提交改动，仅保留供 11 项现有单测/契约测试构造夹具）。
- 2026-11-22 优化 `duxue-admin` 答疑流程图纯展示层（不改动服务端契约与配置摘要）：`tutoring` 主图默认折叠非控制流 `parent` 虚线归属节点并提供一键切换开关；`tutoring-retry` 子图页面上方增加可点击「单次尝试内部管道」卡片条（直达 `tutoring.turn`、`tutoring.exit_gate` 和 `tutoring-vet`）；补齐 `tutoring` 与 `tutoring-retry` 全部分支 `condition_id` 的中文标签与触发条件说明。`workflow-graph.test.ts` 20/20、`typecheck` 与 `next build` 全通过。

- 2026-12-23 [本地独立 Redis](../../docs/deployment.md#本地调试与测试环境约定) 已替代原共用 SSH 隧道。Kombu `PSUBSCRIBE` 需要精确授权订阅模式；仅凭认证 PING 无法验收 worker。

- 2026-11-23 答疑生成子流程统一为 `tutoring.model_loop`，父节点按同名 ref 进入。改名涉及完整配置文件清单、固定发布的运行绑定及 trace 节点前缀；历史发布仍按自身标识加载。测试 Admin 以 R14 为基线导入工作草稿 revision 2，迁移方法见[配置快照导入导出](../../duxue-admin/README.md#配置快照导入导出)。

- 2026-11-23 候选回复审核的父节点、子 workflow 及其门禁节点前缀统一使用 `tutoring.review_candidate`。测试 Admin 草稿 revision 3 已验证运行时就绪，并实测从 `tutoring.model_loop` 跳转到同一草稿的审核图；历史发布按固定快照解析原标识。迁移入口见[配置快照导入导出](../../duxue-admin/README.md#配置快照导入导出)。

- Workflow 设计对照以同一份 Admin 快照的节点 ID、显示名、kind、ref / handler_id 为基线；生成、审核和工具等内部步骤另列，避免被误读成新增 Agent。此次对照使用测试草稿 revision 3。

- 2026-11-23 测试草稿 revision 4 的 Blueprint 有 25 条协议边，R14 有 23 条。若只报草稿目录不可用，应将同一快照分别交给在跑的 8011 和当前源码校验，再核对进程启动时间；本次旧执行器拒绝新边，加载兼容代码后两份快照均通过，浏览器实测草稿目录与两个流程页可读。
- 2026-11-27 本机“暂未送达”排查：3021/8011/8000均监听仍不代表业务API配置可用。旧API启动器93107下的配置目录持续503（Admin配置尚未加载），工作草稿轮询日志只显示ValueError；同一rev5草稿独立读取与API即时validate均通过。仅触发热重载未恢复；完整停止旧启动器、在duxue-server以`.venv/bin/python main.py`启动后，业务API配置目录200并实际持有草稿46cdcc97 rev5/digest90f06f7f…，手机USB反向8000存在、实机心跳/图片/遥测恢复。尚未取得用户重试消息送达确认，不将配置健康等同端到端交付成功。另补WorkingDraftRuntime的限长ValueError原因日志及回归（先红后绿），保留HTTP异常仅类型，未提交。不能仅凭Admin页面200判定整条调试链路恢复。
  收尾验证：配置持续200；诊断日志回归24项与全量tests1573通过/4跳过，Ruff F/E9及diff检查通过。未自动重发用户消息，等待手机重试确认；服务保持运行。
  本次将上述配置加载诊断日志与回归单独提交；配置回归24项通过，组合服务端全量1585 passed / 4 skipped、3 subtests passed。HTTP错误仍只记录类型；ValueError增加最多200字的配置校验原因。此前其他发布任务的笔记保留在工作区。

- 2026-11-28，本地业务 PostgreSQL 迁移至 50。迁移 47 合并课件与绘本的根、不可变版本、写命令回执。新增批改单或教案后，回退至 46 需要先导出新类型。教育工作台的 Admin 草稿升级入口为 `duxue-server/scripts/upgrade_edu_workspace.py`，导入后须回读 digest。详见[产物领域设计](../../docs/technical/domain-artifact-workspace.md)。

- 2026-11-28，Admin 工作草稿 rev21 在 8000 返回目录 200、8011 返回清单不匹配 422。8011 隔离执行器早于本轮清单变更启动；从 duxue-admin 重启 server:dev 后，两端均返回 200，已用只读访客验证 3021 页面能展示 15 个工作流。升级后验收须把同一草稿提交给 Admin 实际使用的隔离执行器。

- 2026-11-28，审查 `docs/edu-general-agent-design` 至 `47529e5`：本次服务端全量 1497 passed / 4 skipped，补跑产物、Sprint、观察 PostgreSQL 专项 9 passed；Flutter 全量 196 passed。全量 Flutter 行覆盖率显示对话管理页 31.7%、资源库页 55.6%，不能据测试全绿声称所有路径覆盖。当前成人发送链路未向规划器注入关联学生摘要，复合任务仍单 Skill 交付，批改单/备课包缺重命名和删除入口，需作为后续验收缺口。只读确认业务库 `duxue-test` 为迁移 50、API 加载 Admin rev21；ADB 设备可用，但本轮未重跑 App 真机业务旅程，历史实机记录不等于当前全面验收。

- 2026-11-28，用户确认成人本期统一 Guardian，不区分教师/家长；自动结合学情生成暂缓，以上审查中的该项不再作为本期缺陷，范围已写入 [PRD §3.3](../../docs/product/prd-edu-agent.md#33-受权学情上下文显式绑定只读不写)。资源库统一入口与通用 K12 助手方向已讨论，本轮未改 App 页面。
- 2026-11-28，修复统一 Tool 执行器忽略 `timeout_ms`：先红后绿新增 15 项回归，服务端全量 1512 passed / 4 skipped，变更文件 Ruff 与 diff 检查通过。超时与事务边界见 [Tool 契约](../../docs/technical/design-agent.md#44-tool-契约与统一注册演进升级)；持有 Session 的调用与写命令不能因超时遗留到后台，内层模型预算不得延长外层截止时间。未修改 Admin 配置、数据库结构或 Android 包。
- 2026-11-28，用户明确测试验收以 P0/P1 核心关键路径为准，不追求代码覆盖率。P0 优先验证权限、作业保护、写入/交付门禁、核验诚实性与超时；P1 验证多对话隔离、保存重开、修订/撤销/重做及 Sprint 主流程。新增 `tests/unit/agent/test_critical_paths.py` 13 项单元用例验证拒绝请求零调用、门禁失败安全、无效工具结果不交付、缺证据不判分、题目修改后旧核验失效。对应服务端单元/应用/API 专项 126 passed，Flutter 关键页面 Widget 专项 94 passed；并发与真实持久化仍由既有 PostgreSQL 集成测试补充，不称为纯单元测试。本轮仅补测试，不改生产行为，不将正在扩展的复合任务能力视作已验收。
- 2026-11-28，成人复合任务升级为两层有界多 Skill 编排（[domain-conversation.md](../../docs/technical/domain-conversation.md)）：`EduAgentOrchestrator` 改为累加 `registered_gates` 并追踪 `loaded_skills`；`edu.skill-planner` 契约向后兼容扩展 `action`/`sub_goal`/`finish_reason`（保留旧单选与无 `action` 快照兼容）；`run_adult_composite_turn` 实现每轮基于 `completed_steps` 结构化摘要动态裁决下一步或提前结束，代码层强制 `MAX_SKILLS_PER_TURN=3`、同 Skill 防重入、前置条件校验与部分失败优雅交付；API 与 App（`guardian_question_page.dart`）支持单轮返回并渲染多份独立 `EduArtifact`（`artifacts[]`）及聚焦 `courseware_prompt`。Admin 在线草稿需通过 `upgrade_edu_workspace.py` 升级发布后才在真实模型侧启用 `action` 多步输出。
- 2026-11-28，de34582 Android核心旅程复验升级测试草稿rev22，未发布。修复算术独立证明误受双路线一致约束及课件编辑器交接误报已完成，新增6项回归；服务端1535 passed / 4 skipped，Flutter196 passed。复合批改/备课交付、版本链、Ward保护与Sprint专用入口通过；课件固定三角形渲染、自然语言Sprint协议偶发拒绝、无依据错因归因及失效refresh恢复仍有缺口。原包/偏好已恢复，原refresh401使手机停在登录页。完整事实与证据归属见[本轮验收记录](../specs/edu-workspace-delivery.md#2026-11-28-复合-skill-真机复验de34582--本轮修复)，不把生成保存成功等同图示内容正确。

- 2026-11-28，修复 Server CI PostgreSQL 集成测试顺序依赖：模块级导入的 postgres_url/migrated_engine 在设置 TEST_GATEWAY_DATABASE_URL 时复用同一库，保存课件测试遗留成人对话，后续 Sprint/答疑凭证初始化回退迁移42被数据保护拒绝。本机以同一配置先复现4项 setup ERROR，再改为每模块独立临时数据库并在退出时清理；共享入口库保持不动，生产迁移保护不变。新增真实PG回归验证数据/Alembic状态隔离、并存临时库及异常退出清理。相关10 passed，本地临时实例模式2 passed；启用共享入口地址与重建Go网关的服务端全量1538 passed / 3 skipped、3 subtests passed（本机PG14.19，GitHub PG16需提交后复跑），Ruff与diff检查通过。无临时库泄漏，停止自建测试实例，未修改业务联调库。权限与使用边界见[数据库测试说明](../../duxue-server/README.md#数据库与联调验收)；红绿与全量日志在 ignored duxue-server/var/qa/ci-postgres-isolation-20261128/。asyncio fixture scope 警告不是本次失败原因，未扩展修复范围。

- 本地系统 Python 启动 main.py 时，Uvicorn 的重载子进程会继承解释器，可能找不到只装在项目虚拟环境中的 PNVS SDK。启动器现在先切入同目录的 .venv；已激活的虚拟环境沿用原解释器。安装依赖和直接启动 Uvicorn 的命令见 [Server README](../../duxue-server/README.md)。

- Guardian Web 的浏览器 CI 固定 Ubuntu 24.04。Playwright 1.56.1 在 Ubuntu 26.04 缺少 Chromium 系统依赖清单，升级 runner 前须用锁定版本验证安装和浏览器回归。

- 2026-11-29，用户授权发布 test 全部 Admin 配置、同步 prod，并要求先从 `.env` 核对增量写入本地 `.env.prod` 再增量修改 ECS。test 草稿rev23发布为R17（`4da8d2ba-22c9-4764-9bd9-601a1e2acecd`）；生产在旧R7无工作草稿状态下，通过受控import-upgrade建立候选并正常API校验/发布R8（`0684af7a-deaa-4622-8830-dbbdfd414375`）。两端71逻辑文件完整包逐项回读一致、digest均 `4bccacdf4b2106a592c0c05f0e2c919c92e0a796e018c4920cefbc69264ac786`、无待发布草稿；本地8000加载test R17，正式实例已回执loaded R8。
- 环境增量10项新增+1项变更：PNVS四项、AGENT_CONFIG_CHANNEL=release、MATH_ENGINE_MODE=socket、REDIS_DB=0、REDIS_URL空、摄像头OSS两个显式端点，以及ASR_MODEL切为与本地验证一致的message型号。生产摄像头bucket get_bucket_location实测深圳，端点用生产深圳值，不复制测试杭州端点；DB/Redis地址密码/库/前缀、JWT等原有生产值保留。先私有备份，再本地dotenv.set_key按项修改，ECS以旧文件SHA防并发、逐行替换/追加并保持所有无关行，原子替换后模式0600；解析值完全相同（OrderedDict行序可不同，比较须转dict）。备份与回读证据在ignored `duxue-server/var/deploy/admin-promotion-20261129/`，ECS原文件备份 `/root/duxue-promotion-20261129/server.env.before`。
- ECS四业务容器重建后11项逐项inspect一致，API与Admin健康200、两Worker pong、生产发布回执成功。当前Server镜像5832752、Admin/executor镜像80f2871；最新main80f2871的Server流水线46236510279仍在执行测试，业务库现迁移50，phone迁移51由该流水线后续负责，不把配置发布当作最新main镜像及迁移已部署。生产旧保存登录密码失效，使用用户明确授权的prod连接为唯一现有admin建立审计留痕的30分钟运维会话，完成后已注销，不重置密码或更改角色；没有发送SMS/邮件或模型题目重放。

- 2026-11-30 MathStage 分支只读验收审阅：相关服务端 27 项、Web 2 项单测、生产构建与现有 mock API 浏览器回归本轮通过，不能外推为真实端到端验收。隔离桩确认 Judge 拒绝（含无 critique）仍可发布 verified，Judge 异常适配器直接放行，Patch 未命中无替代全文时静默沿用原 HTML；修订路径未调用教学 Judge。旧 steps-only Web 展示、Flutter HTML 消费、Admin Workflow 托管及沙箱 CI/CD 接入尚需对照设计验收。沙箱墙钟强杀/恢复与宿主心跳需要独立故障测试；本轮未改业务代码、配置、部署或原有数据。

- 2026-11-30 按用户授权开始 MathStage 审阅修复，明确不补旧测试课件兼容、不接入逐 PR/发布前 E2E，只验核心旅程。审核失败安全、最终修复稿复审、用户修订审核与实际 HTML 重新核验输入、Patch 唯一命中/原子失败、修订失败提示已实现；沙箱改为独立可强杀进程并由本地死循环→正常请求测试验证恢复，Web 注入真实 Bridge 心跳并验证启动/失联降级及来源隔离。边界见 [MathStage 设计](../../docs/technical/domain-artifact-workspace.md#六端侧交互渲染底座离线-web-数理舞台duxue-mathstage-runtime)，范围选择与核心 feature map 见[进行中清单](../specs/mathstage-core-validation.md)。Docker 构建受既有代理 192.168.5.2:7890 拒绝连接阻塞，未改 Docker 代理或生产环境；App、Admin 草稿托管及真实模型/测试业务库验收权限已统一咨询，待答复后继续，不把固定 API 的 UI 回归当真实 E2E。
  本轮最终 Server 全量 1578 passed / 4 skipped、3 subtests passed；新增门禁专项 16 项含 SQLite HTML 保存重开，Web 2 项单测、生产构建、实际 CSP/Bridge 浏览器回归及变更 Python Ruff 均通过。未运行付费模型、未改 Admin/业务库/CI/CD；剩余范围未验收，不归档进行中 spec。

- 2026-11-30 用户确认 MathStage 本轮仅 Web、完成测试 Admin 托管并允许真实模型/测试业务库验收。现制作和修订均执行 `mathstage-courseware`，Prompt/模型参数只读同一 Admin 快照；代码按最终内容摘要强制预运行与独立审核，Judge 含实际截图及修订前 HTML/修改范围。真实核心三条旅程已通过；发现并修复首次生成错误继承答疑思考参数、迟到自动恢复覆盖资源库导航，以及低置信状态在 Web 缺少显式提示。配置身份、回读/加载、真实 PostgreSQL 保存与 Langfuse 根输出证据唯一记录在[验收清单](../specs/mathstage-core-validation.md)；手动入口与 feature map 见[Web 验收说明](../../duxue-web/tests/README.md)。最新样例低置信且面积图比例需人工复核，不把功能路径通过当教学质量全通过。最终 Server 1589 passed / 4 skipped、3 subtests passed，Admin 72 与 typecheck、Web 2 项单测/构建/浏览器回归及改动 Python Ruff 均通过。CI 仅补现有沙箱测试的 Chromium 安装，没有增加核心 E2E 自动运行作业。测试 Admin 页面用审计短期运维会话只读检查后已注销，未改密码/角色、未发布生产。实际 Docker 镜像仍受原代理连接失败阻塞，已咨询处理方式；spec 待用户验收，暂不归档。

- 2026-11-30 MathStage 追加审阅修复：代码与测试 Admin 草稿同步将模型预算上限放宽至 6，以容纳已有两次沙箱修复、一次教学修复及最终复审；低配预算仍受尊重，其他 Workflow 保持原上限。`room_to_repair` 原本会提前拒绝修复，不能仅改 count_call；两处现共用同一有效预算。沙箱在子进程 setsid 前终止时，killpg 的 PermissionError 与 ProcessLookupError 均回退到存活子进程强杀，并 join/close。新增 10 项回归先红后绿；草稿身份与临时 API 加载回执见[验收清单](../specs/mathstage-core-validation.md)，仅修改目标预算，未重复调用真实模型或发布。原 8000 返回配置尚未加载 503，未改原进程；临时 8001 与 8011 验证后停止。
  追加修复验证：服务端全量 1599 passed / 4 skipped、3 subtests passed；本次变更 Python Ruff 与 git diff --check 均通过。

- 2026-11-30 用户反馈本机 3031 点击开始生成无效果。确认实际 8000 进程仍运行预算 4 的旧代码：当前 Admin rev6 提交其 validate 返回 422 unsafe limit model_calls=6，目录持续 503。此前只验证临时 8001 并保留故障 8000，遗漏恢复实际用户入口。本次优雅停止旧 PID4051，以项目虚拟环境重启实际 8000；目录及同草稿 validate 均 200，加载 rev6/digest e1f7c192…、预算 6，证据 runtime-catalog-recovered-8000.json。8000 保持运行，未自动重发用户任务、未改业务代码；按钮实际生成交付仍待用户重试确认。以后验收临时实例不能替代实际 Web 上游的恢复检查。

- MathStage 局部修订的沙箱修复和教学审稿修复都要向导演透传老师原始的 instruction 与 target_step_id；本轮门禁反馈单独走 critique，避免覆盖修改范围。
- 2026-11-30 MathStage 审稿/补丁/Web 体验加固：`_interpret_judge_response` 对 `findings` 严格结构校验（非法条目 fail-closed）、保留全部 P0 于 `issues`、单轮修复 `critique` 限前 2 条 P0；`apply_html_patches` 缩进回退收紧为整段共同缩进（保留 `<pre>`/模板字符串相对空白），`extract_focus_hints` 仅输出紧凑行范围定位依据并修正 `:行:列` 解析；Web `Workspace`/`Artifact` 共用轻量 `ProgressBanner` 展示进行中阶段与失败详情；测试 Admin 工作草稿 `gates/mathstage.review.json` 升级至 rev7（digest `26e58c41…`）明确 P0 阻塞与 P1 放行边界（未发布）。

- 2026-11-30 交互课件流水线去学科化收口：Workflow/Agent/Gate ID 从 `mathstage-courseware` / `mathstage.*` 更名为跨学科通用的 `interactive-courseware` / `courseware.author` / `courseware.revise` / `courseware.review`（处理器 `courseware.prepare/reverify/publish/fail/check_html`），测试 Admin 工作草稿已升级至 revision 8（digest `62e32365fc879246ad6e1e5004fd37fb470165fb239ff09380cf7c15fb84ce49`）并同步导出单测夹具。`courseware.author` 与 `courseware.review` Prompt 改为跨学科通用规则：聚焦核心教学演示舞台、禁止擅自堆砌无关辅助模型/练习区、严禁分步演播在第 0 步剧透全部结果（必须从头增量演化与因果动效，否则 Judge 判 P0 拒绝）。

- 2026-12-01 本地分支整合：从 main `21f3fc4` 新建 `integrate/mathstage-local-work`，以 merge commit `ba3c124` 合入 `feat/mathstage-html-courseware` 尚未进入 main 的唯一提交 `2498f67`。原工作区 29 个文件先独立归档并 stash（`a3313e12939748a919df3e16ca2cbf4245061af8`，保留不删除）；恢复时 ProgressBanner 已被 merge 纳入跟踪，stash apply 因同名未跟踪文件中止，随后仅对 tracked diff 做三方恢复。6 个冲突按新工作区的服务端 child workflow 编排与旧提交的独立 API trace 透传兼容合并，保留两组测试和笔记。29 个原文件均存在，20 个字节一致、9 个整合双方改动；服务端相关回归 39 passed，Web 在 .nvmrc Node 22.21.1 / npm 10.9.4 下 2 项测试及生产构建通过。恢复的工作区改动继续保持未提交；未 push、未改 main。

- 2026-12-01 合并后 3031 首页曾持续返回 500 / Merge conflict marker encountered：磁盘源码已消除冲突且生产构建通过，但持续运行的 Next dev 仍提供合并中间态的错误编译结果。先以实际 HTTP 请求复现，再停止旧 next dev、备份并移走 `.next/dev`，按 Web `.nvmrc` Node 22.21.1 重启同一 3031 入口；复测首页 200 且无冲突错误，未登录 session API 401 符合预期。以后在线 dev 期间恢复冲突，必须额外验证实际入口，不能只报 build 通过。

- 2026-12-01 Admin 目录连接故障：本机 Admin .env 的 AGENT_SERVER_URL 仍指向已停止的 8011，实际业务 API 为 8000。改为 8000 并重启 3021 后，执行目录接口返回 200，加载测试草稿 rev16 / digest 52eaa7b0…。同轮华尔街请求 trace 7344c380b326e00310f0add97e56da9b 已完成检索并命中 edu.creative-author，qwen3.7-flash 在 20 秒读取超时后失败；Web 对结构化错误仅显示通用提示，需按实际错误码补充说明。

- 2026-12-02，Planner 完成动作曾因 sub_goal 空字符串违反 minLength=1 而丢失已审核交付。字段现允许空串并归一化为 None，执行技能沿用原始请求回退。测试 Admin 仅更新该字段 Schema 至 rev18 / digest 45882c0b…，保留模型参数；验收须同时核对 Admin 协议和 Python 解析，不能只改一侧。

- 2026-12-02 发布前配置审计：测试发布 R17 与正式 R8 同为 digest 4bccacdf…，测试仍有 rev18 未发布草稿（45882c0b…）。Admin/Executor 已部署 d26873e，业务 API/Worker/Beat 仍 21f3fc4，GitHub Deploy Server 46689774933 尚在测试阶段，正式切换配置须等业务运行时部署完成。两边 Admin 迁移均 001–009，业务库 20261129_51，无本次新增结构迁移；线上生图三变量缺失，旧镜像 Playwright 缺 libatomic.so.1。差异与私有快照保存在 duxue-server/var/qa/config-promotion-20261202/，本轮只读审计，正式发布待用户确认。

- 2026-12-02 正式同步前发现 Server CI 镜像构建失败：Playwright driver 的 Node 依赖 libatomic.so.1，需先 apt 安装 libatomic1，再执行 playwright install --with-deps。该 CI 中 Python 1651 passed / 4 skipped，部署被镜像失败阻断。Dockerfile 调整安装顺序，本地构建受 Docker Hub 代理不可用限制，需以 CI 构建与部署后的 Chromium 导出烟测验收。

- 2026-12-02 正式配置同步完成：测试发布 R18（466cd683…）、正式发布 R9（65e4eb5e…）同为 digest 45882c0b71034411751f805e0f99de299dc030a4cee4eb84da7d26fc0d140aea，两边无待发布草稿。同步前完整备份均已用 pg_restore --list 验证，事务保留正式账号与历史、创建本环境草稿/不可变发布/审计并切换指针。PR129 合并后 Server 部署 run46693968500 成功，API/两类Worker/Beat/math 镜像 fc3b4df，5个正式运行进程均 loaded 新摘要；两类Worker pong、公开健康200。正式中文Mermaid/PDF/PNG、OSS临时图片写读删、插画任务和60秒恢复任务均通过。真实创作模型+独立审核+PDF烟测通过，Planner finish/sub_goal=null 正常收尾，无用户对话写入。生图供应商三变量未配置，视频生成/编辑仍 Phase3 设计。证据与私有备份在 duxue-server/var/qa/config-promotion-20261202/。

- 2026-12-02，成人实拍图修复见[产物工作区设计](../../docs/technical/domain-artifact-workspace.md)。测试 Admin 草稿 cb99fd48-af46-4da7-94f2-b5d540b054e3 revision 2，摘要 a9ce82c0e6144c1b7bdcc67e80f80c57de3ff6e04db62fcf3b1d48e073036b89，已回读并经 preflight 核对。原失败 trace 799bfe0b9243fcb137de015e47021e36 的请求与当时版本隔离回放成功，5 块中其余 4 块逐值保留，测试 OSS JPEG 回读和 PDF/PNG 导出通过。新建入口回放发现规划器在搜图步骤会返回空 answer；新草稿允许省略或归一化为空，既有发布契约按原样编译。成人复合新建入口也已真实生成带来源的照片卡片。草稿尚未发布。

- 2026-12-02，trace d2f716c2d9a733ea8715f317317fe58e 的照片修订补齐结构化定向修复及未完成回执，规则归属[产物工作区设计](../../docs/technical/domain-artifact-workspace.md)。测试 Admin 同一草稿 revision 3 已回读并通过 preflight（aec632ab…）。用真实请求及当时的 5 块快照隔离回放，4 块逐值保留，PNG/PDF 导出通过。照片来源与地点仍依赖可用证据；命令幂等回执、来源线程说明与不增版本由测试独立验证。正式发布待部署新运行时后处理。

- 2026-12-02，trace a8511c64383afded0ce55e301f03c794 证明同 ID 原位替换仍可能选中未渲染的占位，留下用户可见的主图。测试 Admin 草稿 revision 6 已回读并通过 preflight（28bac1ed…）。使用该次重试交付后的实际块布局、原用户指令及真实来源照片做隔离回放，检查首块沿用原 SVG 的 ID 且变为 photo，正文三块逐值不变，无第二张视觉块，PDF/PNG 导出通过。规则归属[产物工作区设计](../../docs/technical/domain-artifact-workspace.md)。

- 2026-12-02，按用户要求撤销视觉数量分类与据此批量删除配图的行为，改用既有目标块与显式删除列表。测试 Admin 草稿 revision 7（bd630083…）已回读并通过 preflight；旧字段仅用于历史快照契约兼容。回归覆盖替换主图时保留定位地图及正文。

- 2026-12-03，PR 130 的 MathStage 测试固定快照仍为测试 Admin rev14，教育工作台新增裁图与批注契约后，55 个测试在共享夹具加载时被兼容性校验拒绝。按 [配置入口](../../duxue-server/agent_specs/README.md#通用交互课件工作流interactive-courseware) 从已校验的测试 Admin rev20 重新导出夹具。互动课件工作流、相关 Agent 与审核门禁逐项一致，导出摘要与实例加载回执一致。

- 2026-12-03，Guardian Web 正式部署入口、上游网络与运维步骤见 [部署文档](../../docs/deployment.md#guardian-web-正式部署)。部署使用仓库现有生产环境和单 ECS，Next.js 会话用命名卷持久化。API 与 Web 在专用桥接网络分别配置显式地址，避免新网络按顺序分配地址时 API 占用 Web 的可信地址。GitHub Linux runner 的宿主端口在 Node 就绪前可能返回连接重置，镜像启动测试对暂时的连接错误限次重试。

- 2026-12-03，PR #131 的首次 Guardian Web 自动发布在分配 runner 前被 GitHub 的公开仓库事件策略拦截。首次发布从 `main` 手动补发，后续在 `main` 的路径过滤后核对推送提交对应的已合并 PR。触发条件见 [部署文档](../../docs/deployment.md#github-actions)。

- 作业批改 Admin 的业务概览按当前应用层实现标出求解调用，版本链接沿用配置图的快照路由。用 rev26 快照隔离验证节点配置、蓝图跳转和窄屏布局；登录态端到端受本地测试账号认证失败影响。展示口径见[管理台设计](../../docs/technical/design-admin.md)。

- 本地 Admin 连接 8000 调试执行器时，测试 R26 的旧契约指纹与移除旧 MathStage 兼容后的当前代码不匹配，导致整个配置目录不可见。已补兼容性错误的已发布快照只读回退，优先保留兼容草稿路径，执行器仍拒绝旧配置。定位和恢复入口见[管理台设计](../../docs/technical/design-admin.md)。

- R26 只读回退最初缺少 Workflow 简介字段，因为简介由服务端目录补齐。只读目录改为读取与正常目录共用的展示元数据，并补齐教育工作区的简介；批改页标明应用层执行概览及所选版本的 Workflow 配置图。展示协议见[管理台设计](../../docs/technical/design-admin.md)。

- 用户移除作业批改页的独立概览。现直接在 `solve_verify` 节点显示应用层求解调用和批改基线检验两个详情入口，按实际配置节点绘制控制边。展示约定见[管理台设计](../../docs/technical/design-admin.md)。

- 批改评测中三道乘法题双路均算对，算术兜底因抄读保留 ASCII `x` 拒绝核验。已在工作区的纯数值算式边界规范明确的乘号位置；保留未知数、含单位题面和原始转写，仍由隔离引擎给出等值证明。规则见[产物领域设计](../../docs/technical/domain-artifact-workspace.md)。

- 2026-12-04，Server CI 的 55 个初始化错误来自 MathStage 共享夹具早于教育工作区代码契约。已从测试 Admin R28 导出并校验完整夹具。另一条失败来自 Ubuntu runner 缺少 Noto Sans CJK，CI 安装 `fonts-noto-cjk` 供生成中文作业图。

- 统一 Agent 复跑已验证 API、prefork worker 和 Runner 全程直读测试 Admin R28。发布回执以 `generation` 展示 revision，Runner 在批次前后核对 ID、revision 和 digest。旧本地快照 HTTP 服务与重复 JSON 已清理，报告内的审计快照保留。运行方式见[离线评测设计](../../docs/technical/eval-offline.md#统一-agent-与产物的本地评审)。

- 2026-12-04，测试 Admin 发布序号 21（运行版本 28）已无待发布草稿。8 份测试侧变更经正式执行器校验后发布到正式 R11，84 份配置逐项一致，摘要 `039503bfe4ed…`。正式库备份和加载回执在 `duxue-server/var/qa/admin-promotion-main.t6xLXx/`。Server 流水线两次拉取慢；第二次构建令依赖层摘要变化，最终用首次流水线生成的 `f795e21` 不可变镜像摘要按 Compose 切换。带 Guardian Web 固定地址的叠加配置用于启动正式容器，一次性预检只接服务端基础网络，避免争抢在线 API 的静态地址。正式 API、常规 Worker、解题 Worker 均已上报 R11，公开健康检查通过。
- 2026-12-05，本地 App 两次 `POST /v1/agent/turns` 已进入业务 API，但配置目录返回 503「Admin配置尚未加载」，SSE 以 500 错误事件结束，App 显示发送失败。`working-draft` 指向本机 3021，直连拒绝而经系统代理返回 502。排查时先用直连检查 Admin 监听，再读运行实例配置目录。启动与配置回读见 [本地 App 联调](../../duxue-server/agent_specs/README.md)。

- 2026-12-05，PR #135 回归：单技能命令失败后禁止编排器重放，同一次导师超时应仅发一组进度与一个终止事件。创作软审核的 API 测试回读已保存的草稿和审核说明。历史课件失败码按[跨端渲染契约](../../docs/technical/ARCHITECTURE-frontend.md#32-各层详细边界)保留显示覆盖。原生 MathStage Bridge 测试先观察尺寸、再通过 WebView 控制器向子帧发出测试消息触发错误，避免基于固定计时器的竞态。由于 CI 单独编译 Debug 模拟器包时发生超时，按用户要求保留本地集成用例，iOS CI 执行无签名构建检查。

- 2026-12-05，测试 Admin 草稿 rev5 发布为序号 22（运行版本 29），完整 85 文件同步为正式序号 12（运行版本 13），摘要 `6208fd4411a37043cf0deb19ea75a8fec78756702a6a8b5578cebade7fe935eb`。两库备份已校验，正式草稿使用配置升级入口导入，通过正式执行器和带审计的短时运维会话发布。两库发布包逐项回读一致，两边工作草稿均已清空，正式 API 与两类 Worker 共 5 个进程回报 `loaded`，公开 API、Admin、Guardian Web 均返回 200。普通 Server 部署先因预检抢占 API 固定 IP 失败，预检改用基础网络后又发现新构建的 OpenTelemetry SDK 移除了 `LoggingHandler`，曾导致 API 502。恢复上次健康镜像后，运维分支将 `a056dc8` 源码打包到此前健康依赖镜像上，经生产同环境的临时容器冷启动验证后上线（run 47510997883，新镜像 `sha256:4a70deccf4ac…`），随后切换配置。备份与证据留在本地忽略目录 `duxue-server/var/qa/admin-promotion-20261205.N2zigQ/`。

- 2026-12-06 创作音频定义由测试 Admin 草稿加载，旧发布快照继续使用原作者输出 schema。音频工具由教育 ToolRegistry 装载，旧 ToolDefinition 只负责自身的配置格式。测试工作草稿 `bf37a373-d73c-43a6-832c-f5ee33bbe68d` rev2，digest `f5d438c1c3c7863e855dcad815c82bd2c838ffdf2863aab1facf1b1dab5cd51b`，已核对加载与预检。
- 2026-12-06 临时产物取消 4 小时自动过期，改为跟随源对话生命周期（见[产物领域设计](../../docs/technical/domain-artifact-workspace.md)）：新建/修订的未保存产物 `expires_at=None`，源对话删除或清空时将对应未保存产物标 `expires_at=now()` 交由 `expire_temporary` 物理清理，已保存产物不受影响。
- 2026-12-06 互动课件状态与基线缓存（`mentor_courseware_store.py`、`mentor_baseline_cache.py`）补齐 `duxue:test:` Redis key 前缀，修复测试环境 `duxue_test` Redis ACL 拒绝无前缀 key 导致 `GET /guardian/courseware/{id}` 返回 500（`NoPermissionError`）。
- 2026-12-06 互动课件 `assemble_sandbox_html` 新增确定性 JS 字符串内 LaTeX 单反斜杠修复（`repair_script_latex_escapes`）：只扫描执行型 `<script>` 中非 `String.raw` 字符串的 `$...$`/`$$...$$` 数学段，幂等补全 `\vec`/`\times`/`\theta`/`\sqrt`/`\cdot`/`\dfrac`/`\,` 等被 JS 引擎吃掉的单反斜杠，避免页面出现 `ec{AC}`/`imes`/`heta`/`dfrac` 乱码，历史与新生成课件均生效。

- 2026-12-06，用户授权测试 Admin 发布与正式同步。两库备份后，测试创作音频草稿 rev2 发布为 R24（86 文件，digest `f5d438c1c3c7863e855dcad815c82bd2c838ffdf2863aab1facf1b1dab5cd51b`）。正式 R13 的基线一致，新配置经 `config:import-upgrade` 写入正式草稿；旧正式执行器返回 `tool authority cannot expand`，须待 main 的 Admin/Server 代码升级后再校验发布。证据在 ignored `duxue-server/var/qa/admin-promotion-20261206/`。

- 2026-12-06，PR #137 合并为 `257dcfb` 后，正式 Admin 新执行器对音频草稿 rev2 校验通过。通过正常发布 API 发布为 R14（`ec4ed3ff-3b24-4624-868d-07434e730500`），与测试 R24 的 86 文件及 digest `f5d438c1c3c7863e855dcad815c82bd2c838ffdf2863aab1facf1b1dab5cd51b` 完全一致，两边 working 草稿均为 0。Admin 部署成功；Server 部署 run `47649490499` 正在 ECS 拉取镜像，运行加载回执待核对，不能以发布记录代替已加载。

- 正式 API 在 Guardian Web 网络持有固定 IP，滚动部署前使用同镜像、同配置和缓存挂载的 worker 临时容器运行 Agent 预检，避免新容器与在线 API 争用地址。2026-12-06 排查时，正式发布指针为 R14，在线 API 的 last-good 摘要仍对应 R13；两轮创作记录均未解锁音频工具。验证码邮件显式设置发件人显示名 zhiya，邮箱地址由 MAIL_FROM 提供。

- 2026-12-06，正式启动故障的依赖原因与回归见 [observability 笔记](observability.md)。在 ECS 以已下载的 `ef98932` 镜像构建 `duxue-server:ef98932-otel-hotfix`（`7db891461cd1`），补充 logging 包及修正导入，保留本轮业务代码与遥测。镜像内开启 OTLP 的启动与导出探针、R14 配置预检通过后替换 API、worker、solving-worker、beat；API/Web 已健康，公网 API 返回 200。Admin 回读确认三个服务共五个进程加载 R14，证据见 ignored `duxue-server/var/qa/admin-promotion-20261206/verified-final.json`。ECS 修复文件与恢复命令保存在 `/home/duxue/duxue-server/hotfix-otel-20261206/`，下次正常部署须包含本次代码修复。

- MathStage 拖拽回归需要真实 pointer 连续移动；光学图重绘保留捕获节点，滑块验收屏蔽控件自身读数。Admin 旧快照依赖原始输出枚举的契约指纹，新增库用 v2 并保留 v1。见[互动引擎专题](../../docs/technical/topic-mathstage-interactive.md)。

- 课件动作验收由服务端 v3 规划驱动，HTML 自报控件只作补充；独立可见读数、跨进程回执与版本继承见[专题 §5.2](../../docs/technical/topic-mathstage-interactive.md#52-沙箱预运行增量校验步骤-mediascript_sandbox_prerun)。

- 已声明的离线 JSXGraph/KaTeX 对应的重复 CDN 脚本在生成与修订入口精确移除；修复请求同时携带当前库的 API 卡片，防止修外链时误改垂足或垂线构造。其他外链仍走原静态门禁。

- 2026-12-08，MathStage v2 分支审阅（`7f462f9`）：本地 Chromium 复现无效拖拽、空复位、无控件页面以及受无关动画干扰的死滑块通过烟测。由仓库 Admin 夹具生成的升级包将规划切到 v3，现有 Prompt 示例缺必填动作，合法动作也未从适配器返回。内存版本流程复现作者漏报复核时改题可发布，以及修订沙箱失败后静态降级成为当前版。对应服务端定向回归共 105 项通过。以上为本地审阅证据，未执行真实模型、Admin 发布、容器或真机联调。验收目标见 [MathStage 专题](../../docs/technical/topic-mathstage-interactive.md)。
- HTML 沙箱镜像须在调用 Playwright CLI 前安装 Debian 的 `libatomic1`。Playwright 1.65.3 自带的 Node 在 linux/amd64 缺少该库时会在安装 Chromium 依赖前退出（127）。

- 2026-12-08，ProblemSolving 测试 Admin 工作草稿 revision 12（`dddd44108e755a35…`）仅更新 `tutoring.blueprint-backup` 的模型为 `deepseek-v4.1-flash`、输出预算由 16384 增至 32768。原 `medium` 按 DeepSeek `low` 发送。本机 API 已回读同一草稿与完整摘要。原图 T2 主路 45.15 秒、备路 83.79 秒，两路四问均与人工推导对齐，整轮 92.78 秒。备路使用 12590 输出 token，其中推理 12128。核验锚点为 `unknown`，结果为 `low_confidence`。主路完成后约 39 秒用于等待备路。定向回归 35 项通过，测试草稿未发布。

- 2026-12-08，测试 Admin 工作草稿 revision 13（`5cdf9c794f75a06c…`）仅将 `tutoring.blueprint-backup` 思考档位改为 `high`，本地 API 已加载。原图单备路同一输入和档位对照：现有 Prompt 94.57 秒、11441 推理 token，四问终值对齐，核验式缺失；进程内候选 128.40 秒、18482 推理 token，四问终值对齐，四个核验请求均因协议不符得不到核验结果。现有示例含本题前两问的值，不能用这两问证明盲测正确性。上一轮主路第 4 问里程碑写 6.25%，终值写 25%，验收需逐问检查推导与终值的一致性。候选 Prompt 未保存或发布。

- 2026-12-09，复现并修复课件 Server CI 的五项失败。局部补丁重试仍未命中或未生效时，不能采用同一候选里的全文。重试可以显式清空补丁并提交全文。`runtime_libs: []` 表示卸载运行库，省略字段则继承基准版本的依赖，不能继承已拒候选的依赖。三项面向其他工作流门禁的测试样例补齐能联动可见读数的滑块，保留直接交互检查。定向 80 项通过；Linux、Python 3.12、PostgreSQL 17、Chromium 和 Go 网关的全量复跑 1825 通过、4 跳过、3 个子测试通过。GitHub 的 PostgreSQL 16 环境仍待远端运行验证。

- 2026-12-09，PR #143 合入 `7efe47b` 后，Admin 和 Server 的 GitHub 全量检查通过。备份两套 Admin 管理库后，测试工作草稿 rev17 通过发布 API 成为 R25（`f09ea00e-a496-486a-a513-ca9c975f319e`），共 86 文件，digest `f06785b0695ea855a86881e9ba8f7eba5ce1f637a5bc23076b432ed90e33e22e`。测试 API 已回执加载 R25。同一快照导入正式草稿 rev2，正式执行器校验通过。管理库备份、发布快照和验收结果保存在 ignored `duxue-server/var/qa/admin-promotion-20261209.H6FbSo/`。
- Server 部署 run `48295496726` 停留在拉取迁移镜像。OCI manifest 显示新增约 624 MB 压缩依赖层，前一镜像的同类层解压约 1.62 GB，ECS 根盘剩约 1.1 GB，仓库连接的观测速率约 16 KB/s。旧业务镜像的配置编译通过，但 R25 课件依赖 main 的原题图传递和修订补丁处理。正式 Admin 留在已验证草稿，线上三个容器五个进程仍回执 R14，公网 API 健康。待新版 API 健康后可用原草稿发布，再核对两环境完整快照及运行回执。
- 排查 ECS 镜像拉取时只读取进程名和时长。现有部署脚本会将 `GHCR_PULL_TOKEN` 放进远端 shell 的参数，读取完整进程参数可暴露凭据。此次意外显示后已通知维护者吊销并更换该令牌。
- 2026-12-09，测试 Admin 的已登录 `/api/state` 复现 `catalog=null`，因本机 `.env` 指向上轮验收结束时已停止的业务 API `8000`。恢复 `npm run server:dev` 的隔离执行器并将 `.env` 切回 `8011` 后，`3021` 原进程重新加载参数。相同登录请求回读测试 R25（`f06785b0695e…`），目录恢复 16 个 Workflow、63 个组件。验收脚本在 ignored `duxue-admin/.local/check-test-catalog-20261209.py`，未发布新配置。
- 2026-12-10，ECS 根盘有约 24 GB 空间后重跑 Server 部署，仍卡在 GHCR 拉取。通过本机转运 main `7efe47b` 的三套官方 OCI 镜像，在 ECS 校验 24 个 OCI 对象与镜像摘要后导入。取消仍停在 pull 的 run `48295496726` 第 2 次尝试，再用同一套 Compose 完成迁移、R14 预检和六个容器切换。切换期间公网 API 曾返回 502，服务健康后返回 200。正式 Admin 通过发布 API 发布 R15（`711a371a-9000-4cbe-8516-727978836828`），完整 86 文件与测试 R25 相同。API、worker、solving-worker 的五个进程均回执加载 R15，证据保存于 promotion 目录的 `verified-final.json`。测试另有工作草稿，发布源固定为 R25 快照。
- 2026-12-10，Ward 端接入统一 `edu.main-agent` + 代码确定性 `RolePolicy`（见 [Agent 设计 §4.5](../../docs/technical/design-agent.md)）：`MainAgentStep` 仅新增单个可选字段 `teaching_policy: homework|pronunciation|standard|None`，通过 `resolve_effective_teaching_policy` 代码硬隔离（成人角色恒为 `None`，Ward 缺省安全回落 `homework`）；Ward 处于 `homework`/`pronunciation` 时代码硬锁禁止直接 `respond` 并强制转入 `edu.homework_tutoring`，纯文本 `standard` 可由 `edu.main-agent` 直接回复或路由至 `edu.creative_studio`。`contracts.py` 与 `education_workspace.py` 保留历史快照向后兼容（未重启旧 `8011` 执行器时亦可校验通过）。测试 Admin `working-draft`（`cdd95fc7-3bc1-4984-b391-89f7a7db55ac`）已同步 `agents/edu.main-agent.json` 的 Ward `teaching_policy` Prompt、Markdown 排版规则与 `output_schema` 至 rev 5（digest `d4a6cc3c…`）并通过 `preflight`；`ruff` 与 `tests/unit/agent/test_edu_general_agent_split.py`、`tests/unit/companion/` 35 passed（未发布生产）。
- 2026-12-11，修复整页作业核验误杀与兜底透传：`image_review.py` 判重键改为 `(image_ref, location, task.strip())` 避免同一大题号下多小题触发 `duplicate_image_review_question`，并补充统一的 `_PROTOCOL_HINTS` 协议不变量反馈供模型重试自愈；`tutor_loop.py` 与 `tutoring_workflow.py` 透传 `model_time_budget_exhausted` / `image_review_protocol_error` 至 `fallback_text` 输出可操作的用户引导。`ruff` 与 `tests/unit/tutoring/` + `test_edu_general_agent_split.py` 360 passed。
- 2026-12-16，测试 Admin 工作草稿 `8d9d400c-38b7-4fee-a794-dcbd40930360` revision 3 已回读并通过 preflight，摘要 `2d61ae66…`，未发布。升级入口见 [Agent §4.6](../../docs/technical/design-agent.md#46-双端能力注册与发布检查目标设计)。旧版绘本生成器会移除图片，需同时验证审核和生成两个组件。
- 2026-12-16，第二阶段复用既有 JSON，无新增迁移。只读检查 .env 的 duxue-test 为 20261129_51，产物根与版本字段存在，未应用无关迁移 20261214_52。隔离 PostgreSQL 集成测试需将同一套 PostgreSQL 14 的 bin 置于 PATH 首位，避免混用 libpq 18 的 initdb、pg_ctl 和 14 的 postgres。

- 2026-12-16，测试 Admin 工作草稿 revision 7（a4f672556c23）已回读和预检，旧进程无法加载新契约，重新加载本机 8011 后核对一致。联调库 duxue-test 已备份并核对 20261216_53。评估开关和升级方式见[配置与迁移](../../docs/technical/design-agent.md#教学闭环的配置与迁移)。真实模型回放发现离线裁判会把概念解释缺少反问误判为失败，也会混淆不同轮次的请求。按请求与实际交付逐轮配对，保留分歧供校准。案例见[教学闭环回归](../../docs/technical/eval-offline.md#教学闭环回归与度量)。
- 2026-12-16，测试 Admin 工作草稿 rev11（89e1e82b132c）回读及预检通过。图片核验使用独立证据提示和 low 思考强度，普通文字沿用原配置。证据诊断为可选字段，缺失时不放宽拒绝。两次原图回放交付可见两题，故意错判第二题的反例被定位到 row=2、verdict。小样本不足以评估整体误拒率，参见[回放设计](../../docs/technical/eval-offline.md#现有链路缺陷回归)。
- 2026-12-16　测试 Admin 工作草稿 rev13（4c5dc4038245）更新 edu.main-agent、edu.creative-author、edu.creative-review，已核对运行回执并预检，未发布。相同校园调查图片及指令逐块复评，rev11 混入答案，rev12 仍有需手删的教师说明，rev13 独立学生单与带示范的自学卡均通过。单例结果尚不能保证不同模型和任务都能稳定满足用途。见[评审方法](../../docs/technical/eval-offline.md#统一-agent-与产物的本地评审)。

- 2026-12-17，Server `112c815` 部署成功后，测试 Admin 草稿 rev16 的 6 个探索与作业保护场景复测通过。测试 R27 → R28，正式 R16 → R17（cn）。两套发布包 87 个文件逐项一致，摘要 `e85cbb61fc8c51880021d22d1cd9c9398b4ae0ed66c263f6682d912933023e8a`。发布前后同一组 5 个正式进程均已回执加载 R17，公网 API、Admin 健康。私有备份与回读证据在忽略目录 `duxue-server/var/qa/admin-promotion-20261217.6zXkV1/`。本次只发布 Admin 配置，未修改服务端评估模式。

- 2026-12-18　测试 Admin 工作草稿 rev 5（3a42377ecc4a）替换全部 8 个 deepseek-v4.1-flash-1017 模型槽为 deepseek-v4.1-flash-1214，保留无日期版本。真实 JSON 流式 off / medium 均通过，回读配置一致。测试发布仍为 R35。
- 2026-12-18　测试 Admin rev 6（b673b09e270a），仅 courseware.author / revise 主槽更换为 minimax / MiniMax-M4，R35 未发布变更。国内站使用 api.minimax.cn/v1，thinking_mode=reasoning_effort 才会转发 low。修正兼容流式 usage 统计参数及推理等级记录。固定 Rev 5 / 6、同一审核器、禁止实验回退，五组新建 Qwen 首次审核通过 3/5，M4 Low 5/5 达到 200s 超时。修订耗时 24.16 / 81.25 秒，两版都漏检 S 极解说问题。单轮对照记录和可操作页面在本地 duxue-server/var/m4-compare/compare.html。暂不建议发布。
- 2026-12-18　测试 Admin 草稿 rev 7（2a6d61dbd6ac），仅 courseware.author / revise 改为 MiniMax-M4-Highspeed，实测线上请求参数 low，测试发布仍为 R35。强路径禁用实验回退，五项生成中四项达到 24576 Token 上限，导数 122.54s 生成后截图超时。SwiftShader 复测 900ms 失败、3000ms 通过（该帧 976ms）。修订 29.58s，S 极靠近带符号磁通量仍讲反。隔离调高到 32768 后楞次定律仍截断。对照见 duxue-server/var/m4-compare/highspeed.html（本地忽略目录），未发布。
- 2026-12-18　测试 Admin rev 8（3a42377ecc4a）已完整恢复至 rev 5 的配置，两处 Qwen 4 Max Low，R35 未发布变更。courseware.review 仍为 qwen3.8-flash Off。三种 Off 模型用五个固定作品各测三轮，中位秒数 DS 1214 2.27、Qwen 3.7 Plus 2.23、Qwen 3.8 Flash 3.82。九次错误样本审核中 DS 拒绝四次，部分依据错误，不能当作准确检出。结果保存在本地 duxue-server/var/m4-compare/reviews*.jsonl。
- 2026-12-18　测试 Admin rev 9（ddf299989330）将 courseware.review 单槽绑定 routing/model-profiles.json 的 courseware_review（仅 cn）。主 deepseek-v4.1-flash-1214、备 qwen3.8-flash，均 off、15s、4096、温度 0。后续改模型名须同步路由映射。几何样本主审核 1.86s，模拟主超时后真实备用审核 2.29s。未发布，R35 不变。
- 2026-12-18　[LiveTalk](../../docs/technical/topic-live-talk.md#七首轮实现与联调入口)测试库已升至 20261218_54。历史 UUID 迁移及隔离用例可能先用当前 ORM 建表，新增迁移要兼顾已建表和从旧版增量升级。测试 Admin 工作草稿增补两项可选 Agent，发布指针未改。
- 2026-12-19　[LiveTalk 云端接入](../../docs/technical/topic-live-talk.md#72-测试环境)。IMS 已开通和已授权时，创建语音智能体仍可能要求先开通视频直播才能自动创建 ARTC 应用。测试账号已完成该步骤。通话相关四项 RAM 操作不支持按单个智能体限定资源，使用独立身份并限制操作范围。
- 2026-12-19　[LiveTalk 联调](../../docs/technical/topic-live-talk.md#71-入口和调用顺序)测试草稿第 12 版，duxue-test 由 20261218_54 迁至 20261219_55。PostgreSQL 的 timestamptz 回读时可能转换到本地时区，比较复盘任务截止时间须保留时区，仅对 SQLite 丢失时区的 UTC 列补 UTC。Mac 本地 PostgreSQL 临时实例测试需保证 initdb、postgres 和 pg_ctl 来自同一套安装。
- 2026-12-21　[ArtifactWorkspace v2 极简正交底座](../../docs/technical/domain-artifact-workspace.md#23-entity--value-object-inventory) Phase 1–2 落地（原临时设计稿 `design-artifact-v2.md` 已按单一事实源分别并入 `domain-artifact-workspace.md` 与 [MathStage 专题](../../docs/technical/topic-mathstage-interactive.md) 后删除）：拒绝重型私有 JSON 拼装 DSL，收敛为双容器（`block_doc` + `interactive_stage`）、对称双外壳（`DocShell` 3 浏览范式 + `StageShell` 2 教学形态）、独立内容事实表 `edu_contents`（`ContentRef`）与发卷冻结表 `edu_issue_records`（`IssueRecord`）；`edu_artifacts` 显式补齐 `owner_role` 与 `container_kind` 列，消灭 SQL 猜 JSON 角色，并支持 `block_doc` 内 `content_ref`/`stage_ref` 精确版本水合及绘本/对谈复盘统一 `as_block_doc` 投影。本机 `.env` 对应 PostgreSQL 库已由 `20261219_55` 迁至 `20261221_57`（head）；服务端 73 项单测/契约测试与 Web 端 6 项共享渲染契约测试全绿。
- 2026-12-22　Admin 正式配置一键晋升（方案 A：四步安全编排）落地（`duxue-admin` 77 passed + `tsc` + `esbuild ops/setup.cjs` 通过，`bash -n scripts/promote_prod_config.sh` 通过，零 DB 迁移）：
  - **受控晋升核心与 CLI**：新增 `duxue-admin/src/lib/promotion.ts` 实现 `stagePromotion`（锁 `agent-working-draft`、校验 `valid`/`runtime_ready`/`contract_drift=0`、幂等暂存草稿不切指针）、`activatePromotion`（核对 `expectedDigest` 与 `base_release_id` 原子发布并切指针）、`inspectInstanceAcks`/`waitForInstances`（核对 90s 内在线实例全部 `loaded` 新摘要）与 `rollbackPromotion`（失败自动回滚指针），全环节写入 `admin_audit`；`scripts/setup.ts`（随镜像打包至 `ops/setup.cjs`）扩展 `export-config --release R<N> --region <r>`（支持 `-` stdout）并新增 `stage-promotion` / `activate-promotion`。
  - **本机一键编排脚本**：新增 `scripts/promote_prod_config.sh` 串联「导出校验测试快照 → 可选等待 `admin-deploy.yml` → 备份并 `pg_restore --list` 校验正式库 → 正式容器 `stage-promotion` → 可选等待 `server-deploy.yml` → 正式容器 `activate-promotion`（含实例回执核验与失败自动回滚）」，需将本次 `duxue-admin` 变更合入 `main` 并完成一次 Admin 部署后，正式容器即具备 `stage-promotion`/`activate-promotion` 子命令。

- 2026-12-22　本地全链路热更新落地（Admin 配置 + Celery Worker + 8011 执行器，服务端 36 passed + `ruff` + `bash -n` 通过，`duxue-admin` 75 passed + `tsc` 通过，零 DB 迁移）：
  - **Admin 配置秒级热更新**：`WorkingDraftRuntime` 默认轮询周期由 `30s` 降至 `2s`（支持 `AGENT_CONFIG_DRAFT_POLL_SECONDS` 下限 `0.5s`，生产 `ReleaseRuntime` 仍为 `30s`），`tick()` 加锁防并发；`agent_admin.py` 新增非生产限定 `POST /internal/agent-admin/reload`，`duxue-admin/src/lib/dev-reload.ts` 在 `ADMIN_ENV=test` 保存/放弃/发布草稿及 `config:import-upgrade` 成功后向本机回环业务 API 发即时刷新通知；非生产 HTTP 响应头透出 `X-Agent-Config`（`draft:rev<N>:<digest8>`）消除配置黑盒。
  - **Celery `--pool=solo` 生命周期与代码热重载**：`register_worker_lifecycle()` 补挂 `worker_ready` / `worker_shutdown` 解决 `--pool=solo` 不触发 `worker_process_init` 的盲区；`duxue-server/scripts/dev_local.sh` 用 `.venv` 自带的 `watchfiles` 托管 `celery-default`/`celery-solving`（`--no-reload` 关闭），`duxue-admin/scripts/start_server.py` 为 `8011` 隔离执行器补齐 `--reload --reload-dir app --reload-dir agent_specs`（`ADMIN_EXECUTOR_NO_RELOAD=1` 可关）。

- 2026-12-22　Artifact v2 交付护栏与 MathStage StageShell 体验收口：`workspace_documents._enforce_task_contract` 严格区分硬红线（空交付/泄答/安全 422 阻断）与完成度缺失（题量不足/缺互动舞台诚实标 `draft_needs_review` + `review_warnings` + `repair_actions` 照常交付草稿不造白卷）；`mathstage-kit.js` 新增解析几何纯函数（`ellipsePoint`/`perpendicularBisector`/`intersectLineEllipse`/`angleDeg`）并同步暴露至 `html_sandbox` 与 `rewrite_logic`；`mathstage-shell.js` 动态文本统一走 KaTeX 渲染（`html_sandbox` 对含 `$`/`\(`/`\[` 的 shell 自动兜底注入离线 KaTeX）、未传 `fullSolution` 时自动汇总「完整解题」Tab（尊重 `allowFullSolution: false` 防泄答隐藏）、锁定 `.dx-wt-step-formula` 白底深字 `#0f172a` 与 `formatStepHeading` 步号去重。

- 2026-12-24　[Agent 重构提案](../../docs/technical/proposal-edu-agent-runtime.md)已通过评审。[迁移清单](../../docs/technical/proposal-edu-agent-runtime.md#migration)以测试 Admin 实际发布包为准，旧导出图不完整。现行契约仍见 [Agent 设计](../../docs/technical/design-agent.md)。

- 2026-12-24　统一 Agent 测试工作草稿 revision 5，摘要前缀 `9549338e4856`，已回读，未发布。专业图与配置边界见[维护入口](../../docs/technical/design-agent.md#同步答疑的维护入口)。解题和课件通过现有 Outbox 领取，切换要同时更新 API、两类 Worker 和 Beat。单机调试只启动对应派发调度，避免误跑全站定时任务。
- 2026-12-24　统一运行时本轮测试收工。服务端全量通过 2224 项，3 项 opt-in 在 PostgreSQL 单跑通过，最后增加的调度和迟到读测试已补跑。Admin 78、Web 42、App 272 通过。后续分档规则编辑、剩余调试元数据、批改恢复及延迟验证见[实施边界](../../docs/technical/proposal-edu-agent-runtime.md#当前落地与验收边界)。

- 2026-12-24　[教育运行时维护入口](../../docs/technical/design-agent.md#同步答疑的维护入口)记录解题策略矩阵与批量任务。测试工作草稿 revision 6 已按 CLI 回读并与实例核对，未发布。编译器展开内部调试绑定时必须保留输入包的原始摘要，不能把某个组件契约或临时展开结果当成发布包。新增策略校验须同时覆盖可编辑草稿、只读快照与执行端。

- 2026-12-24　修改审核预算时同步核对 Admin 槽位、编译校验、调用方截止时间及线上请求的 Thinking 标志。区分 P95 目标和硬超时，回放方法及验收边界见 [运行时方案](../../docs/technical/proposal-edu-agent-runtime.md#当前落地与验收边界)。

- 2026-12-24　主循环只在 TurnRunner 装配。指定写入复用角色、Skill、Tool 权限与双阶段门禁，命令出错不得再次执行。创作能力内仅可调用受权读工具。变更单文档入口时要同时检查会话新建和 workspace_documents.change 修订、降级回执。

- 2026-12-24　工具目录以实际注册表为准，单看 Admin 文件会漏掉代码声明的工具。解题命令与求解内核已分离，离线评测也要引用同一 pipeline。入口见[工具目录](../../docs/technical/design-admin.md#运行时工具目录)。服务端全量测试指定 tests 目录，OBSERVATION_TEST_POSTGRES 仅单独用于观察专项，它会把 db_engine 换成已经开启事务的连接。

- 2026-12-24　预检实时读取 Admin，并输出实际来源 ID 和摘要。测试已发布快照的 MathStage 漂移为零仍因 Skill 目录过旧编译失败。在内存执行升级后摘要与第 10 版草稿一致，无需重复导入。同一草稿再升级摘要不变。未发布。

- 2026-12-25　OBSERVATION_TEST_POSTGRES=1 会让 tests/conftest.py 的 db_engine 变为已开启事务的 Connection。仅在观察专项启用。清空记录的独立会话与旧迁移的 begin() 需要独立 Engine，在一次性 PostgreSQL 上分别复核。旧迁移 27 依赖历史 self_reviews 表。

- 2026-12-25　[单项调试](../../docs/technical/design-agent.md#独立调试与慢请求定位)的计算、裁图不应触发服务端 settings 初始化。模型调用和 ORM 依赖延迟到需要它们的路径。显式导出快照校验失败时停止，不联系 Admin。学生审核槽位绑定教学契约，不能依赖某份 Skill 副本是否存在。当前发布仍含旧工具名，工作草稿 revision 10 可编译，不应绕过权限上限加载旧发布。

- 2026-12-25　技术文档单源收口：`docs/technical/agent-flow-current.md` 与 `docs/technical/proposal-edu-agent-runtime.md` 已合并入 [design-agent.md](../../docs/technical/design-agent.md) 并删除；同步更新 `design-server.md`、`domain-problem-solving.md`、`observability.md`、`topic-edu-agent-evolution.md`、根与服务端 `AGENTS.md`、`.github/workflows/server-ci.yml` 及 `test_catalog.py`（23 passed）。

- 2026-12-28　清理只固定内部超时、数据集数量或前端源码写法的测试。保留工具注册契约、答案审核模型隔离和评测数据往返验证，避免正常调参、扩充样本或等价重构触发误报。

- 2026-12-28　CN 的三个构建流程测试后直推深圳 ACR，Deploy CN 读取提交标签并输出同一 ACR 实例的 VPC 摘要，任何镜像缺失都在维护前停止。US 服务端继续使用 GHCR。切换及回滚依据见[部署手册](../../docs/deployment.md#深圳维护窗口操作)。

- 2026-12-29　深圳 ACR 个人版试验仓已构建并入库 HTML Sandbox（199 秒）和 Server（日志 341 秒，镜像层上传 58.6 秒），Guardian Web 首次克隆超时，重试后成功入库 103.828 MB 镜像。固定 Branch 规则也已验证可由 GitHub Actions 默认令牌推送触发。正式切换、候选摘要晋升和回滚按[部署手册](../../docs/deployment.md#深圳-acr-托管构建)操作。

- 2026-12-30　[成人任务](../../docs/technical/topic-task.md) 复用专业任务的原投递，运行记录只跟踪结果。测试业务库已备份并核验迁移 20261230_62，临时 PostgreSQL 双连接验证并发扫描和领取。测试 Admin 草稿实例回执 `draft:rev2:c04a44e8`，主备规划模型均返回 429 insufficient_quota。恢复额度后仍需验证真实对话和交付。
  PostgreSQL 返回的带时区时间需用 astimezone 转换。直接替换 tzinfo 会错移学情游标及租约。修复后任务套件在 SQLite 和 PostgreSQL 各通过 15 项。

- 2026-12-30　任务模型额度已恢复。规划和审核显式传入输出契约，区分执行前覆盖审核与执行后交付审核。到期运行在 previous 中标明已确认和允许的能力，避免再次提案。测试 Admin 默认 3021 超时，独立 3048 实例通过预检并回读 `draft:rev4:6edf0324`。真实检索可返回聚合页或错误年级，部分交付在结果对话中也要展示缺项。
