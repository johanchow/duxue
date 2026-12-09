---
slug: edu-main-agent
created: 2026-12-09T14:13:49Z
status: draft
---

# edu-main-agent spec

## 做什么 / 为什么
短期与长期一起落地：在 Admin 新建统一的 **`edu.main-agent`** 取代原先拆分的 `edu.skill-planner`（纯路由）与 `edu.general-agent`（只读对话），直接看图承接对话、调用只读工具或按需派发 L2/L3 技能；同时修复通用对话路径缺传上传图片（导致“没看到图片”）的问题，并拓宽 L2 `edu.creative_studio` 的文档整理/提题导出 PDF 职责描述。

## 验收标准
- [x] **统一主 Agent 契约与 Workflow**：新增 `edu.main-agent`（`MainAgentStep`，支持 `action: respond | call_read_tool | run_skill`，`accepts_images=True`，绑定只读工具上限 `tutoring.web_search` / `tutoring.inspect_image` / `tutoring.math`）；`workflows/edu-skill-runner.json` 收敛为 `edu-skill-runner.main (edu.main-agent)` + `edu-skill-runner.read_tool` + `edu-skill-runner.dispatch_skill` 三节点（含只读工具回环，完整反映在 Admin DAG 图）。
- [x] **图片透传生效**：主 Agent（及兼容旧快照的 `edu.general-agent`）在用户上传图片时，将受权图片加载为 `data_url` 传给多模态模型，不再出现已传图却回复“没有看到图片”的情况。
- [x] **L2 通用文档整理与提题导出 PDF 路由**：更新 `edu.creative_studio` 的技能描述与 `edu.creative-author` Prompt，明确覆盖“从图片提取题目（去作答/保留原图插图）、排版整理成可导出 PDF/DOCX/PPTX 的文档”，用户发类似指令时 `edu.main-agent` 能稳定派发 `edu.creative_studio` 生成可导出的 `creative_work`。
- [x] **历史快照向后兼容**：旧版仅含 `edu.skill-planner` / `edu.general-agent` 的 Admin 发布包与单测夹具继续编译与运行通过，不破坏存量线上快照。
- [x] **Admin 配置同步与预检**：通过 `scripts/upgrade_edu_workspace.py` 更新本地测试 Admin `working-draft`（新增 `agents/edu.main-agent.json` 主模型 `deepseek-v4.1-flash-1017` / 备选 `qwen3.8-flash`、移除 `agents/edu.skill-planner.json` 与 `agents/edu.general-agent.json`、更新 `workflows/edu-skill-runner.json` 与 `skills/edu.creative_studio.json`），Admin 回读校验与 `python -m app.agent_specs preflight` 全通过。
- [x] **测试与文档齐备**：服务端相关单测与契约测试全绿；[domain-conversation.md](../../docs/technical/domain-conversation.md) 同步更新（与代码同一 commit）。

## 实现计划（Gate 1：填完等人确认，不许自转）
- **影响文件**：
  1. `duxue-server/app/agent_specs/education_workspace.py`：新增 `MainAgentStep` 契约与 `edu.main-agent` 定义；更新 `MULTI_NODE_BINDINGS["edu-skill-runner"]`、`multi_node_workflows()`（2 节点拓扑）、`SUPERSEDED_SINGLE_NODE_WORKFLOWS`；兼容新快照（有 `edu.main-agent` 无 `edu.skill-planner`）与旧快照（有 `edu.skill-planner` 无 `edu.main-agent`）。
  2. `duxue-server/app/agent_specs/admin_bundle.py`：为 `edu.main-agent` 授予 `GENERAL_AGENT_ALLOWED_TOOLS` 工具上限，并将 `edu.main-agent` 纳入工作台组件编译判定。
  3. `duxue-server/app/application/capabilities/workspace/education_workspace.py`：新增 `has_main_agent()` / `run_main_step(..., owner=...)`（含图片加载透传，最多 4 张），同时为 `run_general_step()` 补齐图片透传；`locked_skill` 轻量 Handoff 在新快照下走 `edu.main-agent`、旧快照下回退 `edu.skill-planner`。
  4. `duxue-server/app/application/agent_entry/selected_skill.py`：`run_adult_composite_turn()` 优先使用 `edu.main-agent` 单入口循环（直接 `respond` / `call_read_tool` / `run_skill`），旧快照继续走原有 `choose_skill` + `run_general_step` 兼容分支。
  5. `duxue-server/app/agent_runtime/skills/edu.creative_studio.json` & `duxue-server/app/agent_specs/creative_delivery.py`：拓宽 `edu.creative_studio` 描述与 `AUTHOR_INSTRUCTIONS`，覆盖图片提题（仅题干、去作答、按需 `image_crop` 保留题图）整理为可导出 PDF/DOCX/PPTX 的文档。
  6. `duxue-server/scripts/upgrade_edu_workspace.py`：支持在 Admin 草稿中新增 `edu.main-agent`（主 `qwen3.7-plus-2026-05-26` / 备选 `qwen3.8-flash`，支持视觉输入）、更新 `edu-skill-runner` 与 `edu.creative_studio` 技能声明、移除已取代的 `edu.skill-planner` 与 `edu.general-agent`。
  7. `docs/technical/domain-conversation.md`：更新顶层编排 `edu-skill-runner` 与 `edu.main-agent` 设计说明。
  8. `duxue-server/tests/unit/agent/`：新增与更新单测覆盖 `edu.main-agent` 编译/兼容、图片透传、只读工具调用、派发 `edu.creative_studio` 与多步复合编排。
- **测试计划**：
  - `duxue-server/.venv/bin/pytest -q tests/unit/agent/` 及相关 `tests/unit/tutoring/` / `tests/contract/api/` 用例全绿；
  - 执行 `upgrade_edu_workspace.py` 升级本地测试 Admin `working-draft` 并回读验证；
  - 执行 `duxue-server/.venv/bin/python -m app.agent_specs preflight` 验证通过。

## 实现清单（完成度，做完一项把 [ ] 改成 [x]）
- [x] 1. 新增 `edu.main-agent` 契约、Workflow 拓扑与 `admin_bundle` 编译兼容
- [x] 2. 实现 `run_main_step`（含图片透传）与 `selected_skill.py` 单主 Agent 循环（保留旧快照兼容）
- [x] 3. 拓宽 `edu.creative_studio` 技能描述与 `AUTHOR_INSTRUCTIONS`（提题整理/PDF 导出场景）
- [x] 4. 更新 `scripts/upgrade_edu_workspace.py` 并升级本地测试 Admin `working-draft` + `preflight` 验证
- [x] 5. 补充单元测试与更新 `docs/technical/domain-conversation.md`，跑通全量相关测试

## 备注
- 遵循 `AGENTS.md` 与 `docs/technical/design-agent.md` 配置铁律：本次仅升级测试 Admin `working-draft`，不自动发布生产。
