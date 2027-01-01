"""Parse registrations in the immutable source, never in a client-supplied snapshot."""

import math
import re
from html.parser import HTMLParser

_KEY = re.compile(r"[a-zA-Z][a-zA-Z0-9_]{0,39}")
_UNITS = {
    "",
    "unit",
    "count",
    "m²",
    "cm²",
    "m/s²",
    "Wb",
    "mA",
    "deg",
    "rad",
    "s",
    "ms",
    "m",
    "cm",
    "mm",
    "kg",
    "g",
    "N",
    "V",
    "A",
    "ohm",
    "Hz",
    "%",
    "mL",
    "pH",
    "°C",
    "m/s",
}


class _Controls(HTMLParser):
    def __init__(self):
        super().__init__()
        self.controls = {}
        self.outputs = {}
        self.duplicates = set()
        self.duplicate_outputs = set()
        self.orbit = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "svg" and a.get("data-dx-model") == "orbit":
            self.orbit = True
        if "data-dx-output" in a:
            key = a["data-dx-output"] or ""
            unit = a.get("data-dx-unit", "")
            if key in self.outputs:
                self.duplicate_outputs.add(key)
            elif _KEY.fullmatch(key) and unit in _UNITS:
                self.outputs[key] = unit
        if tag != "input" or a.get("type") not in ("range", "number"):
            return
        name = a.get("data-dx-param") or ""
        unit = a.get("data-dx-unit", "")
        if not _KEY.fullmatch(name) or unit not in _UNITS:
            return
        if name in self.controls:
            self.duplicates.add(name)
            return
        try:
            lo = float(a.get("min", "0" if a["type"] == "range" else "nan"))
            hi = float(a.get("max", "100" if a["type"] == "range" else "nan"))
        except (ValueError, TypeError):
            return
        if math.isfinite(lo) and math.isfinite(hi) and -1e12 <= lo < hi <= 1e12:
            self.controls[name] = {"min": lo, "max": hi, "unit": unit}


def stage_manifest(source: str) -> dict:
    parser = _Controls()
    try:
        parser.feed(source)
        parser.close()
    except (ValueError, AssertionError):
        return {"controls": {}, "orbit": False}
    for key in parser.duplicates:
        parser.controls.pop(key, None)
    for key in parser.duplicate_outputs:
        parser.outputs.pop(key, None)
    manifest = {
        "controls": dict(list(parser.controls.items())[:16]),
        "orbit": parser.orbit,
    }
    if parser.outputs:
        manifest["outputs"] = dict(list(parser.outputs.items())[:16])
    return manifest


def validated_teaching(raw: object) -> dict | None:
    """Bound untrusted preflight output before exposing it to the independent reviewer."""
    if not isinstance(raw, dict):
        return None
    questions = raw.get("questions")
    intro = raw.get("intro", "")
    tags = raw.get("registrations", "")
    if (
        not isinstance(questions, dict)
        or len(questions) > 16
        or not isinstance(intro, str)
        or len(intro) > 600
        or not isinstance(tags, str)
        or len(tags) > 12000
    ):
        return None
    guides = raw.get("guides", [])
    if (
        not isinstance(guides, list)
        or len(guides) > 32
        or any(not isinstance(item, str) or len(item) > 600 for item in guides)
    ):
        return None
    total = len(intro) + sum(map(len, guides))
    for key, steps in questions.items():
        if (
            not isinstance(key, str)
            or not re.fullmatch(r"[\w.:-]{1,64}", key)
            or not isinstance(steps, list)
            or not 1 <= len(steps) <= 64
        ):
            return None
        for step in steps:
            if not isinstance(step, dict) or step.keys() - {"text", "wait", "progress"}:
                return None
            text = step.get("text")
            if (
                not isinstance(text, str)
                or not text.strip()
                or len(text) > 600
                or type(step.get("wait")) is not bool
            ):
                return None
            total += len(text)
            if "progress" in step and (
                type(step["progress"]) not in (float, int)
                or not 0 <= step["progress"] <= 1
            ):
                return None
    if total > 6000:
        return None
    manifest = stage_manifest(tags)
    return {
        "questions": questions,
        "guides": guides if any(guides) else [],
        "intro": intro,
        "controls": manifest["controls"],
        "outputs": manifest.get("outputs", {}),
    }
