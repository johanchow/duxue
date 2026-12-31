"""Own a single adult turn's products, pending jobs and partial results."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from hashlib import sha256
from typing import Any

from fastapi import HTTPException

from app.application.services.creative.creative_photos import PhotoUnavailable
from app.application.services.workspace.fragments import collect

_COURSEWARE_REVISED_TEXT = "已开始修订当前交互课件，完成后会自动更新版本。"


@dataclass(kw_only=True)
class TurnArtifacts:
    owner: str
    message: str
    attachments: list[str]
    previous: dict | None
    materials: Any
    create_courseware: Callable | None
    revise_courseware: Callable | None
    active_artifact: dict | None
    requested_skills: tuple[str, ...]
    command_scope: str | None
    allow_batch_grading: bool
    fragments: dict = field(default_factory=dict)
    documents: list[Any] = field(default_factory=list)
    document_targets: list[str | None] = field(default_factory=list)
    completed_steps: list[dict] = field(default_factory=list)
    executed_skills: list[str] = field(default_factory=list)
    recommend_courseware: bool = False
    courseware_prompt: str | None = None
    courseware_id: str | None = None
    courseware_revision_id: str | None = None
    grading_request: str | None = None
    domain_reply: dict | None = None
    summary_content: str | None = None
    partial_failure_note: str | None = None
    first_failure: Exception | None = None

    def merged_previous(self) -> dict[str, Any]:
        merged = dict(self.previous or {})
        if self.completed_steps:
            merged["completed_steps"] = list(self.completed_steps)
        return merged

    def execute(self, args, _context):
        from app.application.services.workspace import education_workspace as ws
        from app.application.commands.workspace_documents import honest

        target_skill = args["skill_id"]
        sub_goal = args.get("sub_goal") or self.message
        if self.materials is not None and target_skill != "edu.interactive_courseware":
            sub_goal = self.materials.include(sub_goal)
        step_attachments = (
            list(args["attachment_keys"]) if "attachment_keys" in args else list(self.attachments)
        )
        if target_skill == "edu.interactive_courseware" and (
            self.create_courseware is not None or self.revise_courseware is not None
        ):
            can_revise_active = (
                self.revise_courseware is not None
                and isinstance(self.active_artifact, dict)
                and self.active_artifact.get("artifact_type") == "interactive_courseware"
                and bool(self.active_artifact.get("artifact_id"))
                and isinstance(self.active_artifact.get("base_version_no"), int)
                and isinstance(self.active_artifact.get("expected_state_revision"), int)
                and not step_attachments
                and "edu.interactive_courseware" not in self.requested_skills
                and args.get("action") != "create"
            )
            if can_revise_active:
                from app.contexts.tutoring.domain.mentor_courseware import (
                    CoursewareDomainError,
                )

                try:
                    rev = self.revise_courseware(
                        courseware_id=str(self.active_artifact["artifact_id"]),
                        instruction=(self.message or sub_goal).strip()[:1200],
                        base_version_no=int(self.active_artifact["base_version_no"]),
                        expected_state_revision=int(self.active_artifact["expected_state_revision"]),
                        target_step_id=self.active_artifact.get("target_anchor_id"),
                    )
                except CoursewareDomainError as exc:
                    self.domain_reply = {"content": exc.message, "mode": "guardian_explain"}
                    self.summary_content = exc.message
                    return {"completed": False, "error": exc.code, "message": exc.message}
                except Exception as exc:
                    if self.completed_steps:
                        self.partial_failure_note = "已完成前置产物，后续步骤暂不可用，可稍后重试。"
                        return {"completed": False, "partial_failure": True}
                    self.first_failure = exc
                    raise
                self.courseware_id = str(rev["courseware_id"])
                self.courseware_revision_id = str(rev["revision_id"])
                self.courseware_prompt = (self.message or sub_goal).strip()[:240]
                self.summary_content = _COURSEWARE_REVISED_TEXT
                self.executed_skills.append(target_skill)
                summary = {
                    "kind": "interactive_courseware",
                    "courseware_id": self.courseware_id,
                    "revision_id": self.courseware_revision_id,
                    "generation_status": "revising",
                    "prompt": self.courseware_prompt,
                }
                self.completed_steps.append(
                    {
                        "step": len(self.completed_steps) + 1,
                        "skill_id": target_skill,
                        "status": "completed",
                        "summary": summary,
                    }
                )
                return {"completed": True, "summary": summary}

            if self.create_courseware is not None:
                try:
                    cid = self.create_courseware(prompt_text=sub_goal, attachment_keys=step_attachments)
                except Exception as exc:
                    if self.completed_steps:
                        self.partial_failure_note = "已完成前置产物，后续步骤暂不可用，可稍后重试。"
                        return {"completed": False, "partial_failure": True}
                    self.first_failure = exc
                    raise
                self.courseware_id = cid
                self.courseware_prompt = sub_goal
                self.executed_skills.append(target_skill)
                summary = {
                    "kind": "interactive_courseware",
                    "courseware_id": cid,
                    "generation_status": "drafting",
                    "prompt": sub_goal[:240],
                }
                self.completed_steps.append(
                    {
                        "step": len(self.completed_steps) + 1,
                        "skill_id": target_skill,
                        "status": "completed",
                        "summary": summary,
                    }
                )
                return {"completed": True, "summary": summary}
        try:
            merged_prev = {**self.merged_previous(), "original_request": self.message}
            if args.get("tool_results"):
                merged_prev = {
                    **merged_prev,
                    "tool_results": list(args["tool_results"]),
                }
            retrieval_ctx = _context.extras.get("retrieval_context") if _context else None
            if retrieval_ctx is not None:
                downstream_sources = retrieval_ctx.assemble_downstream_sources()
                if downstream_sources:
                    merged_prev["retrieved_sources"] = downstream_sources
            if self.fragments and target_skill == "edu.creative_studio":
                merged_prev["available_fragments"] = [
                    item.describe(ref) for ref, item in self.fragments.items()
                ]
                _context = replace(
                    _context, extras={**_context.extras, "turn_fragments": dict(self.fragments)}
                )
            if self.command_scope and target_skill == "edu.creative_studio":
                identity = [
                    self.command_scope,
                    target_skill,
                    sub_goal.strip(),
                    step_attachments,
                    self.active_artifact,
                    bool(args.get("intermediate_only")),
                ]
                step_id = sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
                _context = replace(_context, extras={**_context.extras, "step_id": step_id})
            if (
                self.allow_batch_grading
                and target_skill == "edu.worksheet_review"
                and len(step_attachments) >= 3
                and step_attachments == list(self.attachments)
                and not args.get("target_artifact_id")
                and not args.get("intermediate_only")
                and not self.documents
                and not self.courseware_id
                and len(self.requested_skills) <= 1
            ):
                self.grading_request = sub_goal
                self.summary_content = f"已收到 {len(step_attachments)} 页作业，正在逐页批改。"
                self.domain_reply = {"content": self.summary_content, "grading_status": "pending"}
                return {"completed": False, "delivery_status": "pending"}
            doc = ws.build_document(
                owner=self.owner,
                content=sub_goal,
                keys=step_attachments,
                skill=target_skill,
                previous=merged_prev,
                **({"tool_context": _context} if target_skill == "edu.creative_studio" else {}),
            )
            if not honest("write", doc):
                raise HTTPException(422, "无法交付尚未核验的产物")
        except PhotoUnavailable as error:
            self.domain_reply = error.reply()
            self.first_failure = error
            self.partial_failure_note = self.domain_reply["content"]
            return {"completed": False, "delivery_status": "not_completed"}
        except Exception as exc:
            if self.documents or self.courseware_id or self.recommend_courseware:
                self.partial_failure_note = "已完成前置产物，后续步骤暂不可用，可稍后重试。"
                return {"completed": False, "partial_failure": True}
            self.first_failure = exc
            raise
        if not args.get("intermediate_only"):
            dup_title = any(
                existing.kind == doc.kind and existing.title.strip() == doc.title.strip()
                for existing in self.documents
            )
            if not dup_title:
                self.documents.append(doc)
                self.document_targets.append(args.get("target_artifact_id"))
        self.executed_skills.append(target_skill)
        self.fragments.update(collect(doc, target_skill, len(self.completed_steps) + 1, self.owner))
        summary = ws.summarize_document(doc)
        self.completed_steps.append(
            {
                "step": len(self.completed_steps) + 1,
                "skill_id": target_skill,
                "sub_goal": sub_goal.strip(),
                "intermediate_only": bool(args.get("intermediate_only")),
                "status": "completed",
                "summary": summary,
            }
        )
        return {"completed": True, "summary": summary}
