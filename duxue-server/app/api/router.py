"""API router assembly.

Route modules are registered here so the ASGI bootstrap has one stable import
target.  Existing paths are intentionally unchanged during the structural
migration.
"""

from fastapi import APIRouter

from app.api.v1 import (
    agent,
    tasks,
    agent_admin,
    artifacts,
    observation,
    behavior,
    companion,
    conversations,
    creative_works,
    device_ingestion,
    evaluation,
    gateway_ingestion,
    guardian_courseware,
    guardian_experience,
    identity,
    live_talk,
    guardian_members,
    study,
    system,
    tutoring_evidence,
)

router = APIRouter()
for context_router in (
    system.router,
    agent.router,
    tasks.router,
    artifacts.router,
    observation.router,
    agent_admin.router,
    identity.router,
    live_talk.router,
    live_talk.callbacks,
    guardian_members.router,
    device_ingestion.router,
    gateway_ingestion.router,
    study.router,
    evaluation.router,
    tutoring_evidence.router,
    companion.router,
    conversations.router,
    creative_works.router,
    guardian_courseware.router,
    guardian_experience.router,
    behavior.router,
):
    router.include_router(context_router)

__all__ = ["router"]
