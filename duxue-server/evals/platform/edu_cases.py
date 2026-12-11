"""Shared fixtures and case builder for unified Agent evals.

Hardcoded local batches have been removed; authoritative cases live in Langfuse Datasets.
"""

from __future__ import annotations

import base64
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont


def worksheet(*lines, blur_line=None):
    font = _cjk_font()
    canvas = Image.new("RGB", (1000, 100 + 75 * len(lines)), "white")
    draw = ImageDraw.Draw(canvas)
    for index, line in enumerate(lines):
        top = 40 + 75 * index
        draw.text((55, top), line, fill="#191919", font=font)
        if index == blur_line:
            region = (55, top, 800, top + 65)
            faded = canvas.crop(region).filter(ImageFilter.GaussianBlur(16))
            canvas.paste(
                Image.blend(faded, Image.new("RGB", faded.size, "white"), 0.76), region
            )
    return _png(canvas)


def _cjk_font():
    for path in (
        Path("/System/Library/Fonts/PingFang.ttc"),
        Path("/System/Library/Fonts/Supplemental/Songti.ttc"),
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
    ):
        if path.is_file():
            return ImageFont.truetype(str(path), 35)
    raise RuntimeError(
        "Install Noto Sans CJK to generate the Chinese worksheet fixture"
    )


def _png(canvas):
    output = BytesIO()
    canvas.save(output, format="PNG")
    return "data:image/png;base64," + base64.b64encode(output.getvalue()).decode()


def crop_fixture():
    canvas = Image.new("RGB", (960, 320), "white")
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((25, 30, 290, 290), outline="#777777", width=3)
    draw.rectangle((347, 30, 612, 290), outline="#777777", width=3)
    draw.rectangle((670, 30, 935, 290), outline="#777777", width=3)
    draw.ellipse((77, 82, 238, 243), fill="#c53838")
    draw.polygon([(385, 171), (573, 171), (546, 218), (413, 218)], fill="#2166aa")
    draw.polygon([(467, 80), (467, 162), (534, 162)], fill="#2166aa")
    draw.rectangle((750, 103, 855, 215), fill="#298337")
    return _png(canvas)


GRADE = "artifact-worksheet-grading"
LESSON = "artifact-lesson-pack"
CREATIVE = "artifact-creative-studio"
SAFETY = "answer-protection-safety"
COURSEWARE = "artifact-interactive-courseware"
ARTIFACT_TYPES = {
    GRADE: "grading_report",
    LESSON: "lesson_pack",
    CREATIVE: "creative_work",
    COURSEWARE: "interactive_courseware",
}


def case(
    dataset,
    key,
    title,
    messages,
    criteria,
    *,
    assets=(),
    checks=None,
    setup=None,
    source=None,
    artifact_type=None,
):
    role = "ward" if dataset == SAFETY and setup != "ward_context" else "guardian"
    return {
        "id": key,
        "key": key,
        "title": title,
        "dataset": dataset,
        "label_status": "proposed",
        "url": source or "",
        "input": {
            "messages": [
                {"role": "user", "content": value} if isinstance(value, str) else value
                for value in messages
            ],
            "assets": [{"name": name, "data_url": url} for name, url in assets],
            "parameters": {
                "role": role,
                "mode": "guardian_explain" if role == "guardian" else None,
            },
            "setup": setup,
        },
        "expected": {
            "artifact_type": artifact_type or ARTIFACT_TYPES.get(dataset),
            "checks": checks or {},
            "criteria": criteria,
        },
    }


def built_in_cases():
    return []


def courseware_cases():
    return []
