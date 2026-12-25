"""Complete Admin artifacts with code-owned contracts and editable component values."""

from __future__ import annotations

import copy
import hashlib
import json
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from app.agent_specs import (
    blueprint_steps,
    creative_work,
    education_workspace,
    mathstage,
    reminder_policy,
    web_search,
)
from app.agent_specs.configuration import code_contract
from app.agent_specs.definitions import DefinitionCatalog, ModelProfilesDocument
from app.agent_specs.gaokao_contracts import FILES as GAOKAO_FILES
from app.agent_specs.gaokao_contracts import PLANNER_ID as GAOKAO_PLANNER_ID
from app.agent_specs.gaokao_contracts import TOOL_AUTHORITY_ADDITIONS as GAOKAO_TOOLS
from app.agent_specs.gaokao_contracts import WORKFLOWS as GAOKAO_WORKFLOWS
from app.agent_specs.gaokao_contracts import frozen_contracts as gaokao_contracts
from app.agent_specs.guardian_contracts import FILES as GUARDIAN_MENTOR_FILES
from app.agent_specs.guardian_contracts import (
    MENTOR_EXPLAIN_ID,
    MENTOR_REPAIR_ID,
    MENTOR_REVIEW_ID,
    staged_contracts,
)
from app.agent_specs.guardian_contracts import WORKFLOWS as GUARDIAN_MENTOR_WORKFLOWS
from app.agent_specs.guardian_contracts import (
    bundle_contracts as guardian_mentor_contracts,
)
from app.agent_specs.observation_contracts import FILES as OBSERVATION_FILES
from app.agent_specs.observation_contracts import WORKFLOWS as OBSERVATION_WORKFLOWS
from app.agent_specs.observation_contracts import contracts as observation_contracts
from app.agent_specs.registrations import LEGACY_LOOP, LEGACY_REVIEW, workflow_bindings
from app.contexts.behavior_analysis.domain.reminder_rules import ReminderPolicy


# Every JSON is carried by the published artifact. Code owns the file whitelist
# and protected contract; values are not filled from local defaults at load time.
def _bindings_for_files(files):
    result = workflow_bindings(legacy=f"workflows/{LEGACY_LOOP}.json" in files,
                             legacy_review=f"workflows/{LEGACY_REVIEW}.json" in files)

    if education_workspace.has_workspace_files(files):
        mn_bindings = education_workspace.multi_node_bindings(files)
        superseded = education_workspace.superseded_single_node_workflows(mn_bindings)
        result = {
            **result,
            **{
                unit.replace(".", "-"): {"conditions": set(), "handlers": set()}
                for unit in education_workspace.UNITS
                if f"agents/{unit}.json" in files and unit.replace(".", "-") not in superseded
            },
            **mn_bindings,
        }
    if education_workspace.retired_configuration(files):
        result = {k:v for k,v in result.items() if k not in education_workspace.RETIRED_WORKFLOWS}
        if "gates/companion.scene-switch.json" not in files:
            result = {**result, "companion": {"conditions": set(), "handlers": {"decide"}}}
    if mathstage.FILES <= set(files):
        result = {**result, mathstage.FLOW: mathstage.bindings_for(files)}
    return result


def digest(value) -> str:
    return hashlib.sha256(
        json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()


def _artifact_document(raw):
    doc = copy.deepcopy(raw)
    if doc.get("kind") in {"agent", "gate", "tool", "workflow"}:
        doc.pop("version", None)
    for model in doc.get("models", []):
        model.pop("version", None)
    if "prompt" in doc:
        doc["prompt"]["id"] = doc["id"] + ".prompt"
        for name, fragment in doc["prompt"].get("fragments", {}).items():
            fragment["id"] = doc["id"] + ".fragment." + name
    return doc


def _frozen(doc):
    result = copy.deepcopy(doc)
    from app.agent_specs.visual_delivery import strip_extension
    from app.agent_specs.worksheet_review import (
        strip_extension as strip_worksheet_extension,
    )

    strip_extension(result)
    strip_worksheet_extension(result)
    if doc.get("kind") in {"agent", "gate", "tool"}:
        result.pop("display_name", None)
        result.pop("description", None)
    if result.get("implementation") in {"llm", "judge"}:
        for model in result["models"]:
            for key in (
                "name",
                "provider",
                "profile",
                "region_overrides",
                "temperature",
                "max_output_tokens",
                "timeout_ms",
                "thinking_effort",
                "enable_thinking",
                "thinking_budget",
                "guardian_t1_reasoning_effort",
                "guardian_crop_handoff",
                "guardian_distance_evidence",
                "worksheet_thinking_effort",
            ):
                model.pop(key, None)
        result["prompt"].pop("template")
        for fragment in result["prompt"].get("fragments", {}).values():
            fragment.pop("template")
        result.pop("tools")
    elif result.get("handler_id") == "tool.static_result":
        result.pop("static_result")
    return result


def _intent_hints_contracts(files: dict, base_files: dict) -> dict:
    doc = files.get("agents/companion.intent.json")
    props = (doc.get("output_schema") or {}).get("properties") if isinstance(doc, dict) else None
    if not isinstance(props, dict) or not ({"teaching_policy", "history_image_ref", "thinking", "thinking_effort"} & set(props)):
        return {}
    upgraded = copy.deepcopy(base_files["agents/companion.intent.json"])
    if "study_control" in props:
        from app.application.ports.companion import StudyControl
        upgraded["output_schema"]["properties"]["study_control"] = StudyControl.model_json_schema(mode="serialization")
        upgraded["output_schema"]["properties"]["intent"] = {"enum": ["tutoring", "unclear"]}
    if "off_sprint_topic" in props:
        upgraded["output_schema"]["properties"]["off_sprint_topic"] = {"type": "boolean"}
    if "creative_work" in props:
        upgraded["output_schema"]["properties"]["creative_work"] = {"type": "boolean"}
    if "teaching_policy" in props:
        schema = upgraded["output_schema"]
        schema["properties"]["teaching_policy"] = {"enum": ["homework", "pronunciation", "standard"]}
        schema["required"] = [*schema["required"], "teaching_policy"]
    if "history_image_ref" in props:
        upgraded["output_schema"]["properties"]["history_image_ref"] = {"enum": ["none", "needed"]}
    if "thinking_effort" in props:
        upgraded["output_schema"]["properties"]["thinking_effort"] = {"enum": ["off", "low", "medium", "high"]}
    if "thinking" in props:
        upgraded["output_schema"]["properties"]["thinking"] = {"enum": ["default", "off"]}
    return {"agents/companion.intent.json": upgraded}


_OPTIONAL_SYSTEM_FRAGMENTS: dict[str, tuple[str, ...]] = {
    "gates/tutoring.leak-judge.json": (
        "math_review",
        "image_review",
        "worksheet_evidence",
        "worksheet_rows",
        "visual_svg_geometry",
        "web_photo",
    ),
    "agents/tutoring.turn.json": (
        "image_review",
        "gaokao_blueprint",
        "visual_delivery_detail",
        "choice_and_submitted",
        "learning_search",
        "pronounce_rules",
    ),
}


def _system_fragment_contracts(files: dict, base_files: dict) -> dict:
    overrides: dict = {}
    for filename, allowed in _OPTIONAL_SYSTEM_FRAGMENTS.items():
        doc = files.get(filename)
        base = base_files.get(filename)
        if not isinstance(doc, dict) or not isinstance(base, dict):
            continue
        frags = (doc.get("prompt") or {}).get("fragments")
        if not isinstance(frags, dict):
            continue
        present = [name for name in allowed if name in frags]
        if not present:
            continue
        upgraded = copy.deepcopy(base)
        target_frags = upgraded["prompt"].setdefault("fragments", {})
        unit_id = upgraded["id"]
        for name in present:
            target_frags[name] = {
                "id": f"{unit_id}.fragment.{name}",
                "variables": {},
            }
        overrides[filename] = upgraded
    return overrides


def _review_slots(files, contracts):
    if "skills/edu.worksheet_review.json" in files:
        name = "gates/tutoring.leak-judge.json"
        gate = copy.deepcopy(contracts[name])
        gate["models"] = [{"component_id": "tutoring.leak-judge"}, {"component_id": "tutoring.text-review"}]
        contracts[name] = gate


def contract_compatibility(files: dict) -> str:
    from app.agent_specs.solve_policy import FILE, SolvePolicy, expand

    if FILE in files:
        return digest({"policy": SolvePolicy.model_json_schema(), "bindings": contract_compatibility(expand(files))})

    # The envelope binds code contracts and the topology supplied by Admin.
    # Never reconstruct topology from a repository baseline. Keeping the same
    # fingerprint algorithm preserves already-published immutable artifacts.
    bindings = _bindings_for_files(files)
    workflow_files = {f"workflows/{name}.json" for name in bindings}
    has_obs = OBSERVATION_FILES <= set(files)
    has_gaokao = GAOKAO_FILES <= set(files)
    has_mentor = GUARDIAN_MENTOR_FILES <= set(files)
    base_with_extensions = {
        **code_contract()["files"],
        **(mathstage.contracts(files) if mathstage.FILES <= set(files) else {}),
        **({**creative_work.contracts(files), creative_work.WORKFLOW_FILE: creative_work.workflow()} if creative_work.FILES <= set(files) else {}),
        **(education_workspace.contracts(files) if education_workspace.has_workspace_files(files) else {}),
        **_intent_hints_contracts(files, code_contract()["files"]),
        **(web_search.upgraded_contracts(code_contract()["files"]) if web_search.FILE in files else {}),
    }
    base_with_extensions.update(_system_fragment_contracts(files, base_with_extensions))
    _review_slots(files, base_with_extensions)
    reminder_contracts = reminder_policy.upgraded_contracts({**code_contract()["files"], **observation_contracts()}) if reminder_policy.FILE in files else {}
    return digest({
        "files": {**base_with_extensions,
                  **(blueprint_steps.contracts(files) if f"agents/{blueprint_steps.EXTRACT}.json" in files else {}),
                  **(observation_contracts() if has_obs else {}), **reminder_contracts,
                  **(gaokao_contracts() if has_gaokao else {}),
                  **(guardian_mentor_contracts(files) if has_mentor else {}),
                  **(staged_contracts(include_repair=f"agents/{MENTOR_REPAIR_ID}.json" in files) if f"gates/{MENTOR_REVIEW_ID}.json" in files else {}),
                  **{name: ({k: v for k, v in doc.items() if k not in {"edges", "rollout_percent"}}
                            if name == "workflows/tutoring.json" and doc.get("execution") == "turn_graph" else doc)
                     for name, doc in files.items() if name in workflow_files or (has_obs and name in {f"workflows/{key}.json" for key in OBSERVATION_WORKFLOWS}) or (has_gaokao and name in {f"workflows/{key}.json" for key in GAOKAO_WORKFLOWS}) or (has_mentor and name in {f"workflows/{key}.json" for key in GUARDIAN_MENTOR_WORKFLOWS})}},
        "handlers": {key: {field: sorted(items) for field, items in value.items()}
                     for key, value in bindings.items()},
        "protocol": 3,
    })


@dataclass(frozen=True)
class CompiledBundle:
    digest: str
    catalog: DefinitionCatalog
    bundle: dict


MODEL_PROFILES_FILE = "routing/model-profiles.json"


def _resolve_models_for_region(
    models: list[dict],
    profiles_doc: ModelProfilesDocument | None,
    region: str,
) -> list[dict]:
    """Expand ``profile`` references and apply ``region_overrides`` for ``region``."""
    resolved: list[dict] = []
    seen_ids: set[str] = set()
    for raw_model in models:
        item = copy.deepcopy(raw_model)
        profile_name = item.pop("profile", None)
        overrides_map = item.pop("region_overrides", None)
        region_override = (
            overrides_map.get(region)
            if isinstance(overrides_map, dict) and isinstance(overrides_map.get(region), dict)
            else None
        )
        if profile_name:
            if profiles_doc is None or profile_name not in profiles_doc.profiles:
                raise ValueError(f"{item.get('component_id', 'model')}: unknown model profile '{profile_name}'")
            region_entries = profiles_doc.profiles[profile_name].get(region)
            if not region_entries:
                raise ValueError(
                    f"{item.get('component_id', 'model')}: model profile '{profile_name}' has no mapping for region '{region}'"
                )
            base_id = item["component_id"]
            for idx, entry in enumerate(region_entries):
                expanded = copy.deepcopy(item)
                if idx > 0:
                    candidate_id = f"{base_id}#fallback-{idx}"
                    while candidate_id in seen_ids:
                        candidate_id += "x"
                    expanded["component_id"] = candidate_id
                expanded["provider"] = entry.provider
                expanded["name"] = entry.name
                if entry.temperature is not None:
                    expanded["temperature"] = entry.temperature
                if entry.max_output_tokens is not None:
                    expanded["max_output_tokens"] = entry.max_output_tokens
                if entry.timeout_ms is not None:
                    expanded["timeout_ms"] = entry.timeout_ms
                if entry.thinking_effort is not None:
                    expanded["thinking_effort"] = entry.thinking_effort
                    for legacy_key in ("enable_thinking", "thinking_budget", "guardian_t1_reasoning_effort"):
                        expanded.pop(legacy_key, None)
                if region_override and idx == 0:
                    for key, value in region_override.items():
                        if value is not None:
                            expanded[key] = value
                            if key == "thinking_effort":
                                for legacy_key in ("enable_thinking", "thinking_budget", "guardian_t1_reasoning_effort"):
                                    expanded.pop(legacy_key, None)
                seen_ids.add(expanded["component_id"])
                resolved.append(expanded)
        else:
            if region_override:
                for key, value in region_override.items():
                    if value is not None:
                        item[key] = value
                        if key == "thinking_effort":
                            for legacy_key in ("enable_thinking", "thinking_budget", "guardian_t1_reasoning_effort"):
                                item.pop(legacy_key, None)
            seen_ids.add(item["component_id"])
            resolved.append(item)
    return resolved


def compile_bundle(bundle: dict, *, region: str | None = None) -> CompiledBundle:
    from app.agent_specs.solve_policy import FILE, SolvePolicy, expand

    source_bundle = bundle
    policy_doc = None
    if isinstance(bundle, dict) and isinstance(bundle.get("files"), dict) and FILE in bundle["files"]:
        policy_doc = SolvePolicy.model_validate(bundle["files"][FILE])
        if bundle.get("compatibility") != contract_compatibility(bundle["files"]):
            raise ValueError("code compatibility mismatch; validate the complete Admin snapshot")
        expanded = expand(bundle["files"])
        bundle = {**bundle, "files": expanded, "compatibility": contract_compatibility(expanded)}
    contracts = copy.deepcopy(code_contract())
    file_names = set(bundle.get("files", {})) if isinstance(bundle, dict) else set()
    if isinstance(bundle, dict) and isinstance(bundle.get("files"), dict):
        contracts["files"].update(_intent_hints_contracts(bundle["files"], contracts["files"]))
    workflow_files = {f"workflows/{name}.json" for name in _bindings_for_files(file_names)}
    has_observation = OBSERVATION_FILES <= file_names
    has_gaokao = GAOKAO_FILES <= file_names
    has_mentor = GUARDIAN_MENTOR_FILES <= file_names
    creative = creative_work.contracts(bundle["files"]) if creative_work.FILES <= file_names else {}
    if creative:
        workflow_files.add(creative_work.WORKFLOW_FILE)
        if bundle["files"][creative_work.WORKFLOW_FILE] != creative_work.workflow():
            raise ValueError("mandatory Ward authorship gate changed")
    workspace = education_workspace.contracts(bundle["files"]) if education_workspace.has_workspace_files(file_names) else {}
    stage = mathstage.contracts(bundle["files"]) if mathstage.FILES <= file_names else {}
    contracts["files"].update(stage)
    contracts["tool_authority"].update({name: [] for name in mathstage.MODELS} if stage else {})
    contracts["files"].update(workspace)
    contracts["tool_authority"].update(
        {
            doc["id"]: (
                list(education_workspace.GENERAL_AGENT_ALLOWED_TOOLS)
                if doc["id"] in {"edu.main-agent", "edu.general-agent"}
                else ["tutoring.web_search"]
                if doc["id"] == "edu.talk-plan"
                else []
            )
            for doc in workspace.values()
        }
    )
    contracts["files"].update(creative)
    if creative:
        contracts["tool_authority"].update({creative_work.GATE: [], creative_work.AUTHOR: []})
    split_files = {}
    if has_gaokao and f"agents/{blueprint_steps.EXTRACT}.json" in file_names:
        split_files = blueprint_steps.contracts(bundle["files"])
        contracts["files"].update(split_files)
        for uid in (blueprint_steps.EXTRACT, blueprint_steps.REREAD):
            contracts["tool_authority"][uid] = list(blueprint_steps.VISION_TOOLS)
        contracts["tool_authority"][blueprint_steps.BACKUP] = list(blueprint_steps.SOLVER_TOOLS)
    if web_search.FILE in file_names:
        contracts["files"].update(web_search.upgraded_contracts(contracts["files"]))
        contracts["tool_authority"]["tutoring.turn"].append(web_search.TOOL)
    if isinstance(bundle, dict) and isinstance(bundle.get("files"), dict):
        contracts["files"].update(_system_fragment_contracts(bundle["files"], contracts["files"]))
    if has_observation:
        contracts["files"].update(observation_contracts())
        contracts["tool_authority"].update({doc["id"]: [] for doc in observation_contracts().values()})
    if has_gaokao:
        contracts["files"].update(gaokao_contracts())
        contracts["tool_authority"][GAOKAO_PLANNER_ID] = (
            list(blueprint_steps.SOLVER_TOOLS) if split_files else []
        )
        contracts["tool_authority"]["tutoring.turn"] = list(
            dict.fromkeys([*contracts["tool_authority"]["tutoring.turn"], *GAOKAO_TOOLS])
        )
    if has_mentor:
        contracts["files"].update(guardian_mentor_contracts(bundle["files"]))
        contracts["tool_authority"][MENTOR_EXPLAIN_ID] = []
    mentor_stage = staged_contracts(include_repair=f"agents/{MENTOR_REPAIR_ID}.json" in file_names) if has_mentor and f"gates/{MENTOR_REVIEW_ID}.json" in file_names else {}
    if mentor_stage:
        contracts["files"].update(mentor_stage)
        contracts["tool_authority"].update({MENTOR_REVIEW_ID: [], MENTOR_REPAIR_ID: []})
    policy = None
    if reminder_policy.FILE in file_names:
        if not has_observation:
            raise ValueError("reminder policy requires observation workflow")
        policy = ReminderPolicy.model_validate(bundle["files"][reminder_policy.FILE]).model_dump()
        contracts["files"].update(reminder_policy.upgraded_contracts(contracts["files"]))
    from app.agent_runtime.skill_catalog import configured_skills
    education_skills = configured_skills(bundle.get("files", {}))
    _review_slots(bundle["files"], contracts["files"])
    from app.agent_runtime.tool_catalog import CREATIVE_AUDIO_TOOL, bootstrap_tools, configured_tools

    audio_tool = bundle["files"].get(CREATIVE_AUDIO_TOOL)
    education_tools = None
    if audio_tool is not None:
        baseline = bootstrap_tools()
        if not isinstance(audio_tool, dict):
            raise ValueError("malformed creative audio tool")
        if audio_tool.get("input_schema") != baseline[CREATIVE_AUDIO_TOOL]["input_schema"]:
            raise ValueError("creative audio input contract changed")
        education_tools = configured_tools({**baseline, CREATIVE_AUDIO_TOOL: audio_tool})
    creative_skill = education_skills.get("skills/edu.creative_studio.json", {})
    if "media.generate_audio" in creative_skill.get("tools", []) and education_tools is None:
        raise ValueError("creative skill requires a managed audio tool definition")
    model_profiles_doc = None
    if MODEL_PROFILES_FILE in file_names:
        model_profiles_doc = ModelProfilesDocument.model_validate(bundle["files"][MODEL_PROFILES_FILE])
    from app.bootstrap.settings import settings as runtime_settings

    active_region = (region or getattr(runtime_settings, "deploy_region", "cn") or "cn").strip().lower()
    expected_files = (
        set(code_contract()["files"]) | workflow_files | set(split_files) | set(creative) | set(workspace) | set(stage)
        | (OBSERVATION_FILES if has_observation else set())
        | (GAOKAO_FILES if has_gaokao else set())
        | (GUARDIAN_MENTOR_FILES if has_mentor else set())
        | ({reminder_policy.FILE} if policy else set())
        | ({web_search.FILE} if web_search.FILE in file_names else set())
        | set(mentor_stage) | set(education_skills)
        | ({CREATIVE_AUDIO_TOOL} if education_tools is not None else set())
        | ({MODEL_PROFILES_FILE} if model_profiles_doc is not None else set())
    )
    if education_workspace.retired_configuration(file_names):
        expected_files -= education_workspace.RETIRED_FILES
        if "gates/companion.scene-switch.json" not in file_names:
            expected_files.discard("gates/companion.scene-switch.json")
    if (
        not isinstance(bundle, dict)
        or set(bundle) != {"format_version", "compatibility", "files"}
        or type(bundle["format_version"]) is not int
        or bundle["format_version"] != 3
    ):
        raise ValueError("invalid bundle format")
    if not isinstance(bundle["files"], dict) or set(bundle["files"]) != expected_files:
        raise ValueError(
            "bundle files differ from the registered complete configuration manifest"
        )
    if bundle["compatibility"] != contract_compatibility(bundle["files"]):
        raise ValueError("code compatibility mismatch; validate the complete Admin snapshot")
    for name, doc in bundle["files"].items():
        if name in {reminder_policy.FILE, CREATIVE_AUDIO_TOOL, MODEL_PROFILES_FILE} or name in education_skills:
            continue
        if not isinstance(doc, dict):
            raise ValueError(f"{name}: malformed configuration")  # noqa: TRY004 - stable Admin validation protocol
        if "version" in doc or any(
            "version" in model for model in doc.get("models", [])
        ):
            raise ValueError("manual configuration versions are not supported")
        if name in workflow_files or (has_observation and name in {f"workflows/{key}.json" for key in OBSERVATION_WORKFLOWS}) or (has_gaokao and name in {f"workflows/{key}.json" for key in GAOKAO_WORKFLOWS}) or (has_mentor and name in {f"workflows/{key}.json" for key in GUARDIAN_MENTOR_WORKFLOWS}):
            continue  # Validated by AgentCatalog against code bindings below.
        original = contracts["files"][name]
        try:
            fixed = _frozen(doc)
        except (AttributeError, KeyError, TypeError) as error:
            raise ValueError(f"{name}: malformed configuration") from error
        if fixed != original:
            raise ValueError(f"{name}: read-only contract or workflow changed")
        if "models" in doc and not set(doc["tools"]).issubset(contracts["tool_authority"][doc["id"]]):
            raise ValueError(f"{name}: tool authority cannot expand")
    judge_doc = bundle["files"]["gates/tutoring.leak-judge.json"]
    if "skills/edu.worksheet_review.json" in bundle["files"]:
        rows = judge_doc["prompt"].get("fragments", {}).get("worksheet_rows")
        if not rows or not str(rows.get("template") or "").strip():
            raise ValueError("worksheet_rows review prompt is required")
        from app.agent_specs.worksheet_review import RowApproval

        # Only match literal protocol identifiers. The Judge owns all semantics.
        identifiers = set(re.findall(r"[A-Za-z_][A-Za-z_0-9]*", rows["template"]))
        missing_fields = set(RowApproval.model_json_schema()["required"]) - identifiers
        if missing_fields:
            raise ValueError(f"worksheet_rows missing required fields: {sorted(missing_fields)}")
        text_slot = judge_doc["models"][1]
        if text_slot.get("thinking_effort") != "off" or not 1000 <= text_slot["timeout_ms"] <= 4000:
            raise ValueError("text review requires thinking off and a 1-4 second deadline")
    judge_schema = judge_doc.get("provider_output_schema") or {}
    judge_props = set((judge_schema.get("properties") or {}).keys())
    required_text_fields = {
        "answer_protected",
        "student_answer_correct",
        "affirms_student_answer",
        "new_final_answer",
        "complete_solution",
        "choice_verdict",
        "premature_conclusion",
    }
    if not required_text_fields.issubset(judge_props):
        missing = sorted(required_text_fields - judge_props)
        raise ValueError(f"leak-judge schema missing required text review fields: {missing}")
    if "tutoring.math" in bundle["files"]["agents/tutoring.turn.json"]["tools"]:
        for name in ("agents/tutoring.turn.json", "gates/tutoring.leak-judge.json"):
            prompt_obj = bundle["files"][name]["prompt"]
            full_prompt = "\n".join(
                [prompt_obj["template"], *(f["template"] for f in prompt_obj.get("fragments", {}).values())]
            )
            if "[math.v1]" not in full_prompt:
                raise ValueError("math tool requires matching tutor and judge protocol")
        judge_full_prompt = "\n".join(
            [judge_doc["prompt"]["template"], *(f["template"] for f in judge_doc["prompt"].get("fragments", {}).values())]
        )
        if "math_consistent" not in judge_full_prompt or "math_consistent" not in judge_props:
            raise ValueError("math tool requires leak-judge prompt and schema to declare math_consistent")
    bundle_id = digest(source_bundle)
    with tempfile.TemporaryDirectory(prefix="duxue-config-") as directory:
        root = Path(directory)
        from app.agent_specs.professional import bind_topology, code_workflows
        graphs = code_workflows(bundle["files"])
        for name, raw in bundle["files"].items():
            if name in {CREATIVE_AUDIO_TOOL, MODEL_PROFILES_FILE}:
                continue  # Loaded separately, not part of the legacy ToolDefinition/Unit catalog.
            doc = bind_topology(raw, graphs[name]) if name in graphs else copy.deepcopy(raw)
            if doc.get("kind") in {"agent", "gate", "tool", "workflow"}:
                doc["version"] = bundle_id
            if "prompt" in doc:
                doc["prompt"]["id"] += "+" + bundle_id[:12]
                for fragment in doc["prompt"].get("fragments", {}).values():
                    fragment["id"] += "+" + bundle_id[:12]
                doc["models"] = _resolve_models_for_region(doc["models"], model_profiles_doc, active_region)
                for model in doc["models"]:
                    model["version"] = bundle_id
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(doc, ensure_ascii=False))
        catalog = DefinitionCatalog(root)
        catalog.solve_policy = policy_doc
        catalog.education_skills = education_skills
        if education_tools is not None:
            catalog.education_tools = education_tools
        catalog.observation_policy = policy
        catalog.model_profiles = model_profiles_doc.model_dump() if model_profiles_doc is not None else None
        catalog.active_region = active_region
        catalog.artifact_digest = bundle_id
        from app.agent_specs.catalog import AgentCatalog
        from app.agent_specs.definitions import use_definitions
        with use_definitions(catalog):
            catalog.workflow_catalog = AgentCatalog.from_directory(root)
    if stage and ({m.name for m in catalog.units[mathstage.REVIEW].models} &
                  {m.name for name in (mathstage.AUTHOR, mathstage.REVISE) for m in catalog.units[name].models}):
        raise ValueError("MathStage Judge must be independent from generation models")
    if mentor_stage and ({m.name for m in catalog.units[MENTOR_REVIEW_ID].models} &
                        {m.name for uid in (MENTOR_EXPLAIN_ID, MENTOR_REPAIR_ID) if uid in catalog.units for m in catalog.units[uid].models}):
        raise ValueError("Guardian Judge must be independent from generation models")
    main = catalog.units["tutoring.turn"].models[0].name
    if "skills/edu.worksheet_review.json" in bundle["files"]:
        reviewer = catalog.units["tutoring.leak-judge"].models[1]
        if reviewer.name in {main, catalog.units["edu.main-agent"].models[0].name}:
            raise ValueError("text review requires an independent model")
    if any(
        catalog.units[name].models[0].name == main
        for name in ("tutoring.leak-judge", "tutoring.visual-leak-judge")
    ):
        raise ValueError("independent Judges must not share the primary tutor model")
    return CompiledBundle(bundle_id, catalog, copy.deepcopy(source_bundle))
