---
slug: mathstage-core-validation
created: 2026-11-30T09:38:00Z
status: awaiting_acceptance
---

# MathStage 核心正确性与手动自动化验收

## 范围与依据

用户已确认：仅 Guardian Web；本轮完成 Admin Workflow 托管并修改测试草稿；允许真实模型调用和测试业务库验收。不做历史测试课件兼容，不增加逐 PR/发布前 E2E，不追求覆盖率。不发布生产、不修改现有用户密码或角色。

需求事实源：[MathStage 设计](../../docs/technical/domain-artifact-workspace.md#六端侧交互渲染底座离线-web-数理舞台duxue-mathstage-runtime)。持久的 feature map 与手动运行说明唯一归属 [Web 验收说明](../../duxue-web/tests/README.md)。

## 验收与实施清单

- [x] 初稿、修复稿和修订的最终候选均独立审核；异常/非法裁决失败安全，低置信不晋升。
- [x] Patch 唯一命中、原子回滚；未生效不能发布虚假成功；修订失败保留原版并提示。
- [x] 发布前匹配最终内容的沙箱/审核摘要；独立 Judge 接收完整 HTML、实际截图，修订还含原 HTML 和修改要求。
- [x] Admin 托管分支、生成/修订/审核配置及修复回边，代码强制预算和必经门禁；整轮固定快照。
- [x] 沙箱本地进程/UDS 墙钟超时强杀并恢复后续请求；Web 启动/心跳/脚本故障降级与重建。
- [x] 真实 Web→API→Admin/模型/沙箱→PostgreSQL 核心 CW-01/02/03 全通过；保存、刷新、重开验证完整版本。
- [x] 资源库导航竞态先红后绿；低置信状态在容器外展示待人工复核（专项回归及真实已保存资源只读重开验证）。
- [x] 测试 Admin 回读与业务 API 加载摘要一致；Admin 页面实际展示 12 个流程节点（含 START/END）。
- [x] 最终全量回归、Web 构建、文档/笔记和 diff review 收尾。
- [ ] 实际容器镜像/OS 隔离验收：Docker 的既有代理 192.168.5.2:7890 拒绝连接。已统一咨询用户如何处理，未擅自更改代理。
- [ ] 用户验收后归档（项目 feature 流程 Gate 2）。

## 配置与真实验收证据

- 测试工作草稿 `9caecb96-2fec-4861-841f-8689e2392908` 最新为 revision 6，digest `e1f7c19264c52adc1d5a8b17d672e45563311d066dc41086de25569fde14eebc`；未发布。本次仅将 MathStage model_calls 从 4 调到 6，并刷新契约兼容摘要；从保存后草稿导出单测夹具。临时业务 API 8001 加载回执与回读身份一致（runtime-catalog-budget.json）；原 8000 配置未加载返回 503，保留原进程。此前真实 E2E 使用 revision 5、digest `43ad983512bb901e8d5c24bfdb22669c831c1f01d4b7b3be97d906c07e94afd9`。
- 本地业务库 `duxue-test`，只读检查迁移 `20261129_51 (head)`。本轮未改表结构或迁移。独立 QA 账号创建与真实登录不发短信/邮件，不操作现有业务记录。
- revision 5 的真实核心课件 `4f5dd396-7796-44d7-8ef4-2042c2a176f1`；v1→标题局部改色 v2→Undo/Redo→保存→刷新后资源库重开。正文保持一致，版本完整快照一致，三项通过。
- 本轮最新样例的 ProblemSolving 基线为 low，最终诚实保留 low_confidence；真实资源重开后容器外待人工复核标签通过只读验证，见 ui-honesty.json 与 05 截图。其面积图分块比例尚待人工复核，手动观察记录在 manual-review.json；这条成功路径不能表述为该样例已完成确定性数学核验或教学质量全通过。此前 revision 4 样例曾交付 verified，均保留原始结果，不重抽挑选。
- 生成 trace `b8bb87887ffe63bcf771f4604f505139`；修订 trace `05a97f3f30345e1bd21b70110b4d11fd`。发布日志与根观察输出记录内容摘要、配置摘要及模型单元执行数。
- 实际 Admin 图页检查使用 30 分钟审计运维会话，验证后注销；未重置密码或调整角色。原 bootstrap 登录凭据失效，不继续尝试密码。
- 本地 ignored 证据：`duxue-server/var/qa/mathstage-core-20261130/`。`e2e-acceptance/report.json` 是最终三条核心路径结果；对应 v1/v2/reopened JSON 和 01～05 截图。Admin 回读、API 加载、数据库核查和页面图分别保存；早期生成失败与导航失败证据同目录保留。

## 红绿与限制

- 审核/Patch 先复现 11 fail，再修复；死循环使后续请求不可用先复现后修复；Web 启动超时、迟到恢复覆盖资源库及低置信标记缺失均有失败证据。
- 首次真实生成继承答疑 thinking=medium，16K token 全为 reasoning，未产出 HTML；配置迁移修正为 HTML 生成/修订独立的 off 参数后交付。没有放松审核换取通过。
- 追加审阅修复后服务端全量 1599 passed / 4 skipped、3 subtests passed（pytest-budget.log）；本次变更 Python Ruff 与 diff 检查通过。
- Admin 72 项与 typecheck 通过。Web 固定 API 的浏览器回归使用真实 CSP/Bridge，但与真实核心 E2E 分开记录。Web 最终 2 项单测、生产构建及生产构建上的浏览器回归通过；临时验收服务已停止，保留原有 3021 服务。
- CI 仅补现有沙箱集成测试需要的 Chromium 安装；没有接入新的真实模型或确定性核心 E2E 作业。
- 本地截图与单个乘法样例不能保证所有学科、所有交互状态的教学正确性；容器 OS 隔离也不能由本地进程测试替代。

- 用户追加审阅修复：MathStage 预算 6 覆盖两次沙箱修复与一次教学修复共存，其他流程上限不变、更低 Admin 预算仍生效；进程组尚未建立的 PermissionError 回退到单进程回收。新增 10 项参数化回归，先红后绿；本次未重复调用真实模型。

- 追加本机入口恢复：用户确认使用 3031，实际 8000 原进程旧校验器拒绝 rev6 的 model_calls=6（validate 422 / catalog 503）。已用项目虚拟环境重启实际 API，catalog 与同草稿 validate 均 200，加载 rev6 与上述 digest；8000 保持运行。证据 runtime-catalog-recovered-8000.json；未自动重发用户任务，仍待用户确认实际生成。
