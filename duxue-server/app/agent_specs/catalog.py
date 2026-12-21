"""Load the single workflow inventory used by runtime and diagrams.

JSON selects reviewed node and component IDs.  It never imports arbitrary
handlers, evaluates expressions, grants permissions or implements guardrails.
"""

from __future__ import annotations

from contextvars import ContextVar
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.agent_specs import mathstage
from app.agent_specs.definitions import load_definitions
from app.agent_specs.education_workspace import MULTI_NODE_BINDINGS, UNITS as WORKSPACE_UNITS
from app.agent_specs.gaokao_contracts import WORKFLOWS as GAOKAO_WORKFLOWS
from app.agent_specs.guardian_contracts import WORKFLOWS as GUARDIAN_MENTOR_WORKFLOWS
from app.agent_specs.observation_contracts import WORKFLOWS as OBSERVATION_WORKFLOWS
from app.agent_specs.registrations import (
    LEGACY_LOOP,
    LEGACY_REVIEW,
    REVIEW,
    workflow_bindings,
)
from app.infrastructure.ai.components import COMPONENTS, ComponentSpec

_REQUIRED_CHECKS = {
    "planning": {"planning.confirmation_gate"},
    "tutoring": {
        "tutoring.candidate_schema", "tutoring.exit_gate", "tutoring.output_safety", "tutoring.candidate_exit",
        "tutoring.visual",
    },
}
_REVIEW_GATES = {
    ("tutoring.authority", "always"),
    ("tutoring.leak-judge", "requires_text_leak"),
    ("tutoring.visual-leak-judge", "requires_visual_leak"),
}
_CONDITIONS = {
    "authority_denied", "authority_allowed_needs_leak_check", "authority_allowed_no_leak_check",
    "authority_allowed_no_review", "needs_math_review", "needs_text_review", "needs_visual_review",
    "text_denied", "text_allowed_with_visual", "text_allowed_no_visual",
    "always", "requires_text_leak", "requires_visual_leak",
}
_MAX_LIMITS = {"model_calls": 4, "tool_calls": 3}
_BUSINESS = {"planning", "tutoring", "reflection"}


executing_node: ContextVar[tuple[str, str] | None] = ContextVar("executing_workflow_node", default=None)


class NodeSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    kind: Literal["agent", "gate", "action", "workflow"]
    display_name: str | None = None
    trace_kind: Literal["route", "node", "stage", "check"] | None = None
    ref: str | None = None
    trace: str | None = None
    handler: str | None = Field(default=None, alias="handler_id")
    graph_key: str | None = None
    parent: str | None = None
    required: bool = False

    @model_validator(mode="after")
    def implementation_reference(self):
        if self.kind == "action":
            if not self.handler or self.ref:
                raise ValueError(f"{self.id}: action requires handler and forbids ref")
        elif not self.ref or self.handler:
            raise ValueError(f"{self.id}: Agent/Gate requires ref and forbids handler")
        return self


class EdgeSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    source: str = Field(alias="from")
    target: str = Field(alias="to")
    condition: str | None = Field(default=None, alias="condition_id")
    via: str | None = None


class AgentSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["workflow"]
    id: str
    version: str
    handler: str
    execution: Literal["turn_graph"] | None = None
    rollout_percent: int = Field(default=0, strict=True, ge=0, le=100)
    invocation_agent: str | None = None
    entry: str
    nodes: list[NodeSpec]
    edges: list[EdgeSpec]
    targets: list[str] = Field(default_factory=list)
    required_checks: list[str] = Field(default_factory=list)
    required_gates: list[dict[str, str]] = Field(default_factory=list)
    limits: dict[str, int] = Field(default_factory=dict)

    @model_validator(mode="after")
    def valid_topology(self):
        if self.execution:
            from app.agent_specs.tutoring_paths import validate_paths
            validate_paths(self)
        nodes = {node.id: node for node in self.nodes}
        if len(nodes) != len(self.nodes):
            raise ValueError(f"{self.id}: duplicate node ID")
        if self.entry not in nodes:
            raise ValueError(f"{self.id}: missing entry {self.entry}")
        for node in self.nodes:
            if not node.id.startswith(f"{self.id}."):
                raise ValueError(f"{self.id}: foreign node {node.id}")
            if node.parent and node.parent not in nodes:
                raise ValueError(f"{self.id}: missing parent {node.parent}")
            if node.parent == node.id:
                raise ValueError(f"{self.id}: self parent {node.id}")
        for edge in self.edges:
            if edge.source not in nodes and edge.source != "START":
                raise ValueError(f"{self.id}: unknown edge source {edge.source}")
            if edge.target not in nodes and edge.target != "END":
                raise ValueError(f"{self.id}: unknown edge target {edge.target}")
            if edge.via and edge.via not in nodes:
                raise ValueError(f"{self.id}: unknown edge router {edge.via}")
            if self.id in (REVIEW, LEGACY_REVIEW) and edge.condition and edge.condition not in _CONDITIONS:
                raise ValueError(f"{self.id}: unknown condition {edge.condition}")
        if not any(edge.source == "START" and edge.target == self.entry for edge in self.edges):
            raise ValueError(f"{self.id}: START must enter {self.entry}")
        if not any(edge.target == "END" for edge in self.edges):
            raise ValueError(f"{self.id}: END is unreachable")
        reachable = {"START"}
        while True:
            discovered = reachable | {
                edge.target for edge in self.edges if edge.source in reachable
            }
            if discovered == reachable:
                break
            reachable = discovered
        if "END" not in reachable:
            raise ValueError(f"{self.id}: END is unreachable from START")
        for node in self.nodes:
            if (not node.parent and node.trace_kind != "stage"
                    and node.id not in reachable
                    and node.id not in {edge.via for edge in self.edges}):
                raise ValueError(f"{self.id}: unreachable flow node {node.id}")
            seen = {node.id}
            parent = node.parent
            while parent:
                if parent in seen:
                    raise ValueError(f"{self.id}: parent cycle at {parent}")
                seen.add(parent)
                parent = nodes[parent].parent
        for check in self.required_checks:
            if check not in nodes or not nodes[check].required:
                raise ValueError(f"{self.id}: missing required check {check}")
        if self.id in (REVIEW, LEGACY_REVIEW):
            declared = {(item.get("ref"), item.get("when")) for item in self.required_gates}
            if declared != _REVIEW_GATES:
                raise ValueError(f"{self.id}: required Gate baseline differs")
            for item in self.required_gates:
                if item["when"] not in _CONDITIONS or not any(
                    node.kind == "gate" and node.ref == item["ref"] for node in self.nodes
                ):
                    raise ValueError(f"{self.id}: invalid required Gate {item}")
        declared_checks = {node.id for node in self.nodes
                           if self.id in _REQUIRED_CHECKS
                           and node.required}
        if declared_checks != set(self.required_checks):
            raise ValueError(f"{self.id}: required checks list differs from nodes")
        for limit, value in self.limits.items():
            ceiling = (mathstage.MAX_MODEL_CALLS
                       if self.id == mathstage.FLOW and limit == "model_calls"
                       else _MAX_LIMITS.get(limit, 0))
            if value < 1 or value > ceiling:
                raise ValueError(f"{self.id}: unsafe limit {limit}={value}")
        return self

    def node(self, name: str) -> NodeSpec:
        node_id = name if name.startswith(f"{self.id}.") else f"{self.id}.{name}"
        return next(node for node in self.nodes if node.id == node_id)


class StepIdentity(BaseModel):
    owner: str
    version: str
    node_id: str
    kind: str
    required: bool
    # The configured object this step executes. Distinct from ``kind``, which is
    # only the trace shape (route, node, stage, check, tool).
    unit_kind: Literal["agent", "gate", "tool", "action", "workflow"]
    unit_id: str
    unit_version: str


def _configured_unit(ref: str) -> tuple[str, str, str]:
    """Return the definition kind, stable id and version for an Agent, Gate or Tool."""
    definitions = load_definitions()
    for collection in (definitions.units, definitions.code_agents, definitions.code_gates, definitions.tools):
        item = collection.get(ref)
        if item is not None:
            return item.kind, item.id, item.version
    raise ValueError(f"unknown configured unit {ref}")


def _node_unit(spec: AgentSpec, node: NodeSpec) -> tuple[str, str, str]:
    """An action lives only in its Workflow; an Agent or Gate keeps its own version."""
    if node.kind == "action":
        return "action", node.id, spec.version
    if node.kind == "workflow":
        return "workflow", node.ref, spec.version
    return _configured_unit(node.ref or "")


def _node_components(node: NodeSpec) -> list[str]:
    if node.ref and node.ref in load_definitions().units:
        return [model.component_id for model in load_definitions().units[node.ref].models]
    return []


class AgentCatalog:
    def __init__(self, specs: dict[str, AgentSpec], directory: Path):
        self.specs = specs
        self.directory = directory
        self._steps: dict[tuple[str, str], StepIdentity] = {}
        self._components: dict[str, StepIdentity] = {}
        referenced: set[str] = set()
        from graphlib import TopologicalSorter

        from app.agent_specs.subworkflows import (
            COMPACT_LOOP_CONDITIONS,
            MATH_NODE,
            PARALLEL_VET_CONDITIONS,
            RETRY_NODE,
            VET_NODE,
            call_targets,
            review_workflow_id,
        )

        bindings_for_release = workflow_bindings(legacy=LEGACY_LOOP in specs, legacy_review=LEGACY_REVIEW in specs)
        review_id = review_workflow_id(specs)
        math_node = review_id + ".math_consistency"
        calls = {key: {node.ref for node in spec.nodes if node.kind == "workflow"}
                 for key, spec in specs.items()}
        if set().union(*calls.values()) - specs.keys():
            raise ValueError("unknown subworkflow reference")
        TopologicalSorter(calls).prepare()  # Reject cycles before binding the reviewed handlers.
        for spec in specs.values():
            if spec.id in OBSERVATION_WORKFLOWS:
                from app.agent_specs.observation_contracts import workflow_documents
                expected = workflow_documents()['workflows/'+spec.id+'.json']
                # Bind mandatory business stages and branch semantics; execute the artifact.
                actual_nodes = {n.id:n.ref for n in spec.nodes}
                expected_nodes = {n['id']:n['ref'] for n in expected['nodes']}
                actual_edges = {(e.source,e.target,e.condition) for e in spec.edges}
                expected_edges = {(e['from'],e['to'],e.get('condition_id')) for e in expected['edges']}
                if spec.id == 'behavior-observation' and (actual_nodes != expected_nodes or actual_edges != expected_edges):
                    raise ValueError('observation required protocol nodes or business branches changed')
                if spec.id == 'behavior-report' and [n.ref for n in spec.nodes] != ['behavior.report']:
                    raise ValueError('report required protocol node changed')
            from app.agent_specs import blueprint_steps
            staged = spec.id in GAOKAO_WORKFLOWS and blueprint_steps.EXTRACT in load_definitions().units
            if staged:
                expected = blueprint_steps.workflow(
                    mentor_language=any(e.condition == "mentor_language" for e in spec.edges),
                    v2_edges=any(e.condition == "has_verified_stem" for e in spec.edges),
                )
                actual = spec.model_dump(by_alias=True, exclude_defaults=True)
                if any(actual[key] != expected[key] for key in ("entry", "nodes", "edges")):
                    raise ValueError("blueprint required protocol nodes or branches changed")
            if not staged and spec.id in GAOKAO_WORKFLOWS and [n.ref for n in spec.nodes] != GAOKAO_WORKFLOWS[spec.id]:
                raise ValueError("gaokao blueprint required protocol node changed")
            from app.agent_specs import guardian_contracts as mentor
            mentor_staged = spec.id == mentor.MENTOR_WORKFLOW_ID and mentor.MENTOR_REVIEW_ID in load_definitions().units
            mentor_parent = spec.id == mentor.MENTOR_WORKFLOW_ID and spec.entry == mentor.MENTOR_PREPARE
            if mentor_parent:
                expected = mentor.parent_workflow()
                actual = spec.model_dump(by_alias=True, exclude_defaults=True)
                if (mentor_staged or blueprint_steps.EXTRACT not in load_definitions().units
                        or any(actual.get(key) != expected[key] for key in ("nodes", "edges"))
                        or not 1 <= spec.limits.get("model_calls", 0) <= 2 or spec.required_gates):
                    raise ValueError("invalid guardian mentor parent topology or budget")
            if mentor_staged:
                expected = (mentor.staged_workflow() if mentor.MENTOR_REPAIR_ID in load_definitions().units
                            else mentor.simple_workflow())
                actual = spec.model_dump(by_alias=True, exclude_defaults=True)
                if any(actual[key] != expected[key] for key in ("entry", "nodes", "edges")) or spec.required_gates:
                    raise ValueError("guardian mentor required review topology changed")
            if not mentor_parent and not mentor_staged and spec.id in GUARDIAN_MENTOR_WORKFLOWS and [n.ref for n in spec.nodes] != GUARDIAN_MENTOR_WORKFLOWS[spec.id]:
                raise ValueError("guardian mentor required protocol node changed")
            if spec.id == mathstage.FLOW:
                mathstage.validate_safety(spec.model_dump(by_alias=True, exclude_defaults=True))
            registration = (
                {'conditions': {'eligible','ineligible'} if spec.id == 'behavior-observation' else set(), 'handlers':set()}
                if spec.id in OBSERVATION_WORKFLOWS or spec.id in GAOKAO_WORKFLOWS or spec.id in GUARDIAN_MENTOR_WORKFLOWS
                else {"conditions": {"permitted", "denied"}, "handlers": set()} if spec.id == "ward-creative"
                else {"conditions": set(), "handlers": set()} if (
                    spec.id in {u.replace(".", "-") for u in WORKSPACE_UNITS}
                    and (spec.id not in MULTI_NODE_BINDINGS or len(spec.nodes) <= 1)
                )
                else (
                    MULTI_NODE_BINDINGS[spec.id]
                    if spec.id != "edu-skill-runner" or "edu.main-agent" in load_definitions().units
                    else {
                        "handlers": {"runner.dispatch_skill"},
                        "conditions": {
                            "route_general",
                            "route_skill",
                            "route_finish",
                            "continue_composite",
                            "finish_composite",
                        },
                    }
                ) if spec.id in MULTI_NODE_BINDINGS
                else mathstage.GROUNDING_BINDINGS if spec.id == mathstage.FLOW
                else bindings_for_release[spec.id]
            )
            if staged:
                registration = {"handlers": {blueprint_steps.FINISH}, "conditions": set(blueprint_steps.CONDITIONS)}
            if mentor_staged:
                registration = {"handlers": {mentor.MENTOR_DELIVER_ID}, "conditions": mentor.MENTOR_BRANCHES}
            if mentor_parent:
                registration = {"handlers": {mentor.MENTOR_PREPARE, mentor.MENTOR_FINISH},
                                "conditions": mentor.MENTOR_PARENT_BRANCHES}
            expected_handler = "coordinator" if spec.id == "companion" else spec.id
            if spec.handler != expected_handler:
                raise ValueError(f"{spec.id}: workflow handler must match its domain")
            handlers = {node.handler for node in spec.nodes if node.handler}
            conditions = {edge.condition for edge in spec.edges if edge.condition}
            conditions.update(gate["when"] for gate in spec.required_gates)
            if calls[spec.id] and not mentor_parent:
                bindings = {node.id: node.ref for node in spec.nodes if node.kind == "workflow"}
                if spec.id != "tutoring" or bindings != call_targets(specs):
                    raise ValueError("unknown subworkflow binding")
                vet_spec = specs[review_id]
                vet_is_parallel = any(n.id == math_node for n in vet_spec.nodes)
                math = next((n for n in spec.nodes if n.id == MATH_NODE), None)
                if vet_is_parallel:
                    if (
                        math is not None
                        or spec.node(VET_NODE).trace != VET_NODE
                        or spec.node(RETRY_NODE).trace != RETRY_NODE
                        or not spec.execution and not any(
                            edge.source == "tutoring.exit_gate" and edge.target == VET_NODE and not edge.condition
                            for edge in spec.edges
                        )
                    ):
                        raise ValueError("invalid tutoring review topology")
                else:
                    if (math is None or math.kind != "gate" or math.ref != "tutoring.leak-judge" or math.trace != MATH_NODE
                            or spec.node(VET_NODE).trace != VET_NODE or spec.node(RETRY_NODE).trace != RETRY_NODE
                            or not spec.execution and not any(edge.source == "tutoring.exit_gate" and edge.target == MATH_NODE and not edge.condition
                                       for edge in spec.edges)
                            or not spec.execution and not any(edge.source == MATH_NODE and edge.target == VET_NODE
                                       and edge.condition == "math_allowed" for edge in spec.edges)):
                        raise ValueError("invalid tutoring review topology")
                    registration = {"handlers": registration["handlers"],
                                    "conditions": registration["conditions"] | {"math_allowed"}}
            if spec.id == review_id and any(n.id == math_node for n in spec.nodes):
                registration = {
                    "handlers": registration["handlers"],
                    "conditions": registration["conditions"] | set(PARALLEL_VET_CONDITIONS),
                }
            if spec.id in {LEGACY_LOOP, RETRY_NODE} and any(e.condition in COMPACT_LOOP_CONDITIONS for e in spec.edges):
                registration = {
                    "handlers": registration["handlers"],
                    "conditions": registration["conditions"] | set(COMPACT_LOOP_CONDITIONS),
                }
            if spec.execution:
                from app.agent_specs.tutoring_paths import PORTS
                registration = {
                    "handlers": registration["handlers"] | {"tutoring." + key for key in PORTS},
                    "conditions": set().union(*(outputs for _, outputs in PORTS.values())),
                }
            if handlers - registration["handlers"]:
                raise ValueError(f"{spec.id}: unknown action handler")
            if conditions - registration["conditions"]:
                raise ValueError(f"{spec.id}: unknown condition")
            if spec.id in _BUSINESS and spec.invocation_agent != spec.id + ".session-turn":
                raise ValueError(f"{spec.id}: invalid code Agent binding")
            if spec.invocation_agent and spec.invocation_agent not in load_definitions().code_agents:
                raise ValueError(f"{spec.id}: unknown code Agent")
            for node in spec.nodes:
                if node.kind == "agent" and node.ref not in load_definitions().units and node.ref not in load_definitions().code_agents:
                    raise ValueError(f"{node.id}: unknown Agent reference {node.ref}")
                if node.kind == "agent" and node.ref in load_definitions().units and load_definitions().units[node.ref].kind != "agent":
                    raise ValueError(f"{node.id}: Gate cannot be used as Agent")
                if node.kind == "gate" and node.ref not in load_definitions().code_gates and (
                    node.ref not in load_definitions().units or load_definitions().units[node.ref].kind != "gate"
                ):
                    raise ValueError(f"{node.id}: unknown Gate reference {node.ref}")
                for component_id in _node_components(node):
                    COMPONENTS.get(component_id)
                    referenced.add(component_id)
                    if (node.id == MATH_NODE and calls[spec.id]) or node.id == math_node:
                        continue  # Shared Judge; default identity belongs to the text review.
                    if staged and (
                        (node.ref == "tutoring.blueprint-planner" and node.id == blueprint_steps.node_id("primary"))
                        or (node.ref == blueprint_steps.BACKUP and node.id == blueprint_steps.node_id("alternative"))
                    ):
                        continue  # Shared solver agent reused across T1/T2 routes.
                    if mentor_staged and node.id == "guardian-mentor.recheck":
                        continue
                    if spec.id == mathstage.FLOW and component_id in self._components:
                        continue  # Repairs reuse the configured revision Agent; executing_node records the visit.
                    if component_id in self._components:
                        raise ValueError(f"component assigned to multiple nodes: {component_id}")
                    unit_kind, unit_id, unit_version = _node_unit(spec, node)
                    self._components[component_id] = StepIdentity(
                        owner=spec.id, version=spec.version, node_id=node.id,
                        kind=node.kind, required=node.required,
                        unit_kind=unit_kind, unit_id=unit_id, unit_version=unit_version,
                    )
                if node.trace:
                    kind = node.trace_kind or ("check" if node.kind == "gate" else "node")
                    key = (kind, node.trace)
                    if key in self._steps:
                        raise ValueError(f"duplicate trace step {key}")
                    unit_kind, unit_id, unit_version = _node_unit(spec, node)
                    self._steps[key] = StepIdentity(
                        owner=spec.id, version=spec.version, node_id=node.id,
                        kind=kind, required=node.required,
                        unit_kind=unit_kind, unit_id=unit_id, unit_version=unit_version,
                    )
        missing_components = {item.component_id for item in COMPONENTS.all()} - referenced
        if missing_components:
            raise ValueError(f"unlisted components: {sorted(missing_components)}")
        tutoring = self.spec("tutoring")
        for tool_id in load_definitions().units["tutoring.turn"].tools:
            trace_name = tool_id.split(".", 1)[1]
            unit_kind, unit_id, unit_version = _configured_unit(tool_id)
            self._steps["tool", trace_name] = StepIdentity(
                owner="tutoring", version=tutoring.version,
                node_id=tool_id, kind="tool", required=False,
                unit_kind=unit_kind, unit_id=unit_id, unit_version=unit_version,
            )
        self._steps["tool", "unknown_tool"] = StepIdentity(
            owner="tutoring", version=tutoring.version,
            node_id="tutoring.unknown_tool", kind="tool", required=False,
            unit_kind="tool", unit_id="tutoring.unknown_tool", unit_version=tutoring.version,
        )
        for agent, checks in _REQUIRED_CHECKS.items():
            if agent == "planning" and agent not in specs:
                continue
            spec = self.spec(agent)
            if not checks.issubset(set(spec.required_checks)):
                raise ValueError(f"{agent}: missing required checks {sorted(checks - set(spec.required_checks))}")
            for check in checks:
                node = spec.node(check)
                expected = "planning.confirmation-gate" if check == "planning.confirmation_gate" else check
                if check == "tutoring.exit_gate":
                    valid = node.kind == "action" and node.handler == expected
                else:
                    valid = node.kind == "gate" and node.ref == expected
                if not valid:
                    raise ValueError(f"{check}: required check binding differs")
        if set(self.spec("tutoring").limits) != set(_MAX_LIMITS):
            raise ValueError("tutoring: model and tool limits are required")
        if set(self.spec("companion").targets) != (_BUSINESS & set(specs)) | {"clarify", "safety"}:
            raise ValueError("companion: route targets differ from business contexts")
        if not set(load_definitions().units["tutoring.turn"].tools).issubset({
            "tutoring.get_task_context", "tutoring.get_attempt_summary",
            "tutoring.lookup_history", "tutoring.math", "tutoring.science",
            "tutoring.inspect_image", "tutoring.widget_guidelines", "tutoring.web_search",
        }):
            raise ValueError("tutoring: tool permissions differ from code-owned handlers")

    @classmethod
    def from_directory(cls, directory: Path) -> AgentCatalog:
        specs = {}
        workflow_dir = directory / "workflows" if (directory / "workflows").is_dir() else directory
        for path in sorted(workflow_dir.glob("*.json")):
            spec = AgentSpec.model_validate_json(path.read_text(encoding="utf-8"))
            if path.stem != spec.id or spec.id in specs:
                raise ValueError(f"invalid agent file {path.name}")
            specs[spec.id] = spec
        expected = set(workflow_bindings(legacy=LEGACY_LOOP in specs, legacy_review=LEGACY_REVIEW in specs))
        from app.agent_specs.education_workspace import (
            MULTI_NODE_BINDINGS,
            UNITS,
            superseded_single_node_workflows,
        )
        if (
            {"edu.main-agent", "edu.skill-planner"} & load_definitions().units.keys()
            and "planning.intake" not in load_definitions().units
        ):
            from app.agent_specs.education_workspace import RETIRED_WORKFLOWS
            expected -= RETIRED_WORKFLOWS
        if mathstage.AUTHOR in load_definitions().units:
            expected.add(mathstage.FLOW)
        present_multi = {flow_id for flow_id in MULTI_NODE_BINDINGS if flow_id in specs}
        superseded = superseded_single_node_workflows(present_multi)
        expected.update(
            unit.replace(".", "-")
            for unit in UNITS
            if unit in load_definitions().units
            and unit.replace(".", "-") not in superseded
        )
        expected.update(present_multi)
        if "ward.story-pages" in load_definitions().units:
            expected.add("ward-creative")
        if "behavior.visible-activity" in load_definitions().units:
            expected |= set(OBSERVATION_WORKFLOWS)
        if "tutoring.blueprint-planner" in load_definitions().units:
            expected |= set(GAOKAO_WORKFLOWS)
        if "tutoring.mentor-explain" in load_definitions().units:
            expected |= set(GUARDIAN_MENTOR_WORKFLOWS)
        if set(specs) != expected:
            raise ValueError(f"agent definitions missing or unexpected: {sorted(specs)}")
        return cls(specs, directory)

    def spec(self, agent_id: str) -> AgentSpec:
        return self.specs[agent_id]

    def step(self, kind: str, trace_name: str) -> StepIdentity:
        try:
            identity = self._steps[kind, trace_name]
            digest = load_definitions().artifact_digest
            if digest:
                return identity.model_copy(update={"unit_version": digest, "version": digest})
            if identity.unit_kind not in {"action", "workflow"} and identity.unit_id != "tutoring.unknown_tool":
                _, _, version = _configured_unit(identity.unit_id)
                return identity.model_copy(update={"unit_version": version})
            return identity
        except KeyError as error:
            raise ValueError(f"unregistered agent step: {kind}/{trace_name}") from error

    def component(self, agent_id: str, node_name: str, index: int = 0) -> ComponentSpec:
        node = self.spec(agent_id).node(node_name)
        return COMPONENTS.get(_node_components(node)[index])

    def component_by_id(self, agent_id: str, component_id: str) -> ComponentSpec:
        if not any(component_id in _node_components(node)
                   for node in self.spec(agent_id).nodes):
            raise ValueError(f"{agent_id}: component {component_id} is not declared")
        return COMPONENTS.get(component_id)

    def component_identity(self, component_id: str) -> StepIdentity:
        identity = self._components[component_id]
        active = executing_node.get()
        if active and component_id in _node_components(self.spec(active[0]).node(active[1])):
            identity = identity.model_copy(update={"owner": active[0], "node_id": active[1]})
        digest = load_definitions().artifact_digest
        if digest:
            return identity.model_copy(update={"unit_version": digest, "version": digest})
        _, _, version = _configured_unit(identity.unit_id)
        return identity.model_copy(update={"unit_version": version})

    def require_edge(self, agent_id: str, source: str, target: str,
                     condition: str | None = None) -> None:
        spec = self.spec(agent_id)
        source_id = source if source == "START" else spec.node(source).id
        target_id = target if target == "END" else spec.node(target).id
        if not any(edge.source == source_id and edge.target == target_id
                   and edge.condition == condition for edge in spec.edges):
            raise ValueError(f"{agent_id}: undeclared transition {source_id} -> {target_id} ({condition})")

    def expanded(self, agent_id: str) -> dict:
        spec = self.spec(agent_id)
        result = spec.model_dump(by_alias=True)
        result["component_details"] = [
            {
                "id": component.component_id,
                "version": component.version,
                "model": component.model,
                "thinking_effort": component.thinking_effort,
                "prompt_id": component.prompt.id,
                "definition_digest": component.definition_digest,
                "prompt_fragments": {
                    name: fragment.model_dump(mode="json") for name, fragment in
                    load_definitions().component(component.component_id)[0].prompt.fragments.items()
                },
                "tools": {
                    tool_id: load_definitions().tools[tool_id].model_dump(mode="json") for tool_id in
                    load_definitions().component(component.component_id)[0].tools
                },
                "prompt_text": getattr(component.prompt, "text", getattr(component.prompt, "template", None)),
                "prompt_builder": getattr(component.prompt, "builder", None),
                "input_contract": component.input_contract,
                "output_contract": component.output_contract,
            }
            for component in COMPONENTS.all()
            if any(component.component_id in _node_components(node) for node in spec.nodes)
        ]
        return result


def load_catalog() -> AgentCatalog:
    definitions = load_definitions()
    if definitions.workflow_catalog is None:
        # Only explicit directory loaders (historical tests) take this path.
        # Compiled Admin bundles already own an eagerly validated catalog.
        definitions.workflow_catalog = AgentCatalog.from_directory(definitions.root)
    return definitions.workflow_catalog


def render_mermaid(catalog: AgentCatalog) -> str:
    lines = [
        "# 当前 Agent 流程图（自动生成）",
        "",
        "> 由当前选定的 Admin 导出快照生成；运行 `cd duxue-server && .venv/bin/python -m app.agent_specs export`。本文件是导出视图，不是配置来源。",
        "> 实线表示主要执行路径，虚线表示节点内部的条件步骤；门禁实际执行条件仍由代码裁决。",
        "> 独立 API 调用有各自的 Workflow；未连接的节点表示会话外阶段。",
        "",
    ]
    for spec in catalog.specs.values():
        lines.extend([f"## {spec.id} · {spec.version}", "", "```mermaid", "flowchart TD"])
        safe_id = spec.id.replace("-", "_").replace(".", "_")
        names = {node.id: f"{safe_id}_{node.id.split('.')[-1]}" for node in spec.nodes}
        names.update({"START": f"{safe_id}_START", "END": f"{safe_id}_END"})
        lines.append(f'  {names["START"]}([START])')
        lines.append(f'  {names["END"]}([END])')
        for node in spec.nodes:
            shape = "{{{}}}" if node.kind in {"check", "gate"} else "[{}]"
            lines.append(f"  {names[node.id]}{shape.format(node.id)}")
        for edge in spec.edges:
            label = f"|{edge.condition}|" if edge.condition else ""
            lines.append(f"  {names[edge.source]} -->{label} {names[edge.target]}")
        flowed = {edge.target for edge in spec.edges}
        for node in spec.nodes:
            if node.parent and node.id not in flowed:
                lines.append(f"  {names[node.parent]} -.-> {names[node.id]}")
        lines.extend(["```", "", "| 组件 | 模型 | Prompt |", "| --- | --- | --- |"])
        components = {item for node in spec.nodes for item in _node_components(node)}
        for component_id in sorted(components):
            component = COMPONENTS.get(component_id)
            lines.append(f"| `{component_id}@{component.version}` | `{component.model}` | `{component.prompt.id}` |")
        tool_refs = {
            tool for component_id in components
            for tool in load_definitions().component(component_id)[0].tools
        }
        lines.extend(["", f"工具：{', '.join(f'`{tool}`' for tool in sorted(tool_refs)) or '无'}。", ""])
    lines.append("具体 Prompt 正文：`cd duxue-server && .venv/bin/python -m app.agent_specs show <agent>`。")
    lines.append("")
    return "\n".join(lines)
