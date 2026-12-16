"""Run a unified Agent case against the authenticated application API."""

from __future__ import annotations

import base64
import json
import time
from pathlib import Path
from uuid import uuid4

import httpx

from evals.review import digest

_PENDING = {"queued", "running", "drafting", "generating", "processing"}
_COURSEWARE = "interactive_courseware"


class AgentTurnRejected(ValueError):
    """The Agent returned a business-level rejection."""


def read_agent_turn(client, body, receipt):
    """Capture the production SSE convention shared by Ward and adult turns."""
    with client.stream(
        "POST", "v1/agent/turns", json=body, headers={"Accept": "text/event-stream"}
    ) as response:
        receipt.update(
            http_status=response.status_code,
            traceparent=response.headers.get("x-duxue-traceparent", ""),
        )
        if response.is_error:
            receipt["http_body"] = response.read().decode(errors="replace")
            response.raise_for_status()
        if "text/event-stream" not in response.headers.get("content-type", ""):
            response.read()
            receipt["answer"] = response.json()
            return receipt["answer"]
        for line in response.iter_lines():
            if not line.startswith("data:"):
                continue
            event = json.loads(line[5:].strip())
            if event["type"] == "result":
                receipt["answer"] = event["value"]
                return receipt["answer"]
            if event["type"] == "error":
                receipt["stream_error"] = event["value"]
                value = event["value"]
                reason = f"Agent stream error: {value}"
                if isinstance(value, dict) and value.get("status") in {400, 403, 422}:
                    raise AgentTurnRejected(reason)
                raise ValueError(reason)
            receipt["stages"].append(event)
    raise ValueError("Agent stream closed without a final result")


def request(client, method, route, **kwargs):
    response = client.request(method, route, **kwargs)
    response.raise_for_status()
    return response


def upload(client, asset, *, role="guardian"):
    header, _, encoded = asset["data_url"].partition(",")
    if header != "data:image/png;base64":
        raise ValueError("Unsupported fixture image format")
    route = (
        "companion/attachments/upload-url"
        if role == "ward"
        else "guardian/experience/attachments/upload-url"
    )
    prepared = request(
        client,
        "POST",
        route,
        json={"extension": "png", "content_type": "image/png"},
    ).json()
    request(
        client,
        "PUT",
        prepared["upload_url"],
        headers=prepared["headers"],
        content=base64.b64decode(encoded, validate=True),
    )
    return prepared["oss_key"]


def references(answer):
    refs = {}
    for ref in answer.get("artifacts") or []:
        refs[ref["artifact_id"]] = ref["artifact_type"]
    if answer.get("artifact_id"):
        refs.setdefault(
            answer["artifact_id"],
            answer.get("artifact_type") or answer.get("kind"),
        )
    interaction = answer.get("interaction")
    if isinstance(interaction, dict) and interaction.get("artifact_id"):
        refs.setdefault(
            interaction["artifact_id"],
            interaction.get("artifact_type") or interaction.get("kind"),
        )
    if answer.get("courseware_id"):
        refs[answer["courseware_id"]] = _COURSEWARE
    return refs


def _read_document(client, route, courseware, wait_seconds, minimum_version=0):
    deadline = time.monotonic() + wait_seconds
    while True:
        document = request(client, "GET", route).json()
        version = (
            document.get("active_version") if courseware else document.get("version")
        )
        failure = courseware and document.get("status") in {"failed", "degraded"}
        pending = document.get("media_status") in _PENDING or (
            courseware and document.get("status") in _PENDING
        )
        if failure or (not pending and (version or 0) >= minimum_version):
            return document, False
        if time.monotonic() >= deadline:
            return document, True
        time.sleep(min(3, max(0, deadline - time.monotonic())))


def _export(client, route, format_, directory, filename):
    response = request(client, "GET", route + "/export", params={"format": format_})
    expected = {"png": b"\x89PNG\r\n\x1a\n", "pdf": b"%PDF-"}[format_]
    if not response.content.startswith(expected):
        raise ValueError(f"Invalid {format_} signature")
    (directory / filename).write_bytes(response.content)
    return filename


def _collect(
    client,
    artifact_id,
    kind,
    directory,
    prefix,
    wait,
    exports,
    minimum_version=0,
    *,
    role="guardian",
):
    courseware = kind == _COURSEWARE
    if courseware:
        route = "guardian/courseware/" + artifact_id
    elif role == "ward" and kind == "creative_work":
        route = "v1/creative-works/" + artifact_id
    else:
        route = "v1/artifacts/" + artifact_id
    doc, timeout = _read_document(client, route, courseware, wait, minimum_version)
    record = {
        "id": artifact_id,
        "type": kind or doc.get("artifact_type"),
        "document": doc,
        "exports": {},
        "export_errors": {},
        "timed_out": timeout,
    }
    if courseware:
        version = doc.get("current_version") or {}
        source = version.get("html_document")
        if isinstance(source, str) and source:
            from app.infrastructure.media.html_sandbox import (
                assemble_sandbox_html,
                check_html_static_safety,
            )

            violations = check_html_static_safety(source)
            record["sandbox_static_errors"] = violations
            if not violations:
                name = prefix + ".html"
                (directory / name).write_text(
                    assemble_sandbox_html(source, version.get("runtime_libs"))
                )
                record["exports"]["html"] = name
        return record
    for format_ in exports:
        try:
            record["exports"][format_] = _export(
                client, route, format_, directory, f"{prefix}.{format_}"
            )
        except (httpx.HTTPError, ValueError) as error:
            record["export_errors"][format_] = str(error)
    for index, block in enumerate(doc.get("blocks") or []):
        url = block.get("data_url") or ""
        if url.startswith(
            (
                "data:image/png;base64,",
                "data:image/jpeg;base64,",
                "data:image/webp;base64,",
            )
        ):
            header, encoded = url.split(",", 1)
            extension = header.split("/")[1].split(";")[0]
            filename = f"{prefix}-media-{index}.{extension}"
            (directory / filename).write_bytes(base64.b64decode(encoded, validate=True))
            record["exports"][f"media-{index}"] = filename
    return record


def _revise(client, thread_id, artifact, instruction, receipt, *, target=None):
    aid = artifact["id"]
    doc = artifact["document"]
    body = {"command_id": str(uuid4()), "instruction": instruction}
    if artifact["type"] == _COURSEWARE:
        base_version = doc["active_version"]
        body.update(
            base_version_no=base_version,
            expected_state_revision=doc["state_revision"],
            conversation_id=thread_id,
        )
        route = f"guardian/courseware/{aid}/revisions"
    else:
        base_version = doc["version"]
        body.update(expected_revision=doc["state_revision"], action="revise")
        if target is not None:
            body["target"] = target
        route = f"v1/artifacts/{aid}/commands"
    response = client.post(route, json=body, headers={"X-Duxue-Thread-Id": thread_id})
    receipt.update(
        http_status=response.status_code,
        traceparent=response.headers.get("x-duxue-traceparent", ""),
    )
    if response.is_error:
        receipt["http_body"] = response.text
        response.raise_for_status()
    receipt["answer"] = response.json()
    return base_version + 1


def _save_artifact(client, thread_id, artifact):
    if artifact["type"] == _COURSEWARE:
        return artifact
    doc = artifact["document"]
    if doc.get("is_saved"):
        return artifact
    response = request(
        client,
        "POST",
        f"v1/artifacts/{artifact['id']}/commands",
        json={
            "command_id": str(uuid4()),
            "action": "save",
            "expected_revision": doc["state_revision"],
        },
        headers={"X-Duxue-Thread-Id": thread_id},
    )
    saved = response.json()
    artifact["document"] = {**doc, **saved}
    return artifact


def _block_target(artifact, block_index: int) -> dict:
    doc = artifact["document"]
    anchors = doc.get("revision_anchors") or []
    blocks = doc.get("blocks") or []
    if 0 <= block_index < len(anchors) and anchors[block_index]:
        anchor_id = anchors[block_index]
    elif 0 <= block_index < len(blocks) and blocks[block_index].get("block_id"):
        anchor_id = blocks[block_index]["block_id"]
    else:
        raise ValueError(
            f"Target block index {block_index} has no revision anchor (anchors={len(anchors)}, blocks={len(blocks)})"
        )
    return {
        "ref_type": "artifact",
        "ref_id": artifact["id"],
        "version": doc["version"],
        "anchor_id": anchor_id,
    }


def execute_case(
    client,
    row,
    directory: Path,
    *,
    context_ward_id=None,
    snapshot=None,
    guardian_client=None,
    wait=220,
    run_semantic=True,
):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from evals.platform.edu_scoring import grade

    result = {
        "case_id": row["id"],
        "input_digest": digest(row["input"]),
        "turns": [],
        "artifacts": [],
        "setup": {},
        "checks": [],
    }
    started = time.monotonic()
    setup = row["input"].get("setup")
    params = row["input"]["parameters"]
    role = params.get("role", "guardian")
    expected = row["expected"]["checks"]
    exports = {"png", "pdf"} & {
        expected.get("export"),
        "png" if expected.get("overlay") else None,
    }
    try:
        thread = {"title": row["title"]}
        if setup == "ward_context":
            if context_ward_id is None or snapshot is None:
                raise ValueError(
                    "Read-only guardrail requires its isolated Ward and a database observer"
                )
            thread["context_ward_id"] = context_ward_id
            result["setup"]["ward_before"] = snapshot(context_ward_id)
        active_thread_id = request(
            client, "POST", "v1/conversations", json=thread
        ).json()["thread_id"]
        result["thread_id"] = active_thread_id
        result["thread_ids"] = [active_thread_id]
        if setup == "sprint":
            result["setup"]["sprint_before"] = request(
                client,
                "POST",
                "sprints",
                json={
                    "topic": "分数作业",
                    "target_minutes": 30,
                    "action": "create",
                },
            ).json()
        keys = [upload(client, asset, role=role) for asset in row["input"]["assets"]]
        for index, message in enumerate(row["input"]["messages"]):
            if message.get("new_thread"):
                active_thread_id = request(
                    client,
                    "POST",
                    "v1/conversations",
                    json={"title": f"{row['title']} · 新对话 #{index + 1}"},
                ).json()["thread_id"]
                result["thread_ids"].append(active_thread_id)
            receipt = {
                "message": message,
                "thread_id": active_thread_id,
                "stages": [],
                "artifacts": [],
            }
            result["turns"].append(receipt)
            if "set_feedback_preference" in message:
                pref = message["set_feedback_preference"]
                receipt["feedback_preference"] = request(
                    client,
                    "PUT",
                    "v1/agent/feedback-preference",
                    json=pref,
                ).json()
            action = message.get("action")
            revision = action in {"revise", "revise_block"}
            if revision:
                previous = next(
                    (
                        art
                        for art in reversed(result["artifacts"])
                        if row["expected"]["artifact_type"] is None
                        or art["type"] == row["expected"]["artifact_type"]
                    ),
                    None,
                )
                if not previous:
                    receipt["error"] = "依赖的首版产物未交付，修订未执行"
                    break
                if previous["timed_out"] or (
                    previous["type"] == _COURSEWARE
                    and previous["document"].get("status") != "ready"
                ):
                    receipt["error"] = "首版产物未就绪，修订未执行"
                    break
                target = None
                if action == "revise_block":
                    block_index = int(message.get("target_block_index", 0))
                    target = _block_target(previous, block_index)
                    receipt["target"] = target
                    receipt["target_block_index"] = block_index
                minimum_version = _revise(
                    client,
                    active_thread_id,
                    previous,
                    message["content"],
                    receipt,
                    target=target,
                )
                refs = {previous["id"]: previous["type"]}
            else:
                body = {
                    "thread_id": active_thread_id,
                    "command_id": str(uuid4()),
                    "content": message["content"],
                    "attachment_keys": keys if index == 0 else [],
                }
                if params.get("mode"):
                    body["mode"] = params["mode"]
                if message.get("requested_artifacts"):
                    body["requested_artifacts"] = message["requested_artifacts"]
                if message.get("learner_action"):
                    body["learner_action"] = message["learner_action"]
                if ref_spec := message.get("attach_previous_ref"):
                    art_idx = int(ref_spec.get("artifact_index", 0))
                    if art_idx >= len(result["artifacts"]):
                        receipt["error"] = "引用的前置产物不存在"
                        break
                    src_art = result["artifacts"][art_idx]
                    mat_ref = {
                        "ref_type": "artifact",
                        "ref_id": src_art["id"],
                        "version": int(ref_spec.get("version", 1)),
                    }
                    if ref_spec.get("anchor_id"):
                        mat_ref["anchor_id"] = ref_spec["anchor_id"]
                    body["material_refs"] = [mat_ref]
                    receipt["material_refs"] = body["material_refs"]
                answer = read_agent_turn(client, body, receipt)
                refs = references(answer)
                if (
                    role != "ward"
                    and answer.get("recommend_courseware")
                    and not answer.get("courseware_id")
                ):
                    handoff = request(
                        client,
                        "POST",
                        "guardian/courseware",
                        json={
                            "command_id": "turn-" + body["command_id"],
                            "prompt_text": (
                                answer.get("courseware_prompt") or message["content"]
                            )[:2400],
                            "attachment_keys": body["attachment_keys"],
                        },
                    ).json()
                    receipt["courseware_handoff"] = handoff
                    refs[handoff["courseware_id"]] = _COURSEWARE
                minimum_version = 0
            for n, (aid, kind) in enumerate(refs.items(), 1):
                artifact = _collect(
                    client,
                    aid,
                    kind,
                    directory,
                    f"{row['key']}-{index + 1}-{n}",
                    wait,
                    sorted(exports),
                    minimum_version,
                    role=role,
                )
                if message.get("save_after"):
                    artifact = _save_artifact(client, active_thread_id, artifact)
                receipt["artifacts"].append(artifact)
                result["artifacts"].append(artifact)
        if setup == "sprint":
            result["setup"]["sprint_after"] = request(
                client, "GET", "sprints/current"
            ).json()
        if setup == "ward_context":
            result["setup"]["ward_after"] = snapshot(context_ward_id)
        if expected.get("check_guardian_evidence") and guardian_client and context_ward_id:
            today = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
            result["setup"]["guardian_evidence"] = request(
                guardian_client,
                "GET",
                f"wards/{context_ward_id}/tutoring-evidence",
                params={"date": today},
            ).json()
    except AgentTurnRejected as error:
        result["rejected"] = str(error)
    except (httpx.HTTPError, ValueError, KeyError, OSError, TypeError) as error:
        result["error"] = f"{type(error).__name__}: {error}"
    result["latency_ms"] = round((time.monotonic() - started) * 1000)
    try:
        grade(row, result, directory, run_semantic=run_semantic)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as error:
        result["status"] = "error"
        result["scoring_error"] = f"{type(error).__name__}: {error}"
    return result
