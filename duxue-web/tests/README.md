# MathStage 手动核心验收

需求与安全边界以 [MathStage 设计](../../docs/technical/domain-artifact-workspace.md#六端侧交互渲染底座离线-web-数理舞台duxue-mathstage-runtime) 为准。本表只维护验收映射，不复制需求。

| Feature | 核心旅程 | 手动验证入口 |
|---|---|---|
| CW-01 | 成人发起课件 → 独立求解与生成 → 沙箱/教学审核 → 实际步骤交互 | `npm run test:courseware:live` |
| CW-02 | 仅改标题颜色 → 教学文字不变 → 撤销 → 重做 | 同一脚本；比较实际颜色、可见正文与不可变 HTML 版本 |
| CW-03 | 保存 → 页面刷新 → 从资源库重开 | 同一脚本；核对 saved、版本、完整快照和重开后的渲染 |

实际连接：Web → FastAPI → 当前测试 Admin 草稿、ProblemSolving、真实生成模型和独立 Judge、HTML 预运行、PostgreSQL。脚本没有 API/模型 mock，不接入 PR 或发布前 E2E。它验证这三条核心路径，不穷举模型内容或所有交互。

## 手动运行

先启动测试 Admin（含 `server:dev`）、Server，以及 Web 的 `npm run dev`。Server `.env` 使用 `APP_ENV=test`、业务库 `duxue-test` 和 Admin 工作草稿渠道。课件工作流升级见 [配置入口](../../duxue-server/agent_specs/README.md#mathstage-课件工作流)。

在 `duxue-server` 创建独立 QA 账号与一次性登录凭证，不发送短信/邮件：

```sh
.venv/bin/python scripts/prepare_mathstage_test_login.py --out var/qa/mathstage-manual/login.json
```

在 `duxue-web` 运行：

```sh
nvm use
WEB_TEST_URL=http://127.0.0.1:3031 \
MATHSTAGE_LOGIN_FILE=../duxue-server/var/qa/mathstage-manual/login.json \
MATHSTAGE_OUT_DIR=../duxue-server/var/qa/mathstage-manual/result \
npm run test:courseware:live
```

每次选择新的 QA 目录。验证码 30 分钟内有效、仅使用一次；凭证文件为 0600，不进入 Git。只允许测试环境创建账号，不改现有用户、角色或密码。运行会产生真实模型费用，课件与测试账号保留供复核。

结果目录包含 `report.json`、`v1.json`、`v2.json`、`reopened.json` 和各阶段截图。失败会保留 `failure.png`、错误信息及可取得的失败视图；不自动重抽模型结果。默认每个生成/修订等待上限为 10 分钟，可用 `MATHSTAGE_GENERATION_TIMEOUT_MS` 缩短。

## 边界专项

`npm run test:browser` 固定 API 响应，使用服务端真实 CSP/Bridge 装配，覆盖窗口隔离、异常、启动超时、心跳失联、恢复和资源库导航竞态。它不能代替上面的真实服务 E2E。

服务端门禁、补丁原子性、执行预算、截图与修订范围传递、保存及 UDS 故障恢复分别由 [门禁测试](../../duxue-server/tests/unit/tutoring/test_html_courseware_gates.py)、[Workflow 测试](../../duxue-server/tests/unit/tutoring/test_mathstage_workflow.py)、[沙箱测试](../../duxue-server/tests/unit/tutoring/test_html_sandbox_server.py)和 [PostgreSQL 测试](../../duxue-server/tests/integration/test_saved_courseware_postgres.py)承担。

本地进程/UDS 通过不等于容器 OS 隔离通过。容器仍需按 `docker-compose.sandbox.yml` 验证无网络、只读文件系统、资源限额与故障后的服务恢复。
