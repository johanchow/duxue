# Agent 运行配置入口

单组件、只读工具、审核和最小 Agent Loop 使用 [debug_unit](../../docs/technical/design-agent.md#独立调试与慢请求定位)。显式指定 `--snapshot` 只影响该次调试，不更改生产 API 或 Worker 的配置来源。

## 配置维护与验收

修改前阅读 [Agent 设计中的配置铁律](../../docs/technical/design-agent.md#配置铁律)。管理台提供[草稿升级与版本导出命令](../../duxue-admin/README.md#配置快照导入导出)，后端读取方式见下文「本地联调」。

## 代码保留的内容

- `contracts.json`：稳定ID、输入输出契约、Prompt变量声明、处理器与工具授权上限，不含Prompt正文、模型名称/生成参数或静态工具正文。
- 专业流程的拓扑、处理器、条件、必经门禁和执行次数上限由 Python 维护。快照包含用于校验和展示的流程投影，详见[运行与配置边界](../../docs/technical/design-agent.md#同步答疑的维护入口)。
- `schemas/`：统一执行结果协议。

代码契约、处理器注册与发布包自带的Workflow共同形成兼容性摘要；计算时不读取本地流程基线，新增代码契约需要显式升级旧包。发布包必须完整包含代码契约及注册workflow要求的逻辑文件。代码不生成可编辑默认值。发布编译阶段同时构建并验证组件与流程目录；运行、管理目录、调试和评测均读取所选完整包，每轮固定、发布/回滚后下一轮切换。不能扩权或跳过必经审核。

## 运行模式

| 参数 | 含义 |
|---|---|
| `AGENT_CONFIG_SOURCE=admin` | 业务 API/Worker 唯一支持的配置来源，默认渠道为 release |
| `AGENT_CONFIG_CHANNEL` | `release` 跟随环境发布；本机显式设为 `working-draft` 跟随测试 Admin 工作草稿，没有草稿时读取测试发布。草稿渠道不写恢复缓存 |
| `AGENT_CONFIG_SOURCE_URL` | 私有发布接口前缀，例如`http://duxue-admin:3000/api/internal` |
| `AGENT_ADMIN_INTERNAL_TOKEN` | 与Admin一致、至少32字符的内部密钥 |
| `AGENT_CONFIG_CACHE` | 最后成功发布的持久缓存路径，正式Docker挂载`/app/var/admin` |
| `AGENT_CONFIG_SOURCE=snapshot` | 仅用于单元测试或纯离线无网复现；日常本地联调与本地离线评测一律直连 Admin |
| `AGENT_CONFIG_SNAPSHOT` | 仅在 `snapshot` 模式下使用的本地快照路径，Git 忽略 |

离线快照必须含`id/digest/bundle`，并验证完整性、代码契约和摘要；缺失/错误时明确拒绝，不从仓库补值。生产验证环境为prod，缓存与在线来源都不能混入测试环境或草稿。Admin暂时不可用时继续使用已验证缓存；无缓存时AI调用返回配置未就绪。每轮应用调用固定一次快照，发布/回滚只影响后续调用。API与Celery子进程分别维护加载状态。

`AI_MODEL_OVERRIDES`已停用；模型变化在Admin维护。评测的`--model/--variant`只修改评测进程内的实验对象，不回写快照或Admin。

## 本地联调

本地 App 联调在 Server 的 `.env` 使用 `AGENT_CONFIG_SOURCE=admin`、`AGENT_CONFIG_CHANNEL=working-draft`、`AGENT_CONFIG_SOURCE_URL=http://127.0.0.1:3021/api/internal`，内部通信密钥与本机测试 Admin 一致。约每 30 秒检查数据库草稿 revision，每轮答疑固定使用一版。用内部鉴权访问本机 API 的 `GET /internal/agent-admin/catalog` 查看实际 draft_id、revision、digest 和工具绑定。验证已发布行为时将渠道设为 `release`。

## 离线评测

离线评测默认直接通过 Admin 内部接口（`AGENT_CONFIG_SOURCE_URL` + `AGENT_ADMIN_INTERNAL_TOKEN`）一次性拉取配置并冻结到当次运行，不再要求先导出本地 JSON 文件；评测结束时将本次冻结的快照写入输出目录的只读 `config-snapshot.json` 作为审计留痕。

```bash
cd duxue-server
# 默认读取 AGENT_CONFIG_CHANNEL（未设时为 working-draft）
.venv/bin/python -m evals run --case omni-politics-008
# 显式指定测试发布版
.venv/bin/python -m evals run --config-channel release --case omni-politics-008
# 本地数据集离线评测同样默认直连 Admin
.venv/bin/python -m evals.local run --config-channel working-draft --out var/evals/local-check --preflight-only
```

`evals`（托管评测）、`evals.local`（本地文件评测）和 `evals.exams.run` 均支持 `--config-channel working-draft|release`；入口在导入模型前从 Admin 拉取一次并冻结，同一进程所有线程使用同一不可变快照，`manifest.json` 记录 `config_source`、`config_id`、`config_revision` 和完整 `config_digest`。`--config-snapshot` 仅保留给单元测试或纯离线无网复现。`validate/export/compare` 数据集操作不要求 Agent 配置或在线 Admin；评测数据、标注继续由 Git 维护。

## 单测与部署验证

`tests/fixtures/`是明确隔离的历史回归输入，由`tests/conftest.py`显式安装；不随镜像发布，不是业务配置维护源。部署前执行`python -m app.agent_specs preflight`验证Admin发布或兼容缓存，失败保留原容器。初次生产接入步骤见[部署文档](../../docs/deployment.md#生产server接入admin配置)。

统一离线 runner 不再使用配置包中的旧 `evals.semantic-judge`，独立评分由 Langfuse 原生 Evaluator 承担；执行、快照与限制见[离线评测设计](../../docs/technical/eval-offline.md)。

视频引用草稿升级使用 `python -m scripts.upgrade_video_reference <草稿导出> <新候选文件>`。脚本只写本地新文件，校验源摘要、编译候选并保留导入所需的来源版本。导入前按 [Admin 升级流程](../../duxue-admin/README.md#配置快照导入导出) 验证，检索与交付边界见 [MathStage 专题](../../docs/technical/topic-mathstage-interactive.md#23-视频参考与互动作品边界)。

视觉需求边界升级：`python -m scripts.upgrade_visual_request <Admin导出> <候选输出>`，再按 Admin 的 `config:import-upgrade` 写入草稿并回读。它仅澄清输入照片与输出图的职责，不改模型或思考档位；运行边界见[主动视觉交付闭环](../../docs/technical/domain-tutoring.md#93-主动视觉交付闭环)。

## 通用交互课件工作流（`interactive-courseware`）

`interactive-courseware` 是跨学科通用的交互动态 HTML 课件流水线，其初版/修订分支、沙箱修复回边和教学审核修复回边来自测试 Admin 的当前草稿。`courseware.author`、`courseware.revise`、`courseware.review` 的 Prompt、模型与参数均由同一快照加载；编排器在整次制作或修订内固定快照。`media.script_sandbox_prerun` 是代码门禁。发布前代码再次检查最终内容的预运行/审核摘要，配置不得绕过；模型执行预算最多 6 次、沙箱修复最多 2 次、教学审稿修复最多 1 次。6 次可容纳首次生成、两次沙箱修复、首次审稿、一次教学修复与复审；Admin 可配置更低预算，重试前仍为修复与复审预留调用数。其他工作流的模型执行上限保持不变。

已有原生 Web v1 或条件求解 v5 的测试草稿，使用 `--interactions` 增量升级到[两层交互规划](../../docs/technical/topic-mathstage-interactive.md#41-两层交互规划与导航)。在 v5 上叠加时保留条件边、模型参数与 v5 契约，仅更新相关提示词。已有两层规划的草稿也可用 `--grounding` 补齐条件求解。每次增量升级都重新读取最新草稿。先同步支持新版的 Admin 校验执行器、业务 API、Worker 和独立沙箱。无参数模式会重建旧版课件配置，勿用于本次升级。以下操作仅保存测试草稿，不自动发布。

```sh
# duxue-server；输出文件必须不存在
.venv/bin/python scripts/upgrade_mathstage.py --interactions var/qa/mathstage-candidate.json
# duxue-admin（Node 22）
npm run config:import-upgrade -- ../duxue-server/var/qa/mathstage-candidate.json
```

交互升级器从当前测试 Admin 工作草稿读取基线，携带 `migration_source` 做并发校验；保存后须重新回读 draft_id/revision/digest，并与业务 API 的 `/internal/agent-admin/catalog` 加载回执一致。代码不从升级脚本读取运行默认值。HTML 生成与修订使用独立的非思考模型参数，避免直接继承答疑思考预算；独立 Judge 同时接收完整候选、受限尺寸的实际截图，修订时还接收原 HTML 与修改要求。

单测夹具 `tests/fixtures/mathstage-admin.json` 从测试 Admin 已校验的草稿或发布导出，固定供相关用例使用。手动真实核心验证见 [Web feature map](../../duxue-web/tests/README.md)。

部署前还须将匹配配置发布到目标环境，并按 `docker-compose.sandbox.yml` 接入独立沙箱。当前测试草稿的回执和本地进程/UDS 验证不能代替生产配置发布或容器 OS 隔离验收。
