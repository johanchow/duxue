"""The tutoring search protocol shares its input with the education tool."""

from copy import deepcopy

from app.application.tools.atomic.search import handle_web_search

TOOL = "tutoring.web_search"
FILE = f"tools/{TOOL}.json"
CONTRACT = {
    "id": TOOL,
    "kind": "tool",
    "access": "read",
    "handler_id": TOOL,
    "input_schema": deepcopy(handle_web_search.tool_spec["input_schema"]),
    "output_schema": {
        "type": "object",
        "required": ["status"],
        "properties": {"status": {"type": "string"}},
        "additionalProperties": True,
    },
}

PHOTO_CHECKS = ("learning_related", "age_appropriate", "caption_supported")
PHOTO_REVIEW = {
    "type": "object",
    "properties": {
        "observation": {"type": "string", "minLength": 1, "maxLength": 160},
        **{name: {"type": "boolean"} for name in PHOTO_CHECKS},
    },
    "required": ["observation", *PHOTO_CHECKS],
    "additionalProperties": False,
}


def upgraded_contracts(base):
    gate_file = "gates/tutoring.visual-leak-judge.json"
    visual_gate = deepcopy(base[gate_file])
    visual_gate["accepts_images"] = True
    visual_gate["provider_output_schema"]["properties"]["photo_review"] = PHOTO_REVIEW
    return {FILE: CONTRACT, gate_file: visual_gate}
