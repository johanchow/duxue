"""OpenAI-compatible wire schemas for the planner's authorized read tools."""

from __future__ import annotations

import json
from dataclasses import dataclass

from app.agent_runtime.read_batch import MAX_CALLS, ReadCall


def declarations(tool_ids, *, worksheet=False, submission_only=False):
    result = []
    if "recall_worksheet_review" in tool_ids:
        result.append(
            {
                "type": "function",
                "function": {
                    "name": "recall_worksheet_review",
                    "description": "学生只追问刚核对的一页是否全部正确、对错数量时单独调用。读取上次已审核结果，无需重读图片。新题、要求讲解或改正时不用。",
                    "parameters": {
                        "type": "object",
                        "properties": {},
                        "additionalProperties": False,
                    },
                },
            }
        )
    if "web.search" in tool_ids:
        if "web.fetch" in tool_ids:
            from app.application.tools.atomic.search import handle_web_search

            schema = dict(handle_web_search.tool_spec["input_schema"])
            props = dict(schema.get("properties") or {})
            props["teaching_policy"] = {"enum": ["standard", "homework", "pronunciation"]}
            schema["properties"] = props
            schema["required"] = list(schema.get("required") or ())
            desc = (
                "检索公开网页或图片。对盘点/调研类请求，强烈建议填 query_groups（3-5组多角度关键词并发扇出）+"
                "time_range（day/week/month/year）+ count=10；可用 allowed_domains 定向权威站。"
                "每条网页结果返回 source_ref，可交由 web_fetch 读取完整正文。"
            )
        else:
            from app.agent_specs.education_workspace import SearchStep

            schema = SearchStep.model_json_schema()
            schema["properties"]["teaching_policy"] = {
                "enum": ["standard", "homework", "pronunciation"]
            }
            schema["required"].append("teaching_policy")
            desc = "独立调用，检索公开网页或图片。按本轮真实教学场景填写 teaching_policy，成人填 standard。"
        result.append(
            {
                "type": "function",
                "function": {
                    "name": "web_search",
                    "parameters": schema,
                    "description": desc + (
                        "稳定常识无需默认联网。需核对精确原文、时效性事实或关键依据冲突时，按需查证，"
                        "优先原始发布机构、教材出版方或科研机构。只提交公开知识问题，不含个人信息或整道作业。"
                        "核对来源、日期、适用条件与具体结论，摘要不足或证据冲突时说明存疑，不能声称已核实。"
                    ),
                },
            }
        )
    if "web.fetch" in tool_ids:
        from app.application.tools.atomic.web_fetch import handle_web_fetch

        result.append(
            {
                "type": "function",
                "function": {
                    "name": "web_fetch",
                    "parameters": handle_web_fetch.tool_spec["input_schema"],
                    "description": (
                        "抓取并读取公开网页 HTML 或公开文字 PDF 的完整正文（支持并发一次调用多个 url，最多4个）。"
                        "传 url 首次抓取；若返回 has_more=true，可传 source_ref 与 offset 分段无损续读（不重复扣抓取预算）。"
                    ),
                },
            }
        )
    if "pronounce" in tool_ids:
        from app.agent_specs.pronunciation import PronunciationCall

        result.append(
            {
                "type": "function",
                "function": {
                    "name": "pronounce",
                    "parameters": PronunciationCall.model_json_schema(),
                    "description": "独立提交发音教学卡和简短引导正文。仅使用获准朗读的原文。",
                },
            }
        )
    for name, source, prop, item, maximum, description in (
        (
            "math_compute_batch",
            "math.compute",
            "expressions",
            {"type": "string", "minLength": 1, "maxLength": 256},
            20,
            "逐项复算数学表达式，按输入顺序返回。",
        ),
        (
            "image_inspect_regions",
            "image.inspect_crop",
            "regions",
            {
                "type": "object",
                "required": ["image_ref", "box"],
                "additionalProperties": False,
                "properties": {
                    "image_ref": {"type": "integer", "minimum": 0},
                    "box": {
                        "type": "array",
                        "items": {"type": "number"},
                        "minItems": 4,
                        "maxItems": 4,
                    },
                },
            },
            4,
            "批量放大当前图片区域，image_ref 为从 0 起的图片下标，box 为归一化坐标。",
        ),
    ):
        if source in tool_ids and not submission_only:
            result.append(
                {
                    "type": "function",
                    "function": {
                        "name": name,
                        "description": description,
                        "parameters": {
                            "type": "object",
                            "additionalProperties": False,
                            "properties": {
                                prop: {
                                    "type": "array",
                                    "items": item,
                                    "minItems": 1,
                                    "maxItems": maximum,
                                }
                            },
                            "required": [prop],
                        },
                    },
                }
            )
    if worksheet and "math.compute" in tool_ids:
        from app.agent_specs.worksheet_review import MixedPage

        result.append(
            {
                "type": "function",
                "function": {
                    "name": "check_written_page",
                    "description": (
                        "学生展示已写完作答的作业图片并要求核对对错时单独调用。"
                        "按原图真实可见内容提交：纯算式可填 written（仅数值、算符与等式步骤，由计算器复算），"
                        "其余已答题填 responses（含原题 task、可见作答 submitted、核对依据 basis 与初判 verdict），"
                        "written 与 responses 至少填一项。禁止代填或猜测，空白题只计入 total，"
                        "读不清的题号列入 unreadable，已能明确部分正确但缺必要步骤标 partial，复杂或存疑题标 uncertain。positions 逐题给出题号和整题 bbox，按原图左上至右下 [x1,y1,x2,y2] 归一化到 0..1，无法可靠定位则省略。仅在作答有明确证据时填 check 自检方向（单位、符号、进退位、运算顺序、步骤、材料依据、题目范围），不推测错因。"
                    ),
                    "parameters": MixedPage.model_json_schema(),
                },
            }
        )
    return tuple(result)


class NativeToolValidationError(ValueError):
    """Raised when a model emits a native tool call with invalid arguments."""

    def __init__(self, tool_name: str, detail: str):
        self.tool_name = tool_name
        self.detail = detail
        super().__init__(f"invalid native arguments for {tool_name}: {detail}")


def decode_calls(raw, tools):
    from jsonschema import Draft202012Validator

    schemas = {t["function"]["name"]: t["function"]["parameters"] for t in tools}
    calls, ids = [], set()
    for request in raw:
        name = request.function.name
        if not request.id or request.id in ids or name not in schemas:
            raise ValueError("unexpected function call")
        ids.add(request.id)
        try:
            args = json.loads(request.function.arguments)
        except json.JSONDecodeError as exc:
            raise NativeToolValidationError(name, f"JSON 解析失败: {exc.msg}") from exc
        validator = Draft202012Validator(schemas[name])
        errors = sorted(validator.iter_errors(args), key=lambda e: list(e.path))
        if errors:
            first = errors[0]
            path = ".".join(str(p) for p in first.path) or "<root>"
            raise NativeToolValidationError(name, f"{path}: {first.message}")
        if name == "check_written_page" and not args.get("written") and not args.get("responses"):
            raise NativeToolValidationError(
                name, "written 和 responses 至少填写一项已作答内容"
            )
        if name in {
            "check_written_page",
            "web_search",
            "pronounce",
            "recall_worksheet_review",
            "memory_open_pages",
        }:
            if len(raw) != 1:
                raise NativeToolValidationError(
                    name, "该工具必须单独调用，一次只能提交 1 个调用"
                )
            return (ReadCall(request.id, name, args),)
        if name == "web_fetch":
            if not args.get("url") and not args.get("source_ref"):
                raise NativeToolValidationError(name, "url 和 source_ref 至少填写一项")
            calls.append(ReadCall(request.id, "web.fetch", args))
        elif name == "math_compute_batch":
            for i, expr in enumerate(args["expressions"]):
                calls.append(
                    ReadCall(
                        f"{request.id}:{i}",
                        "math.compute",
                        {"op": "evaluate", "expression": expr},
                    )
                )
        else:
            for i, region in enumerate(args["regions"]):
                calls.append(
                    ReadCall(
                        f"{request.id}:{i}",
                        "image.inspect_crop",
                        {**region, "image_ref": str(region["image_ref"])},
                    )
                )
        if (
            len(calls) > MAX_CALLS
            or sum(c.tool_id == "image.inspect_crop" for c in calls) > 4
            or sum(c.tool_id == "web.fetch" for c in calls) > 4
            or sum(c.tool_id == "math.compute" for c in calls) > 20
        ):
            raise ValueError("native batch too large")
    return tuple(calls)


@dataclass(frozen=True)
class ReadBatch:
    calls: tuple[ReadCall, ...]
