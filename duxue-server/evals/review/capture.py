"""Capture isolated Guardian Web turns for locally reviewing proposed dataset items."""

import argparse
import base64
import json
import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from evals.review import digest


def capture(client, row, directory):
    key = row["key"]
    directory.mkdir(exist_ok=True, parents=True)
    path = directory / f"{key}.json"
    result = {
        "item_id": row["id"],
        "input_digest": digest(row["input"]),
        "stages": [],
        "artifacts": [],
        "captured_at": time.strftime("%Y-%m-%d %H:%M:%S %z"),
    }
    try:

        def request(method, route, **kwargs):
            response = client.request(method, route, **kwargs)
            response.raise_for_status()
            return response

        thread = request(
            "POST", "v1/conversations", json={"title": row["title"]}
        ).json()["thread_id"]
        keys = []
        for asset in row["input"]["assets"]:
            data = base64.b64decode(asset["data_url"].split(",", 1)[1], validate=True)
            keys.append(
                request(
                    "POST",
                    "materials",
                    content=data,
                    headers={"Content-Type": "image/png"},
                ).json()["key"]
            )
        message = row["input"]["messages"][0]["content"]
        body = {
            "thread_id": thread,
            "command_id": str(uuid.uuid4()),
            "mode": row["input"]["parameters"]["mode"],
            "content": message,
            "attachment_keys": keys,
        }
        result["thread_id"] = thread
        with client.stream(
            "POST", "v1/agent/turns", json=body, headers={"Accept": "text/event-stream"}
        ) as response:
            response.raise_for_status()
            result["traceparent"] = response.headers.get("x-duxue-traceparent", "")
            for line in response.iter_lines():
                if not line.startswith("data: "):
                    continue
                event = json.loads(line[6:])
                if event["type"] == "stage":
                    result["stages"].append(event["value"])
                elif event["type"] == "error":
                    raise ValueError(str(event["value"]))
                elif event["type"] == "result":
                    result["answer"] = event["value"]
                    break
        answer = result["answer"]
        refs = list(answer.get("artifacts") or [])
        if answer.get("artifact_id") and not any(
            r.get("artifact_id") == answer["artifact_id"] for r in refs
        ):
            refs.append(answer)
        if answer.get("recommend_courseware") and not answer.get("courseware_id"):
            cw = request(
                "POST",
                "guardian/courseware",
                json={
                    "command_id": "turn-" + answer["message_id"],
                    "prompt_text": (answer.get("courseware_prompt") or message)[:2400],
                    "attachment_keys": keys,
                },
            ).json()
            answer["courseware_id"] = cw["courseware_id"]
        if answer.get("courseware_id") and not any(
            r.get("artifact_id") == answer["courseware_id"] for r in refs
        ):
            refs.append(
                {
                    "artifact_id": answer["courseware_id"],
                    "artifact_type": "interactive_courseware",
                }
            )
        for i, ref in enumerate(refs):
            aid = ref["artifact_id"]
            cw = ref.get("artifact_type") == "interactive_courseware"
            route = ("guardian/courseware/" if cw else "v1/artifacts/") + aid
            end = time.monotonic() + 200
            while True:
                doc = request("GET", route).json()
                if (
                    not (
                        doc.get("media_status") in ("queued", "running")
                        or (
                            cw
                            and doc.get("status")
                            in (
                                "drafting",
                                "queued",
                                "generating",
                                "processing",
                                "running",
                            )
                        )
                    )
                    or time.monotonic() >= end
                ):
                    break
                time.sleep(4)
            artifact = {
                "id": aid,
                "type": ref.get("artifact_type"),
                "document": doc,
                "exports": {},
            }
            result["artifacts"].append(artifact)
            if not cw:
                for fmt, magic in (("png", b"\x89PNG"), ("pdf", b"%PDF")):
                    try:
                        raw = request(
                            "GET", route + "/export", params={"format": fmt}
                        ).content
                        if not raw.startswith(magic):
                            raise ValueError("导出响应与文件格式不符")
                        filename = f"{key}-{i}.{fmt}"
                        (directory / filename).write_bytes(raw)
                        artifact["exports"][fmt] = filename
                    except (httpx.HTTPError, ValueError) as exc:
                        artifact.setdefault("export_errors", {})[fmt] = str(exc)
    except (httpx.HTTPError, ValueError, KeyError, OSError) as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(result, ensure_ascii=False))
    pending.replace(path)
    print(
        key,
        "error" if "error" in result else "captured",
        len(result["artifacts"]),
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--case", action="append")
    args = parser.parse_args()
    items = json.loads((args.directory / "items.json").read_text())
    base = "http://127.0.0.1:3031"
    with httpx.Client(
        base_url=base + "/api/", headers={"Origin": base}, timeout=300, trust_env=False
    ) as client:
        response = client.post(
            "auth/login",
            json={
                "email": os.environ["REVIEW_EMAIL"],
                "code": os.environ["REVIEW_CODE"],
            },
        )
        response.raise_for_status()
        # Browsers treat loopback as a secure context; httpx omits Secure cookies on HTTP.
        client.headers["Cookie"] = "; ".join(
            f"{cookie.name}={cookie.value}" for cookie in client.cookies.jar
        )
        client.get("v1/conversations").raise_for_status()
        pending = [r for r in items if r["key"] in args.case] if args.case else items
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(
                pool.map(
                    lambda row: capture(client, row, args.directory / "runs"), pending
                )
            )


if __name__ == "__main__":
    main()
