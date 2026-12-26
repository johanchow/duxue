"""Read-only education gate inventory. Request handlers stay at their call sites."""

from app.agent_runtime.gate_definition import GateSpec

POLICIES = (
    GateSpec(
        "tutoring.answer_protection",
        "学生答疑路由授权",
        "限制学生可用的答疑路径，不裁决答案内容",
        "code",
    ),
    GateSpec("ward.anti_ghostwriting", "创作权限", "限制代写与创作入口", "code"),
    GateSpec(
        "artifact.verification_honesty",
        "产物核验声明",
        "检查产物交付与核验声明是否符合授权",
        "code",
    ),
    GateSpec(
        "media.script_sandbox_prerun",
        "脚本预运行授权",
        "限制脚本交付路径，沙箱由专业工具执行",
        "code",
    ),
)
STUDENT_TEXT = GateSpec(
    "delivery.student_text",
    "学生直答防泄题",
    "核验纯文本直答能否原样交付",
    "judge",
    "tutoring.text-review",
)
WORKSHEET = GateSpec(
    "delivery.worksheet",
    "整页作答证据审核",
    "仅允许通过原图核验的行进入固定模板",
    "judge",
    "tutoring.leak-judge",
)
TUTOR_EXIT = GateSpec(
    "tutoring.exit_gate",
    "复杂辅导出口",
    "汇总教学授权、数学与文本、视觉审核结果",
    "code",
)
DELIVERY = (STUDENT_TEXT, WORKSHEET, TUTOR_EXIT)


def policy_runner(handlers):
    from app.agent_runtime.gates import GateRunner

    return GateRunner(handlers, definitions={spec.id: spec for spec in POLICIES})
