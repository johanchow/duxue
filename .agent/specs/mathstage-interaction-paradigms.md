---
slug: mathstage-interaction-paradigms
created: 2026-12-20T11:31:30Z
status: awaiting_acceptance
---
# MathStage 交互范式与生成预算

依据[MathStage 专题](../../docs/technical/topic-mathstage-interactive.md)及合并后的四条建议，打通轻量规划、创作、沙箱和审稿。范围为服务端、独立沙箱与测试 Admin 草稿，沿用现有原生 HTML 和宿主。保留工作区已有修改，不发布生产。

## 验收标准

- [x] 简单调参默认单一舞台，连续情境、分段引导、并列探索可表达。区分独立模块与共享场景步骤，五步称象不因数量被拒。构建与预测验证先作为候选样例。
- [x] 新版 Plan 只传原语、复杂度、组织方式和极简阶段意图（含主范式），不预编 DOM。Author 负责控件、可观测绑定和跨阶段状态。首创、精简重试、修复和 Review 保留必要上下文，旧版规划和历史修订兼容。
- [x] 同质控制默认一个主控、至多一个轻量辅助。同步精调、教学预设、播放和复位按需保留。按任务选布局，无强制播放器。独立模块默认 2–3 个，原则上不超过 4 个，精简优先保留核心反馈和安全核验。语义与软预算不做正则或数量硬拦截。
- [x] 原生热点和按钮操作有可见反馈可通过，空点击、装饰性变化、越级解锁有反例。覆盖阶段切换、回退、局部重试、全局复位及并列模式状态隔离。区分未观测与已判错，不放宽科学、任务保护或发布门禁。
- [x] 核对实际 Plan 和 Author 预算，检查代表性输出长度与截断回退，不默认提高预算或增加模型节点。相关自动化全绿，记录 Admin 回读、加载版本和预检结果。真人效果和 108 份生成对比单列后续验收，不以单测替代。

## 实现计划与完成度

- [x] 先写规划信息丢失与按钮误拒的复现用例。核对测试 Admin 生效契约、模型及输出上限，区分旧版、v3 和新版路径。
- [x] 在 duxue-server/app/agent_specs/mathstage.py、contracts.py 与对应 Schema 增量注册契约，保留旧快照指纹。在 application/ports/mentor_courseware.py、capabilities/courseware/mathstage_workflow.py 与 infrastructure/ai/mentor_courseware_adapters.py 打通传递，覆盖降级、旧元组与修订兼容。
- [x] 通过 scripts/upgrade_mathstage.py 准备可校验的测试 Admin 配置，统一 Plan、Author、Review 和精简重试指导，移除新链路中冲突的通用播放器要求。可编辑规则归 Admin。
- [x] 在 html_sandbox_executor/server.py 与 infrastructure/media/html_sandbox.py 补可观测动作验证，将证据送审。用真实 Chromium 正反例验证，不把任意点击视为有效。
- [x] 用 duxue-server/.venv/bin/python -m pytest 跑契约、工作流、适配器和沙箱回归，覆盖称象、透镜、分段推导、单滑块与历史课件。运行配置 preflight，回读测试草稿并核对实例加载回执，记录可复现结果和外部阻塞。
- [x] 合并有效规则到 MathStage 专题，提案改为指引，复核 diff。

## Gate 2 验收记录

- 服务端 .venv 定向回归 176 passed，9 条依赖弃用警告。范围为 tests/unit/tutoring 下 mathstage、courseware 用例，tests/unit/test_stage_checks.py、test_artifact_presentation.py 和 tests/contract/api 下 test_ward_stage.py、test_creative_works.py。历史 rev 28 夹具与当前 edu.skill-planner 契约不兼容，改用校验过的 rev 32 导出，创作图片迁移反例显式重建旧能力。
- 实测四个 Plan 输入，二次函数、称象、透镜、内接矩形分别选中单一舞台、连续情境、并列探索、分段引导，输出 79、131、111、111 tokens。每题一次最终抽样，未测稳定率。
- 植物细胞实测 Plan / Author / Review 输出 79 / 4073 / 82 tokens。Chromium 五次点击均有独立反馈，Review 通过并提示标签间距。交付预览在 390 和 1000 px 无横向溢出。见[本机样例](../previews/mathstage-cell-v4.html)。
- 测试 Admin 草稿 9a596216-8211-4635-a75c-246dba625823 rev 33，工作草稿运行时与 preflight 摘要 93bea5c4da5bee76aa2874f6d17975eff43ee171d792146f6b610254e26ffba5。旧 8011 执行器拒绝新契约，通过已更新的本机 8000 接口校验。验证后按版本检查恢复原内容，当前业务 API 回执 rev 34，摘要 14b2457464f90bb8f08baac5a3f891a59f8954d32988029a048683d2c3e6ae7b，与 rev 32 一致。未启用新版或发布生产。[升级方法](../../duxue-server/agent_specs/README.md)。
- [ ] 用户验收后归档。108 份生成与真人对照属于后续教学效果实验。

### 2026-12-20 条件求解合并与故障回归

- 在测试草稿 rev 36 上增量应用 `--interactions`。rev 37 已启用，Admin、业务 API 和预检摘要均为 `2b25a65a46f4da89b89ee6bb50fb28f7914fd23b718889382866115ae09a96ec`。未发布生产。两种升级顺序与重复执行的摘要一致。
- 先复现 v5 升级失败、初稿耗尽修复窗口、漏引号吞脚本、移动滑块超时和 Web 错误提示失真，再修复并回归。原称象样本定位到第 1 行第 11964 列的 `data-tex`，只补引号即通过。保留无反馈滑块失败用例。215 秒模拟初稿仍可修两次，首次修复消耗 101 秒后不会重开窗口。
- [称象预览](../previews/mathstage-elephant-v5.html)使用真实模型、内存仓库与 Chromium。Plan 选中 continuous_scene 和 principle_demo，未调用独立求解。初稿 JS 转义错误、首次修复后复位反馈不变，第二次修复后通过 6 条路径检查与独立 Review，交付等级 verified。仅为单次链路验证，未覆盖 Web 排队和常驻 Worker。
- 服务端课件定向 188 项通过，Web 32 项通过。服务端全量首轮 2083 项通过、5 项跳过，17 项临时库初始化报错，改用配套 PostgreSQL 14 工具后这 17 项全部通过。
