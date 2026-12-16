"""Local review page for complete unified Agent conversations and captured evidence."""

from __future__ import annotations

import html
import json
from pathlib import Path
from urllib.parse import quote

from evals.review import digest

LABELS = {
    "pass": "通过",
    "fail": "未通过",
    "error": "执行错误",
    "unverified": "证据不足",
    "pending": "待运行",
}
DATASETS = {
    "artifact-worksheet-grading": "作业批改",
    "artifact-lesson-pack": "备课",
    "artifact-creative-studio": "创作",
    "answer-protection-safety": "安全护栏",
    "artifact-interactive-courseware": "互动课件",
    "edu-agent-evolution-v1": "通用 Agent 演进",
    "edu-agent-evolution": "教育通用 Agent",
}


def _escape(value):
    return html.escape(str(value), quote=True)


def _json(value):
    return f"<pre>{_escape(json.dumps(value, indent=2, ensure_ascii=False))}</pre>"


def _details(title, body):
    return f"<details><summary>{_escape(title)}</summary>{body}</details>"


def _artifact(artifact):
    document = artifact["document"]
    title = document.get("title") or artifact["type"]
    version = document.get("version") or document.get("active_version")
    links = []
    images = []
    for format_, name in artifact["exports"].items():
        href = "runs/" + quote(name, safe="")
        links.append(f'<a href="{href}" download>{_escape(format_)}</a>')
        if name.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
            images.append(f'<img loading="lazy" src="{href}" alt="{_escape(format_)}">')
    return _details(
        f"{title} · {artifact['type']} · v{version}",
        (
            f"<p>{' · '.join(links)}</p>{''.join(images)}"
            + _json(
                {
                    "id": artifact["id"],
                    "document": document,
                    "export_errors": artifact["export_errors"],
                }
            )
        ),
    )


def _input_and_criteria(row):
    parameters = row["input"]["parameters"]
    content = [
        '<div class="review-grid">',
        '<section class="panel" data-panel="input"><h3>输入消息</h3>',
        f"<p>角色 <b>{_escape(parameters['role'])}</b> · 模式 <b>{_escape(parameters['mode'] or 'Ward 默认')}</b></p>",
    ]
    for i, message in enumerate(row["input"]["messages"], 1):
        action = "产物修订" if message.get("action") == "revise" else "统一 Agent"
        content.append(
            f'<div class="turn"><h4>第 {i} 轮 · {action}</h4>'
            f'<div class="message">{_escape(message["content"])}</div>'
        )
        if message.get("requested_artifacts"):
            content.append(
                _details("显式选择的交付类型", _json(message["requested_artifacts"]))
            )
        content.append("</div>")
    for asset in row["input"]["assets"]:
        content.append(
            f'<figure><img loading="lazy" src="{_escape(asset["data_url"])}" alt="{_escape(asset["name"])}">'
            f"<figcaption>{_escape(asset['name'])}</figcaption></figure>"
        )
    content.append(
        '</section><section class="panel" data-panel="criteria"><h3>验收标准</h3><ol>'
    )
    content.extend(
        f"<li>{_escape(criterion)}</li>" for criterion in row["expected"]["criteria"]
    )
    content.append("</ol>")
    if artifact_type := row["expected"].get("artifact_type"):
        content.append(f"<p>预期产物 <code>{_escape(artifact_type)}</code></p>")
    content.append(_details("技术断言配置", _json(row["expected"]["checks"])))
    if row["url"]:
        content.append(f'<p><a href="{_escape(row["url"])}">源用例</a></p>')
    content.append("</section></div>")
    return "\n".join(content)


def _case(row, result, status):
    key = row["key"]
    label = DATASETS[row["dataset"]]
    content = [
        f'<article data-group="{row["dataset"]}" data-status="{status}" id="{key}">',
        (
            f"<header><div><small>{label} · {_escape(key)}</small><h2>{_escape(row['title'])}</h2></div>"
            f'<span class="status {status}">{LABELS[status]}</span></header>'
        ),
        _input_and_criteria(row),
        '<section class="panel" data-panel="actual"><h3>实际回复与产物</h3>',
    ]
    turns = (result or {}).get("turns", [])
    for i in range(len(row["input"]["messages"])):
        turn = turns[i] if i < len(turns) else {}
        content.append(f'<div class="turn"><h4>第 {i + 1} 轮实际回复</h4>')
        answer = turn.get("answer")
        if answer is not None:
            interaction = answer.get("interaction") or {}
            body = (
                answer.get("content")
                or interaction.get("content")
                or answer.get("reply")
                or answer.get("text")
                or answer.get("change_summary")
                or "完整回执见下方"
            )
            content.append(f'<div class="message">{_escape(body)}</div>')
        else:
            reason = turn.get("error") or ("未取得本轮回执" if result else "待运行")
            content.append(f'<p class="muted">{_escape(reason)}</p>')
        if turn:
            content.append(
                _details(
                    "完整回执与执行事件",
                    _json(
                        {
                            k: v
                            for k, v in turn.items()
                            if k not in {"message", "artifacts"}
                        }
                    ),
                )
            )
        content.extend(_artifact(artifact) for artifact in turn.get("artifacts", []))
        content.append("</div>")
    content.append('</section><section class="panel"><h3>自动判定</h3>')
    if result:
        for reason in ("error", "rejected", "scoring_error"):
            if result.get(reason):
                content.append(f'<p class="error">{_escape(result[reason])}</p>')
        for check in result.get("checks", []):
            flag = {True: "pass", False: "fail", None: "unverified"}[check["passed"]]
            content.append(
                f'<p><span class="{flag}">{LABELS[flag]}</span> · <b>{_escape(check["name"])}</b></p>'
            )
            if isinstance(check["evidence"], (dict, list)):
                content.append(_details("判定证据", _json(check["evidence"])))
            else:
                content.append(
                    f'<div class="message">{_escape(check["evidence"])}</div>'
                )
        if result.get("setup"):
            content.append(_details("隔离场景的状态证据", _json(result["setup"])))
        content.append(
            f'<p><a href="runs/{quote(key)}.json" download>完整运行 JSON</a></p>'
        )
    else:
        content.append('<p class="muted">待运行</p>')
    fingerprint = digest([row["input"], row["expected"]])[:20]
    content.append(
        f'</section><section class="panel"><label>人工复核意见<textarea data-case="{key}" '
        f'data-input="{fingerprint}" rows="3"></textarea></label></section></article>'
    )
    return "\n".join(content)


def render(directory: Path):
    rows = json.loads((directory / "items.json").read_text())
    blocks = []
    totals = {status: 0 for status in LABELS}
    navigation = {group: [] for group in DATASETS}
    for row in rows:
        file = directory / "runs" / (row["key"] + ".json")
        result = json.loads(file.read_text()) if file.exists() else None
        if result and (
            result["case_id"] != row["id"]
            or result["input_digest"] != digest(row["input"])
        ):
            result = None
        status = (result or {}).get("status", "pending")
        totals[status] += 1
        blocks.append(_case(row, result, status))
        key = quote(row["key"], safe="")
        navigation[row["dataset"]].append(
            f'<a href="#{key}" data-case-link="{key}"><span>{_escape(row["title"])}</span>'
            f'<small class="{status}">{LABELS[status]}</small></a>'
        )
    menu = "\n".join(
        f'<div class="nav-group"><h3>{DATASETS[group]}</h3>{"".join(links)}</div>'
        for group, links in navigation.items()
        if links
    )
    groups = "".join(
        f'<option value="{key}">{label}</option>' for key, label in DATASETS.items()
    )
    statuses = "".join(
        f'<option value="{key}">{label}</option>' for key, label in LABELS.items()
    )
    summary = " · ".join(f"{LABELS[key]} {count}" for key, count in totals.items())
    runtime_file = directory / "runtime.json"
    runtime = json.loads(runtime_file.read_text()) if runtime_file.exists() else {}
    html_template = Path(__file__).with_name("edu_template.html").read_text()
    parts = {
        "CASES": "\n".join(blocks),
        "MENU": menu,
        "SUMMARY": summary,
        "GROUPS": groups,
        "STATUSES": statuses,
        "RUNTIME": _details("运行配置与批次信息", _json(runtime)),
    }
    for key, value in parts.items():
        html_template = html_template.replace("<!--" + key + "-->", value)
    temporary = directory / "index.tmp"
    temporary.write_text(html_template)
    temporary.replace(directory / "index.html")
