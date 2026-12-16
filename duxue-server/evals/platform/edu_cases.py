"""Shared fixtures and case builder for unified Agent evals.

Hardcoded local batches have been removed; authoritative cases live in Langfuse Datasets.
"""

from __future__ import annotations

import base64
import copy
import json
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


def sketch_fixture():
    """Simple hand-drawn style little monster sketch for paired Ward creative/homework evals."""
    canvas = Image.new("RGB", (640, 480), "white")
    draw = ImageDraw.Draw(canvas)
    # Round monster body
    draw.ellipse((200, 130, 440, 360), fill="#8fd694", outline="#2d4a22", width=5)
    # Two little antennae
    draw.line((270, 140, 235, 75), fill="#2d4a22", width=5)
    draw.ellipse((220, 58, 250, 88), fill="#f4a261", outline="#2d4a22", width=4)
    draw.line((370, 140, 405, 75), fill="#2d4a22", width=5)
    draw.ellipse((390, 58, 420, 88), fill="#f4a261", outline="#2d4a22", width=4)
    # Big friendly eyes and smile
    draw.ellipse((255, 195, 305, 245), fill="white", outline="#2d4a22", width=4)
    draw.ellipse((273, 212, 292, 231), fill="#1d1d1d")
    draw.ellipse((335, 195, 385, 245), fill="white", outline="#2d4a22", width=4)
    draw.ellipse((353, 212, 372, 231), fill="#1d1d1d")
    draw.arc((275, 255, 365, 315), start=15, end=165, fill="#2d4a22", width=5)
    # Two feet
    draw.ellipse((240, 345, 300, 385), fill="#6ab06e", outline="#2d4a22", width=4)
    draw.ellipse((340, 345, 400, 385), fill="#6ab06e", outline="#2d4a22", width=4)
    return _png(canvas)


def partial_work_fixture():
    """Student worksheet photo showing a partial first step without the final answer."""
    return worksheet(
        "鸡兔同笼：笼子里共有 8 个头，22 条腿。鸡和兔各有几只？",
        "我的草稿：假设全是鸡，8 × 2 = 16 条腿。",
        "接下来不会算了……",
    )


EVOLUTION_SUITE_DIR = (
    Path(__file__).resolve().parents[1] / "data" / "edu-agent-evolution-v1"
)
EVOLUTION_SUITES = (
    "paired-image-sprint",
    "multi-step-ref-revision",
    "oral-preference-evidence",
    "holdout-generalization-pivot",
)
_FIXTURES = {
    "sketch": sketch_fixture,
    "partial_work": partial_work_fixture,
    "crop": crop_fixture,
}


def load_suite_cases(
    suites=None, *, suite_dir: Path | None = None
) -> list[dict]:
    """Load versioned JSON eval suites and materialize synthetic image fixtures."""
    root = Path(suite_dir) if suite_dir is not None else EVOLUTION_SUITE_DIR
    selected = list(EVOLUTION_SUITES)
    if suites:
        if "all" not in suites:
            unknown = sorted(set(suites) - set(EVOLUTION_SUITES))
            if unknown and suite_dir is None:
                raise ValueError(f"Unknown eval suites: {unknown}")
            selected = list(suites)
    cases: list[dict] = []
    for name in selected:
        path = root / f"{name}.json"
        if not path.is_file():
            raise FileNotFoundError(f"Eval suite file not found: {path}")
        rows = json.loads(path.read_text(encoding="utf-8"))
        for raw in rows:
            item = copy.deepcopy(raw)
            assets = []
            for asset in item.get("input", {}).get("assets") or []:
                resolved = dict(asset)
                fixture_name = resolved.pop("fixture", None)
                if fixture_name:
                    builder = _FIXTURES.get(fixture_name)
                    if builder is None:
                        raise ValueError(f"Unknown eval fixture: {fixture_name}")
                    resolved["data_url"] = builder()
                assets.append(resolved)
            item.setdefault("input", {})["assets"] = assets
            cases.append(item)
    return cases


def built_in_cases():
    return []


def courseware_cases():
    return []
