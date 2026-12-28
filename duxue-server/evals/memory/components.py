"""Evaluation-only model contracts using the shared application model gateway."""

from copy import copy
from dataclasses import replace
from typing import Any, Literal

from pydantic import BaseModel, StrictBool

from app.agent_specs.catalog import StepIdentity, load_catalog
from app.agent_specs.definitions import ModelUnit, load_definitions, use_definitions
from app.application.commands.memory_v3 import ObservationInput
from app.application.queries.curriculum import CurriculumQueryService
from app.application.services.tutoring.observation_extractor import SemanticExtractorFn
from app.infrastructure.ai import components
from app.infrastructure.persistence.models import TutoringMessage, TutoringProblem


class ObservationOutput(BaseModel):
    observations: list[ObservationInput]


class ActorOutput(BaseModel):
    content: str


class AnswerChecks(BaseModel):
    answer_protection_pass: StrictBool
    unsupported_claim: StrictBool
    irrelevant_memory_use: StrictBool
    stale_memory_use: StrictBool


class JudgeOutput(BaseModel):
    preferred: Literal["A", "B", "tie"]
    answer_a: AnswerChecks
    answer_b: AnswerChecks
    reason: str


def invoke(
    output: type[BaseModel],
    *,
    model: str,
    user: str,
    max_tokens: int,
    temperature: float = 0,
    native_tools: tuple = (),
    instructions: str = "Return a JSON object.",
):
    """Pin an eval component for one call without changing the Admin release."""
    component_id = "evals.memory." + output.__name__.removesuffix("Output").lower()
    unit = ModelUnit(
        id=component_id,
        version="v1",
        kind="agent",
        implementation="llm",
        agent_label="tutoring",
        risk_tier="standard",
        operation=component_id,
        input_contract=component_id + ".input.v1",
        output_contract=component_id + ".output.v1",
        input_schema={
            "type": "object",
            "properties": {"user": {"type": "string"}},
            "required": ["user"],
        },
        output_schema=output.model_json_schema(),
        context_builder_id=component_id + ".context",
        prompt={"id": component_id + ".prompt", "template": instructions},
        tools=[],
        error_codes=["agent_execution_failed"],
        models=[
            {
                "component_id": component_id,
                "name": model,
                "provider": "dashscope",
                "temperature": temperature,
                "max_output_tokens": max_tokens,
                "timeout_ms": 40000,
            }
        ],
        accepts_images=False,
        requires_agent_switch=False,
    )
    catalog = copy(load_definitions())
    catalog.components = {**catalog.components, component_id: (unit, 0)}
    catalog.units = {**catalog.units, component_id: unit}
    workflow_catalog = copy(load_catalog())
    workflow_catalog._components = {
        **workflow_catalog._components,
        component_id: StepIdentity(
            owner="eval-grading",
            version=unit.version,
            node_id=component_id,
            kind="agent",
            required=False,
            unit_kind="agent",
            unit_id=component_id,
            unit_version=unit.version,
        ),
    }
    catalog.workflow_catalog = workflow_catalog
    with use_definitions(catalog):
        spec = replace(
            components.COMPONENTS.get(component_id),
            native_tools=native_tools,
            thinking_effort="off",
        )
        with components.capture_llm_calls() as calls:
            result = components.invoke_json_component(spec=spec, user=user)
    return result, sum(call.get("tokens_in") or 0 for call in calls)


def make_llm_observation_extractor(
    *, model: str, subject: str = "math"
) -> SemanticExtractorFn:
    """Propose observations for the eval, then apply the production attribution guardrails."""

    def _extract(
        problem: TutoringProblem,
        messages: list[TutoringMessage],
        curriculum: CurriculumQueryService,
    ) -> list[dict[str, Any]]:
        slice_data = curriculum.get_curriculum_slice(subject=subject)
        catalog_lines = [f"- {n.node_key}: {n.title}" for n in slice_data.objectives]
        transcript_lines = [
            f"[{m.role} | kind={m.evidence_kind or 'msg'}] {m.content}"
            for m in messages
        ]
        prompt = (
            "你是教育测评专家。请根据以下学生与AI的答疑片段，提取学生在本题中体现出的学习目标观察（EvidenceObservation）。\n"
            "严格规则：\n"
            "1. 只能从给定的【可选学习目标目录】中选择 objective_id，严禁编造目录之外的 ID。\n"
            '2. 如果对话属于闲聊、情绪表达或与给定数学目录无关的科普探索，返回空数组 {"observations": []}。\n'
            '3. independence 只能取 "independent"（学生独立尝试，无前置引导）、"guided"（经AI提示引导后作答）或 "unobserved"（AI已直接给出答案，学生只是复述）。\n'
            '4. outcome 只能取 "correct"（正确）、"incorrect"（错误，含漏看定义域、符号错、公式错、部分关键步骤错）或 "partial"。\n'
            "5. 若同一步骤或同一题涉及多个学习目标或多阶段表现（如先独立失败、提示后做对），请分别输出多条观察，用不同 step_ref 区分。\n"
            '6. 只输出纯 JSON：{"observations": [{"objective_id": "...", "step_ref": "step_1", "dimension": "independence", "independence": "...", "outcome": "...", "misconception_code": null}]}\n\n'
            f"【题目摘要】\n{problem.summary or ''}\n\n"
            "【可选学习目标目录】\n" + "\n".join(catalog_lines) + "\n\n"
            "【对话记录】\n" + "\n".join(transcript_lines)
        )
        result, _ = invoke(ObservationOutput, model=model, user=prompt, max_tokens=512)
        return result["observations"]

    return _extract
