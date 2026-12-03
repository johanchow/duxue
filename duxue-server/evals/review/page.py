"""Build a local HTML review from Langfuse item snapshots and captured Web responses."""

import argparse
import base64
import json
import mimetypes
import re
from pathlib import Path

from evals.review import digest


def render(directory):
    rows = json.loads((directory / "items.json").read_text())
    evidence_files = set()
    for row in rows:
        run = directory / "runs" / (row["key"] + ".json")
        data = json.loads(run.read_text()) if run.exists() else {}
        if data and (
            data.get("item_id") != row["id"]
            or data.get("input_digest") != digest(row["input"])
        ):
            data = {}
        row["fingerprint"] = digest([row["input"], row["expected"]])[:16]
        row["captured"] = {
            k: data[k]
            for k in ("error", "stages", "traceparent", "thread_id", "captured_at")
            if k in data
        }
        row["reply"] = data.get("answer", {}).get("content", "")
        row["raw"] = "runs/" + run.name if data else ""
        if row["raw"]:
            evidence_files.add(row["raw"])
        row["artifacts"] = []
        for art in data.get("artifacts", []):
            doc = art["document"]
            evidence_files.update("runs/" + name for name in art["exports"].values())
            # Keep binary media in the original response and exports, outside the HTML.
            summary = {
                "title": doc.get("title"),
                "kind": art["type"],
                "exports": art["exports"],
                "id": art["id"],
                "media": doc.get("media_status"),
                "errors": art.get("export_errors"),
                "blocks": [],
            }
            version = doc.get("current_version") or {}
            summary["courseware_html"] = version.get("rendered_html") or version.get(
                "html_document"
            )
            summary["status"] = doc.get("status")
            summary["detail"] = doc.get("failure_reason") or doc.get("degraded_text")
            for b in doc.get("blocks", []):
                block = {
                    k: b[k]
                    for k in (
                        "kind",
                        "text",
                        "caption",
                        "query",
                        "source_title",
                        "source_url",
                        "note",
                        "stem",
                        "student_answer",
                        "status",
                        "explanation",
                    )
                    if b.get(k)
                }
                summary["blocks"].append(block)
            row["artifacts"].append(summary)
        trace = data.get("traceparent", "").split("-")
        if len(trace) == 4 and re.fullmatch("[a-f0-9]{32}", trace[1]):
            row["trace_url"] = (
                row["url"].split("/datasets/", 1)[0] + "/traces/" + trace[1]
            )
    payload = json.dumps(rows, ensure_ascii=False).replace("<", "\\u003c")
    template = Path(__file__).with_name("template.html").read_text()
    page = template.replace("__REVIEW_DATA__", payload)
    (directory / "index.html").write_text(page.replace("__OFFLINE_FILES__", "{}"))

    files = {}
    for path in sorted(evidence_files):
        evidence = directory / path
        if evidence.is_file():
            files[path] = [
                mimetypes.guess_type(path)[0] or "application/octet-stream",
                base64.b64encode(evidence.read_bytes()).decode("ascii"),
            ]
    offline = page.replace(
        "__OFFLINE_FILES__", json.dumps(files).replace("<", "\\u003c")
    )
    (directory / "duxue-tool-review-offline.html").write_text(offline)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    render(parser.parse_args().directory)
