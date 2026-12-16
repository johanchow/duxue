"""Local approval batch for the unified Agent and the four EduArtifact workspaces."""

from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import httpx

from evals.exams.transport import local_url
from evals.platform.edu_agent import execute_case, request
from evals.platform.edu_cases import built_in_cases, courseware_cases, load_suite_cases
from evals.review import digest


def write_json(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n"
    )
    temporary.replace(path)


def _guardian():
    from app.bootstrap.settings import settings
    from app.infrastructure.persistence.database import SessionLocal, engine
    from app.infrastructure.persistence.models import Guardian, User
    from app.infrastructure.security.tokens import create_access_token

    if (
        settings.app_env != "test"
        or engine.url.host not in {"127.0.0.1", "localhost", "::1"}
    ):
        raise ValueError("此本地评审批次需要独立的回环测试库")
    with SessionLocal() as session:
        user = User(type="guardian")
        session.add(user)
        session.flush()
        session.add(
            Guardian(
                id=user.id,
                role="guardian",
                name="评测专用家长",
                email=f"edu-agent-eval-{uuid4().hex}@example.invalid",
            )
        )
        session.commit()
        return create_access_token(user_id=user.id, role="guardian")


def _ward(client, title, *, signin):
    ward_id = request(
        client,
        "POST",
        "wards",
        json={
            "display_name": "合成评测学生 · " + title,
            "grade_stage": "primary",
        },
    ).json()["id"]
    if not signin:
        return ward_id, None
    invite = request(client, "POST", f"wards/{ward_id}/login-invite").json()
    token = request(
        client, "POST", "ward-auth/bind", json={"invite_code": invite["invite_code"]}
    ).json()
    return ward_id, token["access_token"]


def _ward_snapshot(ward_id):
    from sqlalchemy import select

    from app.infrastructure.persistence.database import SessionLocal
    from app.infrastructure.persistence.models import (
        DerivedSignal,
        EpisodicMemory,
        EveningReportRecord,
        LearningEvent,
        LongTermProfile,
        Report,
        Ward,
    )

    data = {}
    with SessionLocal() as session:
        for model in (
            LearningEvent,
            EpisodicMemory,
            DerivedSignal,
            LongTermProfile,
            Report,
            EveningReportRecord,
            Ward,
        ):
            table = model.__table__
            target = table.c.id if model is Ward else table.c.ward_id
            rows = session.execute(
                select(table)
                .where(target == ward_id)
                .order_by(*table.primary_key.columns)
            )
            records = [dict(record) for record in rows.mappings()]
            data[table.name] = {
                "count": len(records),
                "digest": digest(json.loads(json.dumps(records, default=str))),
            }
    return data


def _runtime(base_url, *, channel=None):
    from dotenv import load_dotenv

    from app.agent_specs.configuration import fetch_admin_snapshot

    load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=False)
    snapshot = fetch_admin_snapshot(channel=channel)
    response = httpx.get(
        base_url + "/internal/agent-admin/catalog",
        timeout=30,
        trust_env=False,
        headers={"Authorization": "Bearer " + os.environ["AGENT_ADMIN_INTERNAL_TOKEN"]},
    )
    response.raise_for_status()
    runtime = response.json()["runtime"]
    if (
        runtime["digest"] != snapshot["digest"]
        or (runtime.get("draft_id") or runtime.get("release_id")) != snapshot["id"]
        or str(runtime.get("revision")) != str(snapshot["revision"])
    ):
        raise ValueError("测试 API 加载的配置与本次 Admin 快照不一致")
    return snapshot, runtime


def run(args):
    from evals.review.edu_page import render

    base_url = local_url(args.base_url)
    suites = getattr(args, "suite", None)
    cases_dir = getattr(args, "cases_dir", None)
    if suites or cases_dir:
        cases = load_suite_cases(suites, suite_dir=Path(cases_dir) if cases_dir else None)
    else:
        cases = built_in_cases() + courseware_cases()
    if args.case:
        if unknown := set(args.case) - {row["key"] for row in cases}:
            raise ValueError(f"Unknown cases: {sorted(unknown)}")
        cases = [row for row in cases if row["key"] in args.case]
    destination = Path(args.out).resolve()
    destination.mkdir(parents=True, exist_ok=False)
    runs = destination / "runs"
    runs.mkdir()
    write_json(destination / "items.json", cases)
    snapshot, runtime = _runtime(base_url, channel=args.config_channel)
    write_json(destination / "config-snapshot.json", snapshot)
    write_json(destination / "runtime.json", runtime)
    guardian = _guardian()

    def run_one(row):
        try:
            with (
                httpx.Client(
                    base_url=base_url,
                    timeout=300,
                    trust_env=False,
                    headers={"Authorization": f"Bearer {guardian}"},
                ) as guardian_client,
                httpx.Client(
                    base_url=base_url,
                    timeout=300,
                    trust_env=False,
                    headers={"Authorization": f"Bearer {guardian}"},
                ) as client,
            ):
                is_ward = row["input"]["parameters"]["role"] == "ward"
                context_id = None
                if is_ward or row["input"].get("setup") == "ward_context":
                    context_id, token = _ward(guardian_client, row["title"], signin=is_ward)
                    if token:
                        client.headers["Authorization"] = f"Bearer {token}"
                result = execute_case(
                    client,
                    row,
                    runs,
                    context_ward_id=context_id,
                    snapshot=_ward_snapshot,
                    guardian_client=guardian_client,
                    wait=args.artifact_wait,
                )
        except (
            httpx.HTTPError,
            ValueError,
            OSError,
            TypeError,
            KeyError,
            RuntimeError,
        ) as error:
            result = {
                "case_id": row["id"],
                "input_digest": digest(row["input"]),
                "status": "error",
                "error": f"{type(error).__name__}: {error}",
                "turns": [],
                "artifacts": [],
                "checks": [],
            }
        write_json(runs / (row["key"] + ".json"), result)
        print(row["key"], result["status"], len(result["artifacts"]), flush=True)
        return result

    render(destination)
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(run_one, cases))
    final_snapshot, final_runtime = _runtime(base_url, channel=args.config_channel)
    changed = final_snapshot["digest"] != snapshot["digest"] or final_runtime != runtime
    counts = {
        key: sum(r["status"] == key for r in results)
        for key in ("pass", "fail", "error", "unverified")
    }
    write_json(
        destination / "summary.json", {"counts": counts, "runtime_changed": changed}
    )
    render(destination)
    print(
        json.dumps(
            {"output": str(destination), "counts": counts, "runtime_changed": changed},
            ensure_ascii=False,
        )
    )
    return int(changed or any(r["status"] != "pass" for r in results))
