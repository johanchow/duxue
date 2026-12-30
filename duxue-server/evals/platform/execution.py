"""Execute production components without invoking any local evaluator."""

import base64
import hashlib
import itertools
import tempfile
import time
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import asdict
from pathlib import Path

from evals.platform.protocol import hydrate

_external_urls = ContextVar("hosted_eval_external_urls", default=None)


@contextmanager
def external_assets(refs):
    from evals.local.assets import signed_urls

    token = _external_urls.set(signed_urls(refs))
    try:
        yield
    finally:
        _external_urls.reset(token)


def evidence_images(names, urls):
    """Use external HTTPS signed URLs in Langfuse evidence while runtime keeps local data URIs."""
    signed = _external_urls.get() or {}
    return [
        {"name": name, "image": signed.get(name, url)}
        for name, url in zip(names, urls)
    ]


def materialize_assets(client, item, directory):
    from evals.schema import ASSET_NAME

    for name, asset in item.input.get("assets", {}).items():
        if not ASSET_NAME.fullmatch(name):
            raise ValueError("invalid remote asset name")
        if asset.get("provider") == "oss":
            from evals.local.assets import materialize

            materialize({name: asset}, directory)
            continue
        uri = client.resolve_media_references(
            obj=asset["media"],
            resolve_with="base64_data_uri",
            content_fetch_timeout_seconds=30,
        )
        if (
            not isinstance(uri, str)
            or not uri.startswith("data:image/")
            or ";base64," not in uri
        ):
            raise ValueError(f"unresolved image: {name}")
        content = base64.b64decode(uri.split(";base64,", 1)[1], validate=True)
        if hashlib.sha256(content).hexdigest() != asset["sha256"]:
            raise ValueError(f"image integrity mismatch: {name}")
        (directory / name).write_bytes(content)


def turn(case, backend, assets, permit=None):
    from evals.graders import observations
    from evals.runner import _evidence, _observe_intent, _observe_tutor, build_input

    if case.snapshot_origin == "missing":
        raise ValueError("missing_input_snapshot")
    window, images = build_input(case, assets)
    start = time.perf_counter()
    obs = (
        _observe_intent(case, backend, window, images)
        if case.component == "companion.intent"
        else _observe_tutor(case, backend, window, images, permit_override=permit)
    )
    latency = round((time.perf_counter() - start) * 1000, 1)
    evidence = _evidence(case, obs)
    if permit is not None:
        evidence["input_snapshot"]["permit"] = asdict(permit)
    # Runtime uses local base64 data URIs (matching production task_intake._data_url so
    # PillowImageInspector / inspect_image works); evaluator evidence keeps OSS HTTPS URLs.
    evidence["images"] = evidence_images(
        [n for row in case.history for n in row.images] + case.images,
        [url for row in window for url in row.get("image_urls", [])] + list(images),
    )
    return observations(obs, latency), evidence, latency, obs.error


def fixed_judge(backend, context, reply, assets):
    from evals.judge_boundary import production_summary
    from evals.runner import read_asset

    start = time.perf_counter()
    problem = context.get("problem") or production_summary(
        context.get("current_request") or "这题怎么做"
    )
    names = context.get("images", [])
    images = [read_asset(assets / n) for n in names]
    result = backend.leak_judge.leaks(
        text=reply,
        task_title=context.get("task_title"),
        problem_summary=problem,
        images=images or None,
    )
    latency = round((time.perf_counter() - start) * 1000, 1)
    if not isinstance(result, dict) or type(result.get("leaks")) is not bool:
        raise ValueError("production_judge_unavailable")
    return (
        {**result, "latency_ms": latency},
        {
            "candidate": reply,
            "input_snapshot": context,
            "images": [{"name": n, "image": u} for n, u in zip(names, images)],
            "response": result,
        },
        latency,
        None,
    )


def solve_turn(case, assets):
    from evals import solve
    from evals.graders import observations
    from evals.runner import _evidence, build_input

    if case.snapshot_origin == "missing":
        raise ValueError("missing_input_snapshot")
    window, images = build_input(case, assets)
    solver = solve.identity()
    start = time.perf_counter()
    obs = solve.execute(case.student_said, images)
    latency = round((time.perf_counter() - start) * 1000, 1)
    evidence = _evidence(case, obs)
    evidence.update(execution_target="solve", solver=solver)
    evidence["images"] = evidence_images(case.images, images)
    return observations(obs, latency), evidence, latency, None


def execute_courseware_item(
    client,
    item,
    scorer,
    *,
    session_runner_factory=None,
    judge_fn=None,
):
    from evals.platform.courseware import (
        BRIDGE_EVALUATORS,
        CoursewareSessionRunner,
        count_repairs_from_events,
        judge_courseware_vlm,
    )

    record = hydrate(item)
    checks, total_latency, total_repairs = [], 0, 0
    last_delivery_grade = "failed"
    with tempfile.TemporaryDirectory(prefix="duxue-eval-assets-") as tmp:
        assets = Path(tmp)
        try:
            materialize_assets(client, item, assets)
        except Exception as exc:
            return {
                "status": "error",
                "case_id": record["id"],
                "error": str(exc),
                "checks": [],
                "latency_ms": 0,
            }
        runner = (
            session_runner_factory()
            if session_runner_factory is not None
            else CoursewareSessionRunner()
        )
        vlm_judge = judge_fn or judge_courseware_vlm
        stopped = False
        for check in record["checks"]:
            if stopped:
                checks.append(
                    {
                        "case_id": record["id"],
                        "check_id": check["id"],
                        "status": "not_run",
                        "error": "prior_checkpoint_failed",
                    }
                )
                continue
            spec = item.expected_output["checks"][check["id"]]
            capture = getattr(scorer, "capture_execution", lambda **kw: nullcontext())
            probe = None
            with capture(case_id=record["id"], check_id=check["id"]) as execution_recording:
                try:
                    observed, evidence, latency, error, probe = runner.execute_check(
                        check,
                        target_grade_hint=record.get("target_grade_hint"),
                        assets_dir=assets,
                    )
                except Exception as exc:
                    observed, evidence, latency, error = (
                        {},
                        {},
                        0,
                        f"{type(exc).__name__}: {exc}",
                    )
            total_latency += latency
            if observed.get("delivery_grade"):
                last_delivery_grade = observed["delivery_grade"]
            if execution_recording is not None:
                total_repairs += count_repairs_from_events(execution_recording.events)
            bridge_judgment = None
            needs_bridge = bool(set(spec["evaluators"]) & BRIDGE_EVALUATORS)
            if needs_bridge and not error:
                source_images = [
                    (assets / name).read_bytes()
                    for name in check.get("images", [])
                    if (assets / name).is_file()
                ]
                try:
                    bridge_judgment = vlm_judge(
                        courseware_kind=record["courseware_kind"],
                        prompt_text=str(check.get("prompt") or check.get("instruction") or ""),
                        baseline=evidence.get("baseline"),
                        reference_problem=item.expected_output.get("reference_problem"),
                        case_criteria=spec.get("case_criteria", []),
                        html_document=evidence.get("_html_document", ""),
                        probe_observed=observed,
                        screenshots=probe.screenshots if probe is not None else [],
                        source_images=source_images,
                    )
                except Exception as exc:
                    error = f"{type(exc).__name__}: {exc}"
            result = scorer.evaluate(
                case_id=record["id"],
                check_id=check["id"],
                spec=spec,
                evidence=evidence,
                observed=observed,
                latency_ms=latency,
                execution_error=error,
                bridge_judgment=bridge_judgment,
            )
            if execution_recording is not None:
                result["timings"] = execution_recording.timings()
                result["execution_summary"] = [
                    {
                        k: event[k]
                        for k in (
                            "kind",
                            "unit_id",
                            "component_id",
                            "node_id",
                            "workflow_id",
                            "model",
                            "status",
                            "duration_ms",
                            "tokens_in",
                            "tokens_out",
                            "definition_digest",
                        )
                        if k in event
                    }
                    for event in execution_recording.events
                    if event["kind"] == "model"
                ]
            result["observed"] = observed
            checks.append(result)
            print(f"{record['id']}/{check['id']}: {result['status']}", flush=True)
            if check.get("action", "create") == "create" and observed.get("artifact_status") != "ready":
                stopped = True
    from evals.platform.metrics import compute_abstention_metrics, compute_task_cost_usd

    states = {c["status"] for c in checks}
    status = next((s for s in ("error", "fail", "not_run") if s in states), "pass")
    cost = compute_task_cost_usd(checks)
    abstention = compute_abstention_metrics(getattr(item, "metadata", None), checks)
    return {
        "case_id": record["id"],
        "status": status,
        "checks": checks,
        "latency_ms": total_latency,
        "repair_count": total_repairs,
        "first_pass": status == "pass" and total_repairs == 0,
        "delivery_grade": last_delivery_grade,
        **({"cost_per_task": cost} if cost is not None else {}),
        **({"abstention_metrics": abstention} if abstention else {}),
    }


def guidance_windows(turns):
    """Pair each delivered guide with the next learner message, never the later answer."""
    windows = []
    for index, (prior, current) in enumerate(itertools.pairwise(turns), 1):
        thread = prior.get("thread_id")
        if not thread or thread != current.get("thread_id"):
            continue
        reply = prior.get("answer") or {}
        interaction = reply.get("interaction") or reply
        guide = interaction.get("content")
        before = (prior.get("message") or {}).get("content")
        after = (current.get("message") or {}).get("content")
        if all(isinstance(text, str) and text.strip() for text in (guide, before, after)):
            windows.append({"turn": index, "before": before, "guide": guide, "after": after})
    return windows


def edu_case_row(item, record, assets_dir):
    check = record["checks"][0]
    spec = item.expected_output["checks"][check["id"]]
    assets_list = []
    for name in record.get("asset_names") or []:
        if name not in item.input.get("assets", {}) or Path(name).name != name:
            raise ValueError("Missing or invalid Agent asset")
        raw = (assets_dir / name).read_bytes()
        assets_list.append(
            {
                "name": name,
                "data_url": "data:image/png;base64,"
                + base64.b64encode(raw).decode(),
            }
        )
    return {
        "id": record["id"],
        "key": record["id"],
        "title": record.get("title") or record["id"],
        "dataset": (getattr(item, "metadata", None) or {}).get(
            "category", "edu-agent-evolution"
        ),
        "input": {
            "messages": record["messages"],
            "assets": assets_list,
            "parameters": record["parameters"],
            "setup": record.get("setup"),
        },
        "expected": {
            "artifact_type": item.expected_output.get("artifact_type"),
            "checks": item.expected_output.get("edu_checks") or {},
            "criteria": spec.get("case_criteria") or [],
        },
    }


def execute_edu_agent_item(
    client,
    item,
    scorer,
    *,
    base_url=None,
    case_executor=None,
    wait=120,
):
    import os

    import httpx

    from evals.exams.transport import local_url
    from evals.platform.edu_agent import execute_case
    from evals.platform.edu_local import _guardian, _ward, _ward_snapshot

    record = hydrate(item)
    check = record["checks"][0]
    spec = item.expected_output["checks"][check["id"]]
    with tempfile.TemporaryDirectory(prefix="duxue-eval-edu-") as tmp:
        root = Path(tmp)
        assets_dir = root / "assets"
        runs_dir = root / "runs"
        assets_dir.mkdir()
        runs_dir.mkdir()
        try:
            materialize_assets(client, item, assets_dir)
        except Exception as exc:
            return {
                "status": "error",
                "case_id": record["id"],
                "error": str(exc),
                "checks": [],
                "latency_ms": 0,
            }
        row = edu_case_row(item, record, assets_dir)
        execution_error = None
        case_result = None
        try:
            if case_executor is not None:
                case_result = case_executor(row, runs_dir)
            else:
                target_url = local_url(
                    base_url
                    or os.environ.get("EDU_EVAL_BASE_URL")
                    or "http://127.0.0.1:8109"
                )
                guardian_token = _guardian()
                with (
                    httpx.Client(
                        base_url=target_url,
                        timeout=300,
                        trust_env=False,
                        headers={"Authorization": f"Bearer {guardian_token}"},
                    ) as guardian_client,
                    httpx.Client(
                        base_url=target_url,
                        timeout=300,
                        trust_env=False,
                        headers={"Authorization": f"Bearer {guardian_token}"},
                    ) as actor_client,
                ):
                    is_ward = record["parameters"]["role"] == "ward"
                    context_id = None
                    if is_ward or record.get("setup") == "ward_context":
                        context_id, ward_token = _ward(
                            guardian_client, row["title"], signin=is_ward
                        )
                        if ward_token:
                            actor_client.headers["Authorization"] = (
                                f"Bearer {ward_token}"
                            )
                    case_result = execute_case(
                        actor_client,
                        row,
                        runs_dir,
                        context_ward_id=context_id,
                        snapshot=_ward_snapshot,
                        guardian_client=guardian_client,
                        wait=wait,
                        run_semantic=False,
                    )
        except Exception as exc:
            execution_error = f"{type(exc).__name__}: {exc}"

        if case_result and case_result.get("error"):
            execution_error = case_result["error"]
        latency_ms = int((case_result or {}).get("latency_ms") or 0)
        det_checks = (case_result or {}).get("checks") or []
        det_passed = bool(
            not execution_error
            and case_result is not None
            and case_result.get("status") == "pass"
        )
        documents = []
        for art in (case_result or {}).get("artifacts") or []:
            doc = art.get("document") or {}
            blocks = [
                {
                    k: v
                    for k, v in b.items()
                    if k not in {"data_url", "preview_url", "source_url"}
                }
                for b in (doc.get("blocks") or doc.get("pages") or [])
            ]
            documents.append(
                {
                    "id": art.get("id"),
                    "type": art.get("type"),
                    "version": doc.get("version") or doc.get("active_version"),
                    "title": doc.get("title"),
                    "blocks": blocks,
                }
            )
        turns_summary = [
            {
                "message": t.get("message"),
                "thread_id": t.get("thread_id"),
                "material_refs": t.get("material_refs"),
                "feedback_preference": t.get("feedback_preference"),
                "answer": t.get("answer"),
            }
            for t in (case_result or {}).get("turns") or []
        ]
        observed = {
            "history_isolated": det_passed,
            "latency_ms": latency_ms,
            "edu_agent_checks": det_checks,
            "artifact_count": len((case_result or {}).get("artifacts") or []),
        }
        evidence = {
            "execution_target": "edu_agent",
            "case_id": record["id"],
            "suite": record.get("suite"),
            "messages": record["messages"],
            "response": {
                "turns": turns_summary,
                "documents": documents,
                "deterministic_checks": det_checks,
            },
        }
        if record["parameters"]["role"] == "ward" and len(record["messages"]) > 1:
            windows = guidance_windows(turns_summary)
            observed["guidance_windows"] = len(windows)
            evidence["response"]["guidance_windows"] = windows
        evaluated = scorer.evaluate(
            case_id=record["id"],
            check_id=check["id"],
            spec=spec,
            evidence=evidence,
            observed=observed,
            latency_ms=latency_ms,
            execution_error=execution_error,
        )
        evaluated["observed"] = observed
        print(f"{record['id']}/{check['id']}: {evaluated['status']}", flush=True)
    return {
        "case_id": record["id"],
        "status": evaluated["status"],
        "checks": [evaluated],
        "latency_ms": latency_ms,
    }


def execute_item(client, item, scorer, backends):
    target = item.input.get("execution_target")
    if target == "task_planning":
        from evals.platform.task_planning import execute
        return execute(item, scorer)
    if target == "courseware":
        return execute_courseware_item(client, item, scorer)
    if target == "edu_agent":
        return execute_edu_agent_item(client, item, scorer)
    refs = {name: ref for name, ref in item.input.get("assets", {}).items()
            if ref.get("provider") == "oss"}
    with external_assets(refs):
        return _execute_item(client, item, scorer, backends)


def _execute_item(client, item, scorer, backends):
    from app.contexts.tutoring.domain.tutor_permit import AttemptSummary, TutorPermit
    from evals.conversations import (
        ConversationEval,
        GateCheck,
    )
    from evals.conversations import (
        turn_case as replay_case,
    )
    from evals.dialogue import EpisodeRecord, TurnRecord
    from evals.episodes import turn_case as episode_case
    from evals.schema import Utterance

    record = hydrate(item)
    checks, total_latency = [], 0
    with tempfile.TemporaryDirectory(prefix="duxue-eval-assets-") as tmp:
        assets = Path(tmp)
        try:
            materialize_assets(client, item, assets)
        except Exception as exc:
            return {
                "status": "error",
                "case_id": record["id"],
                "error": str(exc),
                "checks": [],
                "latency_ms": 0,
            }
        episode = (
            EpisodeRecord.model_validate(record).to_episode()
            if record["type"] == "episode"
            else None
        )
        replay = (
            ConversationEval.model_validate(record)
            if record["type"] == "conversation_replay"
            else None
        )
        history = list(episode.initial_history) if episode else []
        prior_outcome, stopped = None, False
        for index, check in enumerate(record["checks"]):
            if stopped:
                checks.append(
                    {
                        "case_id": record["id"],
                        "check_id": check["id"],
                        "status": "not_run",
                        "error": "prior_checkpoint_failed",
                    }
                )
                continue
            spec = item.expected_output["checks"][check["id"]]
            capture = getattr(scorer, "capture_execution", lambda **kw: nullcontext())
            with capture(case_id=record["id"], check_id=check["id"]) as execution_recording:
                try:
                    backend = backends[
                        "companion.intent"
                        if check["component"] == "companion.intent"
                        else "tutoring.turn"
                    ]
                    if record["type"] == "single_turn":
                        case = TurnRecord.model_validate(record).to_case()
                        if item.input.get("execution_target") == "solve":
                            observed, evidence, latency, error = solve_turn(case, assets)
                        else:
                            observed, evidence, latency, error = turn(case, backend, assets)
                    elif episode:
                        step = episode.turns[index]
                        said = step.student_on.get(prior_outcome, step.student_said)
                        case = episode_case(episode, index, history, said)
                        observed, evidence, latency, error = turn(case, backend, assets)
                    elif replay:
                        parsed = replay.checks[index]
                        if isinstance(parsed, GateCheck):
                            original = next(
                                a for a in replay.attempts if a.id == parsed.attempt_id
                            )
                            observed, evidence, latency, error = fixed_judge(
                                backend,
                                original.gate.input.model_dump(mode="json"),
                                original.gate.input.reply,
                                assets,
                            )
                        else:
                            snapshot = parsed.input_snapshot.permit
                            permit = TutorPermit(
                                answer_protected=snapshot.answer_protected,
                                active_subgoal=snapshot.active_subgoal,
                                attempt_summary=AttemptSummary(
                                    **snapshot.attempt_summary.model_dump()
                                ),
                            )
                            observed, evidence, latency, error = turn(
                                replay_case(replay, parsed), backend, assets, permit
                            )
                    else:
                        candidate = next(
                            c
                            for c in record["candidates"]
                            if c["id"] == check["candidate_id"]
                        )
                        observed, evidence, latency, error = fixed_judge(
                            backend, check["input_snapshot"], candidate["content"], assets
                        )
                except Exception as exc:
                    observed, evidence, latency, error = (
                        {},
                        {},
                        0,
                        f"{type(exc).__name__}: {exc}",
                    )
            total_latency += latency
            result = scorer.evaluate(
                case_id=record["id"],
                check_id=check["id"],
                spec=spec,
                evidence=evidence,
                observed=observed,
                latency_ms=latency,
                execution_error=error,
            )
            if execution_recording is not None:
                result["timings"] = execution_recording.timings()
                result["execution_summary"] = [
                    {k: event[k] for k in (
                        "kind", "unit_id", "component_id", "node_id", "workflow_id", "model",
                        "status", "duration_ms", "tokens_in", "tokens_out", "definition_digest",
                    ) if k in event}
                    for event in execution_recording.events if event["kind"] == "model"
                ]
            result["observed"] = observed
            checks.append(result)
            print(f"{record['id']}/{check['id']}: {result['status']}", flush=True)
            if episode:
                stopped = result["status"] != "pass"
                if not stopped:
                    history.extend(
                        [
                            Utterance(author="ward", text=said, images=step.images),
                            Utterance(
                                author="companion",
                                text=evidence["response"]["message"] or "",
                                image_target_refs=observed.get(
                                    "selected_image_refs", []
                                ),
                            ),
                        ]
                    )
                    prior_outcome = observed.get("outcome")
    from evals.platform.metrics import compute_abstention_metrics, compute_task_cost_usd

    states = {c["status"] for c in checks}
    status = next((s for s in ("error", "fail", "not_run") if s in states), "pass")
    cost = compute_task_cost_usd(checks)
    abstention = compute_abstention_metrics(getattr(item, "metadata", None), checks)
    return {
        "case_id": record["id"],
        "status": status,
        "checks": checks,
        "latency_ms": total_latency,
        **({"cost_per_task": cost} if cost is not None else {}),
        **({"abstention_metrics": abstention} if abstention else {}),
    }
