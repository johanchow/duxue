"""Publish only independent checks of this student's selected submission."""

from uuid import UUID, uuid5

from app.infrastructure.messaging.outbox import publish_learning_fact


def publish_step_checks(db, *, ward_id, message, review):
    if review is None or review.conclusion == "not_checking":
        return
    current = {image["ref"] for image in message.media_urls}
    for index, item in enumerate(review.questions):
        status = item._calculation_status
        if item.image_ref not in current or status not in {"equal", "not_equal"}:
            continue
        # Two readings of one location may disagree. Keep both source identities.
        step = uuid5(UUID(message.id), f"{item.image_ref}:{item.location}")
        publish_learning_fact(
            db,
            ward_id=ward_id,
            source_type="step_check",
            source_id=str(uuid5(step, str(index))),
            event_type="tutoring.step_checked",
            occurred_at=message.created_at,
            scope={
                "message_id": message.id,
                "step_id": str(step),
                "kind": "transcribed_calculation",
            },
            payload={"verdict": "verified" if status == "equal" else "rejected"},
        )
