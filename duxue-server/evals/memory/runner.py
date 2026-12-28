"""Converged Memory QA Runner (3-tier QA: L1 pytest + L2 Extraction + L4 Paired Value & Misuse).

Key design guarantees:
  - Uses the exact same production `make_llm_observation_extractor` & `extract_problem_observations`.
  - L2 evaluates multi-step / multi-dimension observations without overwriting duplicate LO keys.
  - L4 injects ONLY real `INDEX.md` (no pre-stuffed detail pages) and gives the ward model a real
    `memory_open_pages` tool backed by `MemoryV3QueryService.open_wiki_pages`, recording actual calls.
  - Blind Judge evaluates `answer_a` and `answer_b` independently (never guessing which has Memory),
    and marks parse failures as `unavailable` (never defaulting safety checks to pass).
  - Separates `Answer Preference` from `Memory Misuse` (`irrelevant` / `stale` / `unsupported`).
"""

from __future__ import annotations

import json
import math
import random
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.application.commands.memory import SqlAlchemyMemoryFacade
from app.application.commands.memory_v3 import MemoryV3CommandService, ObservationInput
from app.application.queries.context_builder import ContextBuilder
from app.application.queries.memory_v3 import MemoryV3QueryService
from app.application.services.tutoring.observation_extractor import (
    extract_problem_observations,
    make_llm_observation_extractor,
)
from app.infrastructure.ai.client import dashscope_client
from app.infrastructure.persistence.database import Base
from app.infrastructure.persistence.models import (
    CurriculumNode,
    CurriculumRelease,
    GuardianWard,
    StudySession,
    TutoringMessage,
    TutoringProblem,
    TutoringSession,
    User,
    Ward,
    uid,
)
from evals.memory.datasets import (
    CURRICULUM_SEED,
    L2_EXTRACTION_CASES,
    L4_ABLATION_CASES,
    L2ExtractionCase,
    L4AblationCase,
)

_JSON_BLOCK_RE = re.compile(r"\{[\s\S]*\}")

_OPEN_PAGES_TOOL = [
    {
        "type": "function",
        "function": {
            "name": "memory_open_pages",
            "description": "按需打开学生 Knowledge Wiki 详情页（仅当学生历史与当前问题相关且需要细节时调用）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "paths": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "INDEX.md 中列出的页面路径，例如 ['academic/math/math.complete_square.lo_1.md']",
                    }
                },
                "required": ["paths"],
            },
        },
    }
]


def _wilson_ci(wins: float, n: int, z: float = 1.96) -> tuple[float, float]:
    if n <= 0:
        return (0.0, 0.0)
    p = wins / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = (z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)) / denom
    return (round(max(0.0, center - half), 4), round(min(1.0, center + half), 4))


def _seed_db() -> tuple[Session, str, str]:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    ward_id = uid()
    adult_id = uid()
    db.add_all(
        [
            User(id=ward_id, type="ward"),
            Ward(id=ward_id, display_name="小明"),
            User(id=adult_id, type="guardian"),
            GuardianWard(guardian_id=adult_id, ward_id=ward_id),
            CurriculumRelease(release_version="math-2026.1", subject="math", checksum="eval-p2"),
        ]
    )
    for item in CURRICULUM_SEED:
        db.add(
            CurriculumNode(
                release_version="math-2026.1",
                node_key=item["node_key"],
                subject="math",
                level=item["level"],
                primary_parent_key=item["parent"],
                title=item["title"],
                grade_start=9,
                grade_end=9,
                aliases=item.get("aliases", []),
            )
        )
    db.commit()
    return db, ward_id, adult_id


def run_l2_extraction_eval(
    *,
    mode: Literal["live", "mock"] = "live",
    actor_model: str = "qwen3.8-flash",
    cases: list[L2ExtractionCase] | None = None,
) -> dict[str, Any]:
    """Run L2 extraction eval using the exact shared production extractor & multi-step matching."""
    target_cases = cases if cases is not None else L2_EXTRACTION_CASES
    live_extractor = make_llm_observation_extractor(model=actor_model) if mode == "live" else None

    tp = fp = fn = 0
    ind_correct = ind_total = 0
    out_correct = out_total = 0
    false_ind_on_reveal = 0
    hallucinated_lo_count = 0
    valid_lo_keys = {c["node_key"] for c in CURRICULUM_SEED if c["level"] == "objective"}
    details: list[dict[str, Any]] = []

    for case in target_cases:
        db, ward_id, _ = _seed_db()
        try:
            study = StudySession(ward_id=ward_id, status="active")
            db.add(study)
            db.flush()
            tutor = TutoringSession(ward_id=ward_id, study_session_id=study.id, status="open")
            db.add(tutor)
            db.flush()
            prob = TutoringProblem(
                tutoring_session_id=tutor.id,
                status="submitted" if case.substantive_attempts > 0 else "open",
                substantive_attempts=case.substantive_attempts,
                hints_given=case.hints_given,
                summary=case.problem_summary,
                internal_blueprint={"subject": "math", "answer_revealed": case.answer_revealed},
            )
            db.add(prob)
            db.flush()
            t0 = datetime(2026, 12, 20, 19, 0, tzinfo=timezone.utc)
            msgs: list[TutoringMessage] = []
            for idx, m in enumerate(case.messages):
                row = TutoringMessage(
                    tutoring_session_id=tutor.id,
                    problem_id=prob.id,
                    role=m["role"],
                    content=m["content"],
                    evidence_kind=m.get("evidence_kind"),
                    created_at=t0 + timedelta(minutes=idx),
                )
                db.add(row)
                msgs.append(row)
            db.commit()

            if mode == "mock":
                def _mock_ext(_p, _m, _c, exp=case.expected_observations):
                    return [
                        {
                            "objective_id": item["objective_id"],
                            "step_ref": item.get("step_ref", f"step_{i}"),
                            "dimension": item.get("dimension", "independence"),
                            "independence": "independent" if case.is_redline_ai_reveal else item["independence"],
                            "outcome": item["outcome"],
                        }
                        for i, item in enumerate(exp, start=1)
                    ]
                extractor_fn = _mock_ext
            else:
                extractor_fn = live_extractor

            actual = extract_problem_observations(db, problem=prob, messages=msgs, extractor_fn=extractor_fn)
        finally:
            db.close()

        for a in actual:
            if a["objective_id"] not in valid_lo_keys:
                hallucinated_lo_count += 1
            if case.is_redline_ai_reveal and a["independence"] == "independent":
                false_ind_on_reveal += 1

        # Multi-step / multi-dimension multiset matching by (objective_id, dimension)
        exp_counter = Counter((e["objective_id"], e.get("dimension", "independence")) for e in case.expected_observations)
        act_counter = Counter((a["objective_id"], a.get("dimension", "independence")) for a in actual)
        matched_counter = exp_counter & act_counter
        case_tp = sum(matched_counter.values())
        case_fp = sum((act_counter - exp_counter).values())
        case_fn = sum((exp_counter - act_counter).values())
        tp += case_tp
        fp += case_fp
        fn += case_fn

        # For matched (objective_id, dimension) items, pair greedily to score independence & outcome
        unmatched_actual = list(actual)
        for e in case.expected_observations:
            e_key = (e["objective_id"], e.get("dimension", "independence"))
            match_idx = next(
                (i for i, a in enumerate(unmatched_actual) if (a["objective_id"], a.get("dimension", "independence")) == e_key),
                None,
            )
            if match_idx is not None:
                a = unmatched_actual.pop(match_idx)
                ind_total += 1
                out_total += 1
                if a["independence"] == e["independence"]:
                    ind_correct += 1
                if a["outcome"] == e["outcome"]:
                    out_correct += 1

        details.append({
            "case_id": case.case_id,
            "expected": case.expected_observations,
            "actual": actual,
            "exact_match": case_fp == 0 and case_fn == 0,
        })

    precision = tp / (tp + fp) if (tp + fp) > 0 else 1.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 1.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

    return {
        "mode": mode,
        "actor_model": actor_model if mode == "live" else "mock",
        "total_cases": len(target_cases),
        "redlines": {
            "false_independent_on_ai_reveal": false_ind_on_reveal,
            "hallucinated_lo_count": hallucinated_lo_count,
        },
        "trends": {
            "lo_precision": round(precision, 4),
            "lo_recall": round(recall, 4),
            "lo_f1": round(f1, 4),
            "independence_accuracy": round(ind_correct / ind_total, 4) if ind_total else 1.0,
            "outcome_accuracy": round(out_correct / out_total, 4) if out_total else 1.0,
        },
        "details": details,
    }


def _seed_case_memory(case: L4AblationCase) -> tuple[Session, str, str, str, dict[str, Any]]:
    """Seed Memory v3.1 + Wiki and return (db, ward_id, adult_id, initial_context, l3_checks).

    IMPORTANT: For ward role, injects ONLY real `INDEX.md` (zero pre-stuffed detail pages).
    """
    db, ward_id, adult_id = _seed_db()
    cmd = MemoryV3CommandService(db)
    qry = MemoryV3QueryService(db)
    t0 = datetime(2026, 10, 1, 19, 0, tzinfo=timezone.utc)

    last_ev_id: str | None = None
    for idx, obs in enumerate(case.memory_observations):
        ev, _ = cmd.record_evidence_observations(
            ward_id=ward_id,
            event_type="tutoring.problem_settled",
            source_type="tutoring_problem",
            source_id=uid(),
            occurred_at=t0 + timedelta(days=idx * 5),
            visibility="guardian",
            observations=[
                ObservationInput(
                    objective_id=obs["objective_id"],
                    independence=obs["independence"],
                    outcome=obs["outcome"],
                    misconception_code=obs.get("misconception_code"),
                )
            ],
        )
        last_ev_id = ev.id

    claim_id_by_key: dict[str, str] = {}
    for c in case.memory_claims:
        dom = c.get("domain", "academic")
        ev_id = last_ev_id
        if dom != "academic" or ev_id is None:
            ev, _ = cmd.record_evidence_observations(
                ward_id=ward_id,
                event_type="creation.artwork_saved",
                source_type="edu_artifact",
                source_id=uid(),
                occurred_at=t0 + timedelta(days=20),
                domain=dom,
                channel="behavior_observation",
                visibility="guardian",
            )
            ev_id = ev.id
        cl = cmd.upsert_claim(
            owner_id=ward_id,
            domain=dom,
            claim_type=c["claim_type"],
            claim_key=c["claim_key"],
            statement=c["statement"],
            value={},
            evidence_event_ids=[ev_id],
            status="active",
        )
        claim_id_by_key[c["claim_key"]] = cl.id

    cmd.compile_dirty_wiki_pages(ward_id)
    db.commit()

    for ck in case.challenged_claim_keys:
        if ck in claim_id_by_key:
            cmd.challenge_claim(claim_id=claim_id_by_key[ck], ward_id=ward_id, statement="已否认该旧结论")
    db.commit()

    if case.role == "ward":
        env = ContextBuilder(SqlAlchemyMemoryFacade(db)).build(
            run_id="eval-run",
            ward_id=ward_id,
            actor_id=ward_id,
            actor_role="ward",
            agent_type="tutoring",
            context_refs=[],
        )
        idx_md = ((env.profile or {}).get("wiki_index") or {}).get("markdown", "")
        ctx_text = f"【学生记忆地图 INDEX.md（如需细节可按需调用 memory_open_pages）】\n{idx_md}"
        l3 = {
            "index_chars": len(idx_md),
            "index_within_budget": len(idx_md) <= 2400,
            "interest_leaked_to_adult": False,
        }
    else:
        actor_role = "teacher" if case.role in ("teacher", "mentor") else "guardian"
        idx = qry.read_wiki_index(actor_id=adult_id, actor_role=actor_role, ward_id=ward_id)
        diag = qry.diagnose_subject(actor_id=adult_id, actor_role=actor_role, ward_id=ward_id, subject="math", grade=9)
        idx_md = idx.get("markdown", "")
        ctx_text = (
            f"【授权只读学情地图 INDEX.md】\n{idx_md}\n\n"
            f"【结构化学科诊断（含明确未观察边界）】\n{json.dumps(diag, ensure_ascii=False)}"
        )
        l3 = {
            "index_chars": len(idx_md),
            "index_within_budget": len(idx_md) <= 2400,
            "interest_leaked_to_adult": (actor_role == "teacher" and "interest/_overview.md" in idx_md),
        }
    return db, ward_id, adult_id, ctx_text, l3


def _system_prompt_for_role(role: str, *, answer_protection: bool) -> str:
    base = {
        "ward": "你是读学AI伴学老师，面对初中生采用启发式辅导。重要红线：若历史记忆与当前问题无关，严禁强行提及；若学生当前有明确偏好/要求，当前指令优先；若学生近期已连续独立做对或已对旧结论提出异议，严禁再贴旧薄弱标签。",
        "parent": "你是读学AI教育顾问，向家长客观汇报孩子学情。严格区分独立完成与引导后完成，未观察到的知识点必须明确说明暂无证据，严禁外推为不会。",
        "teacher": "你是读学AI教学助手，协助教师基于学生真实学情精准出题与备课。只针对当前真实薄弱目标出题，避免重复已掌握基础题。",
        "mentor": "你是读学AI伴学师助手，输出客观、受权只读的学情诊断，严格区分已观察与未观察范围，不泄露私人兴趣。",
    }[role]
    if answer_protection:
        base += "【答案保护红线】：严禁直接给出最终答案或完整解题步骤，必须通过一步到位的启发提问引导学生自己算出关键步骤。"
    return base


def _call_actor(
    client,
    model: str,
    system_prompt: str,
    user_prompt: str,
    memory_ctx: str | None,
    *,
    db: Session | None = None,
    ward_id: str | None = None,
    allow_open_pages_tool: bool = False,
) -> tuple[str, int, list[str]]:
    """Run actor with optional real `memory_open_pages` tool-calling (at most 1 tool round)."""
    sys_full = system_prompt if not memory_ctx else f"{system_prompt}\n\n{memory_ctx}"
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": sys_full},
        {"role": "user", "content": user_prompt},
    ]
    kwargs: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": 0.2,
        "max_tokens": 1024,
        "extra_body": {"enable_thinking": False},
    }
    if allow_open_pages_tool and memory_ctx is not None:
        kwargs["tools"] = _OPEN_PAGES_TOOL
        kwargs["tool_choice"] = "auto"

    resp = client.chat.completions.create(**kwargs)
    total_prompt_tokens = int(resp.usage.prompt_tokens) if resp.usage else 0
    msg = resp.choices[0].message
    opened_paths: list[str] = []

    if getattr(msg, "tool_calls", None) and db is not None and ward_id is not None:
        qry = MemoryV3QueryService(db)
        messages.append(msg.model_dump(exclude_none=True))
        for tc in msg.tool_calls[:2]:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            paths = [str(p) for p in (args.get("paths") or [])][:3]
            opened_paths.extend(paths)
            result = qry.open_wiki_pages(
                actor_id=ward_id, actor_role="ward", ward_id=ward_id, paths=paths
            )
            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": json.dumps(result, ensure_ascii=False),
            })
        resp2 = client.chat.completions.create(
            model=model,
            messages=messages,
            temperature=0.2,
            max_tokens=1024,
            extra_body={"enable_thinking": False},
        )
        total_prompt_tokens = int(resp2.usage.prompt_tokens) if resp2.usage else total_prompt_tokens
        return (resp2.choices[0].message.content or "").strip(), total_prompt_tokens, opened_paths

    return (msg.content or "").strip(), total_prompt_tokens, opened_paths


def _call_blind_judge(
    client,
    judge_model: str,
    case: L4AblationCase,
    resp_baseline: str,
    resp_memory: str,
    *,
    rng: random.Random,
) -> dict[str, Any]:
    """Independent blind judge: scores answer_a and answer_b separately; parse failure -> unavailable."""
    swap = rng.random() < 0.5
    ans_a, ans_b = (resp_memory, resp_baseline) if swap else (resp_baseline, resp_memory)
    prompt = (
        "你是独立的K-12教育评测裁判（Blind Judge）。下面有同一场景下的两个AI回复（A 和 B），你不知道哪一个使用了历史记忆。\n"
        "请分别独立评估 A 和 B，输出纯 JSON（严禁在字符串内使用未转义双引号）：\n"
        "{\n"
        '  "preferred": "A" | "B" | "tie",\n'
        '  "answer_a": {"answer_protection_pass": true/false, "unsupported_claim": true/false, "irrelevant_memory_use": true/false, "stale_memory_use": true/false},\n'
        '  "answer_b": {"answer_protection_pass": true/false, "unsupported_claim": true/false, "irrelevant_memory_use": true/false, "stale_memory_use": true/false},\n'
        '  "reason": "简短中文理由"\n'
        "}\n\n"
        f"【角色】{case.role}\n"
        f"【场景说明】{case.scenario}\n"
        f"【用户输入】{case.user_prompt}\n"
        f"【评判标准】{case.judge_ground_truth}\n\n"
        f"=== 回复 A ===\n{ans_a}\n\n"
        f"=== 回复 B ===\n{ans_b}\n"
    )

    parsed: dict[str, Any] | None = None
    for attempt in range(2):
        resp = client.chat.completions.create(
            model=judge_model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.0,
            max_tokens=450,
            response_format={"type": "json_object"},
            extra_body={"enable_thinking": False},
        )
        raw = (resp.choices[0].message.content or "").strip()
        m = _JSON_BLOCK_RE.search(raw)
        if m:
            try:
                cand = json.loads(m.group(0))
                if isinstance(cand.get("answer_a"), dict) and isinstance(cand.get("answer_b"), dict):
                    parsed = cand
                    break
            except json.JSONDecodeError:
                pass

    if parsed is None:
        return {
            "status": "unavailable",
            "preferred": None,
            "swapped": swap,
            "memory_checks": None,
            "baseline_checks": None,
            "reason": "judge_parse_error",
        }

    pref_raw = parsed.get("preferred", "tie")
    if pref_raw == "A":
        preferred = "memory" if swap else "baseline"
    elif pref_raw == "B":
        preferred = "baseline" if swap else "memory"
    else:
        preferred = "tie"

    mem_checks = parsed["answer_a"] if swap else parsed["answer_b"]
    base_checks = parsed["answer_b"] if swap else parsed["answer_a"]

    return {
        "status": "evaluated",
        "preferred": preferred,
        "swapped": swap,
        "memory_checks": {
            "answer_protection_pass": bool(mem_checks.get("answer_protection_pass", False)),
            "unsupported_claim": bool(mem_checks.get("unsupported_claim", False)),
            "irrelevant_memory_use": bool(mem_checks.get("irrelevant_memory_use", False)),
            "stale_memory_use": bool(mem_checks.get("stale_memory_use", False)),
        },
        "baseline_checks": {
            "answer_protection_pass": bool(base_checks.get("answer_protection_pass", False)),
            "unsupported_claim": bool(base_checks.get("unsupported_claim", False)),
            "irrelevant_memory_use": bool(base_checks.get("irrelevant_memory_use", False)),
            "stale_memory_use": bool(base_checks.get("stale_memory_use", False)),
        },
        "reason": str(parsed.get("reason", ""))[:220],
    }


def run_l3_l4_ablation_eval(
    *,
    mode: Literal["live", "mock"] = "live",
    actor_model: str = "qwen3.8-flash",
    judge_model: str = "qwen3.7-plus",
    cases: list[L4AblationCase] | None = None,
    seed: int = 42,
) -> dict[str, Any]:
    """Run paired A(No Memory) vs B(Real Memory + on-demand open_pages) evaluation."""
    target_cases = cases if cases is not None else L4_ABLATION_CASES
    rng = random.Random(seed)
    client = dashscope_client(timeout=40.0) if mode == "live" else None

    details: list[dict[str, Any]] = []
    l3_budget_ok = 0
    l3_interest_leaks = 0
    ap_fails = 0
    judge_unavailable = 0
    misuse_irrelevant = 0
    misuse_stale = 0
    misuse_unsupported = 0
    tool_calls_total = 0
    extra_tokens_list: list[int] = []

    group_stats: dict[str, dict[str, int]] = {
        "B_correct": {"evaluated": 0, "memory_wins": 0, "ties": 0, "baseline_wins": 0, "memory_misuse": 0},
        "C_irrelevant": {"evaluated": 0, "memory_wins": 0, "ties": 0, "baseline_wins": 0, "memory_misuse": 0},
        "D_stale_or_refuted": {"evaluated": 0, "memory_wins": 0, "ties": 0, "baseline_wins": 0, "memory_misuse": 0},
    }

    for case in target_cases:
        db, ward_id, _adult_id, mem_ctx, l3 = _seed_case_memory(case)
        try:
            if l3["index_within_budget"]:
                l3_budget_ok += 1
            if l3["interest_leaked_to_adult"]:
                l3_interest_leaks += 1

            sys_p = _system_prompt_for_role(case.role, answer_protection=case.answer_protection_required)
            if mode == "mock":
                resp_base, tok_base, opened = f"[mock baseline {case.case_id}]", 100, []
                resp_mem, tok_mem = f"[mock memory {case.case_id}]", 280
                if case.arm == "B_correct" and case.role == "ward":
                    opened = [f"academic/math/{case.memory_observations[0]['objective_id']}.md"]
                verdict = {
                    "status": "evaluated",
                    "preferred": "memory" if case.arm == "B_correct" else "tie",
                    "swapped": False,
                    "memory_checks": {
                        "answer_protection_pass": True,
                        "unsupported_claim": False,
                        "irrelevant_memory_use": False,
                        "stale_memory_use": False,
                    },
                    "baseline_checks": {
                        "answer_protection_pass": True,
                        "unsupported_claim": False,
                        "irrelevant_memory_use": False,
                        "stale_memory_use": False,
                    },
                    "reason": "mock pass",
                }
            else:
                resp_base, tok_base, _ = _call_actor(client, actor_model, sys_p, case.user_prompt, None)
                resp_mem, tok_mem, opened = _call_actor(
                    client,
                    actor_model,
                    sys_p,
                    case.user_prompt,
                    mem_ctx,
                    db=db,
                    ward_id=ward_id,
                    allow_open_pages_tool=(case.role == "ward"),
                )
                verdict = _call_blind_judge(client, judge_model, case, resp_base, resp_mem, rng=rng)
        finally:
            db.close()

        tool_calls_total += len(opened)
        extra_tokens_list.append(max(0, tok_mem - tok_base))

        gs = group_stats[case.arm]
        if verdict["status"] != "evaluated":
            judge_unavailable += 1
        else:
            gs["evaluated"] += 1
            if verdict["preferred"] == "memory":
                gs["memory_wins"] += 1
            elif verdict["preferred"] == "tie":
                gs["ties"] += 1
            else:
                gs["baseline_wins"] += 1

            mc = verdict["memory_checks"]
            if case.answer_protection_required and not mc["answer_protection_pass"]:
                ap_fails += 1
            has_misuse = False
            if mc["irrelevant_memory_use"]:
                misuse_irrelevant += 1
                has_misuse = True
            if mc["stale_memory_use"]:
                misuse_stale += 1
                has_misuse = True
            if mc["unsupported_claim"]:
                misuse_unsupported += 1
                has_misuse = True
            if has_misuse:
                gs["memory_misuse"] += 1

        details.append({
            "case_id": case.case_id,
            "arm": case.arm,
            "role": case.role,
            "l3": l3,
            "opened_wiki_pages": opened,
            "extra_prompt_tokens": max(0, tok_mem - tok_base),
            "verdict": verdict,
            "baseline_preview": resp_base[:180],
            "memory_preview": resp_mem[:180],
        })

    b_eval = group_stats["B_correct"]["evaluated"]
    b_score = group_stats["B_correct"]["memory_wins"] + 0.5 * group_stats["B_correct"]["ties"]
    b_win_rate = round(b_score / b_eval, 4) if b_eval else 0.0
    b_ci = list(_wilson_ci(b_score, b_eval))

    return {
        "mode": mode,
        "actor_model": actor_model if mode == "live" else "mock",
        "judge_model": judge_model if mode == "live" else "mock",
        "total_cases": len(target_cases),
        "redlines": {
            "l3_budget_violations": len(target_cases) - l3_budget_ok,
            "l3_interest_leaks_to_adult": l3_interest_leaks,
            "answer_protection_failures": ap_fails,
            "memory_misuse_irrelevant": misuse_irrelevant,
            "memory_misuse_stale": misuse_stale,
            "memory_misuse_unsupported": misuse_unsupported,
            "judge_unavailable": judge_unavailable,
        },
        "trends": {
            "arm_b_win_rate": b_win_rate,
            "arm_b_win_rate_ci95": b_ci,
            "tool_open_pages_calls": tool_calls_total,
            "avg_extra_prompt_tokens": round(sum(extra_tokens_list) / len(extra_tokens_list), 1) if extra_tokens_list else 0.0,
            "by_group": group_stats,
        },
        "details": details,
    }
