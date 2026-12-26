"""Read-only management inventory derived from the runtime configuration catalog."""

from app.agent_specs.admin_bundle import _artifact_document
from app.agent_specs.catalog import load_catalog

# Display metadata has no effect on execution or the release compatibility hash.
AGENT_PURPOSES = {
    "behavior.visible-activity": ("图片可见活动解释", "分钟窗口多图观察；保留未知，不推断内心状态。"),
    "behavior.support-opportunity": ("帮助机会评估", "达到持续状态条件后评估是否值得询问；不直接发送邀请。"),
    "evals.semantic-judge": ("离线评测裁判", "按用例rubric独立评分；未校准结果不作发布门槛。"),
    "companion.intent": (
        "对话意图路由",
        "理解当前请求，提出进入计划、答疑或复盘等场景的路由候选。",
    ),
    "evaluation.review-aspects": (
        "自述维度归纳",
        "从孩子的原话中提取复盘维度和逐字依据，不把主观自述写成客观记忆。",
    ),
    "planning.intake": (
        "计划信息整理",
        "把孩子的安排表达整理成计划候选，交由领域规则和确认门禁处理。",
    ),
    "planning.session-turn": (
        "计划会话执行",
        "执行授权的单轮计划用例，负责确认恢复与受控业务写入。",
    ),
    "reflection.session-turn": (
        "复盘会话执行",
        "执行授权的复盘会话，组织自述反馈和相关领域操作。",
    ),
    "study.sprint-intake": (
        "专注挑战信息提取",
        "从自然语言提取主动限时专注挑战的候选参数。",
    ),
    "task.intake": (
        "任务信息提取",
        "从自然语言提取任务候选信息，保留领域校验与确认边界。",
    ),
    "tutoring.learning-assessor": ("教学进展评估", "回合提交后独立评估学生表现，不参与实时回复与安全放行。"),
    "tutoring.image-target": (
        "答疑图片定位",
        "判断本轮提问指向哪张已授权图片，帮助答疑模型获取正确题面。",
    ),
    "tutoring.session-turn": (
        "答疑会话执行",
        "组织单轮答疑、审核、重试及受控教学事实写入，固定本轮配置快照。",
    ),
    "tutoring.turn": (
        "启发式答疑",
        "结合题面与授权上下文生成分步提示、配图或发音候选，经独立门禁审核后交付。",
    ),
}


COMPONENT_PURPOSES = {
    **AGENT_PURPOSES,
    "companion.scene-switch": (
        "场景切换裁判",
        "审核跨场景切换候选，判断是否需要向孩子确认。",
    ),
    "planning.confirmation-gate": (
        "计划确认门禁",
        "在修改计划事实前检查确认条件，拒绝未经确认的写入。",
    ),
    "tutoring.authority": (
        "教学权限门禁",
        "按当前题目与教学状态裁决候选动作是否允许。",
    ),
    "tutoring.candidate_exit": (
        "答疑出口门禁",
        "校验候选是否满足本轮允许交付的出口约束。",
    ),
    "tutoring.candidate_schema": (
        "答疑结构校验",
        "校验模型答疑候选的结构化字段与协议。",
    ),
    "tutoring.leak-judge": (
        "文字答案保护裁判",
        "独立审核文字候选是否泄露受保护题目的最终答案。",
    ),
    "tutoring.output_safety": (
        "答疑输出安全门禁",
        "交付前执行既有输出安全检查，失败时使用安全兜底。",
    ),
    "tutoring.tool_budget": ("工具预算门禁", "约束本轮模型使用工具的次数与权限。"),
    "tutoring.visual-leak-judge": (
        "配图答案保护裁判",
        "独立审核配图是否泄露受保护题目的答案。",
    ),
    "tutoring.visual": ("配图交付门禁", "检查配图满足当前教学动作与交付规则。"),
    "tutoring.visual_schema": ("配图结构校验", "检查模型生成配图的结构化协议。"),
    "tutoring.get_task_context": (
        "任务上下文工具",
        "读取当前已授权任务的上下文，不扩大数据访问范围。",
    ),
    "tutoring.get_attempt_summary": (
        "作答摘要工具",
        "读取已授权作答尝试的摘要，为启发式答疑提供依据。",
    ),
    "tutoring.math": ("数学核验工具", "受限四则与SymPy核验，结果不改变答案保护。"),
    "tutoring.science": ("多学科符号与约束引擎", "覆盖高阶数学、含参反例证伪、物理量纲、化学守恒与生物遗传核算。"),
    "tutoring.web_search": ("学习资料检索", "按当前学习目的查找网页或真实照片。"),
    "tutoring.inspect_image": ("局部看图放大工具", "在当前已授权图片上按归一化坐标裁剪放大细节，图片字节不进遥测。"),
    "tutoring.blueprint-planner": ("内部解题蓝图规划", "首轮复杂新题生成服务端私有路线、里程碑与预验算锚点，绝不下发客户端。"),
    "tutoring.blueprint-backup": ("异构备用与替代求解", "T1 确定性引擎证伪后的异构重解，以及 T2 并发替代路线求解；可独立配置模型家族。"),
    "tutoring.stem-extract": ("首次读题与分级", "从原题与图片逐项转写结构化题面并定级 T0/T1/T2，不解题。"),
    "tutoring.stem-review": ("按需独立复读题面", "仅在模糊/涂改或引擎证伪怀疑读错时独立复读关键数值、符号与设问。"),
    "tutoring.select-route": ("题库缓存与路径路由", "查询已授权题库命中、判断是否需初读复读，并按 T0/T1/T2 分流。"),
    "tutoring.reread-check": ("关键条件一致性核对", "比对初读与复读的关键数值、符号与设问；确认分歧直接短路。"),
    "tutoring.verify-route": ("确定性引擎核验(T1)", "调用 math_executor 对普通题锚点输出四态核验（verified/contradicted/not_applicable/unknown）。"),
    "tutoring.verify-backup": ("确定性引擎核验(备用)", "对异构备用求解结果执行四态确定性引擎核验。"),
    "tutoring.verify-t2": ("确定性引擎核验与双路比对", "对 T2 并发双路执行确定性核验、证伪淘汰与三态比对（consistent/contradicted/incomparable）。"),
    "tutoring.mentor-explain": ("家长视角导师说题解析", "仅限成人体验沙盒：基于已核验解题骨架生成考点本质、完整破题链路与常见卡点解析，零学生域写入。"),
    "tutoring.lookup_history": ("答疑历史工具", "查询授权范围内的历史答疑上下文。"),
    "tutoring.widget_guidelines": (
        "配图规范工具",
        "返回只读的SVG配图规范，生成与修复使用同一正文。",
    ),
    "edu.main-agent": (
        "教育通用主 Agent",
        "统一承接成人工作台对话（含看图）：可直接回答、调用只读工具（检索/局部放大/计算），或按需派发 L2/L3 领域技能完成复合任务。",
    ),
}
WORKFLOW_DESCRIPTIONS = {
    "interactive-courseware": "通用跨学科交互课件流水线：按需核验 → HTML 生成或精准修订 → 离线沙箱预运行 → 独立教学审核 → 受控发布；修复回边与预算来自当前 Admin 配置。",
    "eval-grading": "独立评价离线回放结果，按用例rubric给出分数与证据。",
    "companion": "识别对话意图，审核场景切换，并将请求路由到相应业务流程。",
    "planning": "组织计划信息整理、安排确认与受控写入，支持会话恢复。",
    "reflection": "组织孩子的原话复盘和单轮反馈，不将主观自述写入客观记忆。",
    "review-aspects": "从自述原文提取复盘维度与逐字依据。",
    "sprint-intake": "从自然语言提取主动限时专注挑战的候选参数。",
    "task-intake": "将自然语言整理为结构化任务候选。",
    "tutoring-learning-assessor": "异步评估引导前后学生表达中的变化。",
    "tutoring.model_loop": "生成答复并按审核结果有界重试。",
    "tutoring-retry": "组织主模型尝试、泄露修复、备用模型及配图的有界重试。",
    "tutoring.review_candidate": "审核候选回复的教学权限、数学依据、正文及配图。",
    "tutoring-vet": "依次进行教学权限、文字答案保护与必要的配图答案保护审核。",
    "tutoring": "执行单轮启发答疑，串联题面定位、模型生成、审核、安全交付与教学事实写入。",
    "tutoring-blueprint": "首轮复杂新题生成服务端私有路线、里程碑与确定性预验算锚点。",
    "guardian-mentor": "家长体验视角：结合服务端已核验解题骨架生成考点本质、完整破题链路与常见卡点解析。",
    "edu-worksheet-grading": "逐页读卷，逐题独立核验参考答案并对照学生作答，汇总判定与待人工复核项。",
    "edu-lesson-pack": "生成教案和变式题，逐题独立求解核验，将无法核验的练习标为待复核。",
    "edu-skill-runner": "教育通用主 Agent 顶层编排：主 Agent 直接看图理解意图，可循环调用只读工具或派发 L2/L3 领域技能，直至收口交付。",
    "edu-skill-planner": "根据本轮请求和已完成步骤，决定下一项教育技能、只读工具调用或结束交付。",
    "edu-creative-studio": "根据指令生成或修订创作产物，并核验实际交付内容。",
    "ward-creative": "支持学生画图和故事共创，在交付前检查作业代写与安全边界。",
}


from app.agent_specs.observation_contracts import CODE_AGENTS as OBSERVATION_CODE_AGENTS

COMPONENT_PURPOSES.update({key: (label, '确定性代码 Agent；处理器与协议受代码注册约束。') for key,label in OBSERVATION_CODE_AGENTS.items()})
WORKFLOW_DESCRIPTIONS.update({
    "behavior-observation": "图片准备 → 活动解释 → 状态累计 → 达到阈值时评估帮助 → 规则门禁 → 提示呈现；各阶段按持久任务恢复。",
    'behavior-visible-activity': '受权图片准备 → 多图活动解释 → 时段和证据校验',
    'behavior-support-opportunity': '受权图片准备 → 帮助机会评估 → 候选证据校验',
    'behavior-aggregate': '持续状态归并并发布不可变观察日版本',
    'behavior-invitation': '根据最新观察、授权、额度与冷却决定邀请',
    'behavior-report': '依据锁定的事实来源生成晚间报告版本',
})


def management_inventory(bundle):
    from app.agent_specs.professional import code_workflows

    catalog = load_catalog()
    workflows = {
        key: _artifact_document(spec.model_dump(mode="json", by_alias=True))
        for key, spec in catalog.specs.items()
    }
    from app.agent_specs.solve_policy import FILE
    bindings = workflows
    if FILE in bundle["files"]:
        workflows = {key: doc for key, doc in bindings.items() if f"workflows/{key}.json" in bundle["files"]}
    files = {
        name: doc
        for name, doc in bundle["files"].items()
        if doc.get("kind") in {"agent", "gate", "tool"}
    }
    definitions = {definition["id"]: definition for definition in files.values()}

    components = []
    for path, definition in files.items():
        identifier = definition["id"]
        name, description = COMPONENT_PURPOSES.get(
            identifier, (identifier, "尚未补充作用简介；可查看完整配置。")
        )
        implementation = definition.get("implementation", "tool")
        component_type = (
            ("model-agent" if implementation == "llm" else "code-agent")
            if definition["kind"] == "agent"
            else ("model-judge" if implementation == "judge" else "code-gate")
            if definition["kind"] == "gate"
            else "tool"
        )
        components.append(
            {
                "id": identifier,
                "name": definition.get("display_name") or name,
                "description": definition.get("description") or description,
                "kind": definition["kind"],
                "type": component_type,
                "implementation": implementation,
                "file": path,
                "editable": True,
                "editable_fields": (
                    ["models", "prompt", "tools", "display_name", "description"]
                    if implementation in {"llm", "judge"}
                    else ["static_result", "display_name", "description"]
                    if definition.get("handler_id") == "tool.static_result"
                    else ["display_name", "description"]
                ),
                "workflows": [
                    key
                    for key, flow in workflows.items()
                    if flow["invocation_agent"] == identifier
                    or any(
                        node["ref"] == identifier
                        or identifier
                        in definitions.get(node["ref"], {}).get("tools", [])
                        for node in flow["nodes"]
                    )
                ],
            }
        )
    agents = [item for item in components if item["kind"] == "agent"]
    return {
        "components": components,
        "code_workflows": [g["id"] for g in code_workflows(bundle["files"]).values()],
        "workflow_descriptions": {
            key: WORKFLOW_DESCRIPTIONS.get(key, "尚未补充简介。") for key in workflows
        },
        "source": "admin-snapshot",
        "agents": agents,
        "definitions": definitions,
        "workflows": workflows,
        "counts": {
            "agents": len(agents),
            "components": len(components),
            "model_agents": sum(a["implementation"] == "llm" for a in agents),
            "code_agents": sum(a["implementation"] == "code" for a in agents),
            "gates": sum(d["kind"] == "gate" for d in definitions.values()),
            "tools": sum(d["kind"] == "tool" for d in definitions.values()),
            "workflows": len(workflows),
        },
    }
