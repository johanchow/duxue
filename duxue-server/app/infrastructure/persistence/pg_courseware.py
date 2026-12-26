from datetime import datetime, timezone
from hashlib import sha256
import json

from sqlalchemy import and_, delete, func, insert, or_, select, update
from sqlalchemy.exc import IntegrityError

from app.contexts.tutoring.domain.mentor_courseware import (
    CoursewareConflictError,
    CoursewareVersion,
    MentorCourseware,
)
from app.infrastructure.persistence.artifact_tables import artifacts as root
from app.infrastructure.persistence.artifact_tables import receipts, versions
from app.infrastructure.persistence.database import engine
from app.infrastructure.persistence.models import ConversationThread, GuardianConversationTurn


def live(now):
    return or_(
        root.c.retention_status == "saved",
        root.c.expires_at.is_(None),
        root.c.expires_at > now,
    )


def _queue_production(conn, courseware_id, dispatch):
    from app.infrastructure.persistence.models import OutboxEvent

    if dispatch is not None:
        conn.execute(insert(OutboxEvent).values(
            aggregate_type="InteractiveCourseware", aggregate_id=str(courseware_id),
            event_type="CoursewareProductionRequested.v1", payload=dispatch,
        ))


class PgCoursewareRepository:
    def __init__(self, db=engine, legacy=None):
        self.legacy = legacy
        self.db = db

    def _read(self, predicate):
        # Hold a shared root lock so snapshots and receipts belong to the
        # exact revision returned to the caller under READ COMMITTED.
        stmt = select(
            root.c.artifact_id,
            root.c.payload,
            root.c.branch,
            root.c.cursor,
            root.c.state_revision,
            root.c.updated_at,
            root.c.expires_at,
        ).where(
            root.c.artifact_type == "interactive_courseware",
            func.coalesce(root.c.payload["owner_role"].as_string(), "guardian") != "ward",
            predicate,
            live(datetime.now(timezone.utc)),
        )
        with self.db.begin() as conn:
            row = conn.execute(stmt.with_for_update(read=True)).one_or_none()
            if row is None:
                return None
            snapshots = dict(
                conn.execute(
                    select(versions.c.version_no, versions.c.payload).where(
                        versions.c.artifact_id == row.artifact_id,
                        versions.c.version_no.in_(row.branch),
                    )
                ).all()
            )
            commands = dict(row.payload.get("processed_command_ids", {}))
            commands.update(
                conn.execute(
                    select(receipts.c.command_id, receipts.c.result).where(
                        receipts.c.artifact_id == row.artifact_id
                    )
                ).all()
            )
        courseware = MentorCourseware.from_dict(
            dict(
                row.payload,
                cursor=row.cursor,
                state_revision=row.state_revision,
                versions=[snapshots[number] for number in row.branch],
                processed_command_ids=commands,
            )
        )
        courseware.updated_at = row.updated_at.isoformat()
        courseware.expires_at = row.expires_at.isoformat() if row.expires_at else None
        return courseware

    def get(self, courseware_id):
        return self._read(root.c.artifact_id == courseware_id) or (
            self.legacy.get(courseware_id) if self.legacy else None
        )

    def historical_version(self, courseware_id, number):
        with self.db.connect() as conn:
            payload = conn.scalar(select(versions.c.payload).where(
                versions.c.artifact_id == courseware_id, versions.c.version_no == number,
            ))
        return CoursewareVersion.from_dict(payload) if payload else None

    def get_by_create_command(self, guardian_id, command_id):
        return self._read(
            and_(root.c.owner_id == guardian_id, root.c.command_id == command_id)
        )

    def create(self, courseware, *, command_id, dispatch=None):
        now = datetime.now(timezone.utc)
        try:
            with self.db.begin() as conn:
                conn.execute(
                    insert(root).values(
                        artifact_id=courseware.courseware_id,
                        artifact_type="interactive_courseware",
                        owner_id=courseware.guardian_id,
                        owner_role="guardian",
                        container_kind="interactive_stage",
                        command_id=command_id,
                        title="",
                        photos=[],
                        branch=[],
                        cursor=-1,
                        retention_status="temporary",
                        state_revision=courseware.state_revision,
                        payload=courseware.to_dict(),
                        updated_at=now,
                        expires_at=None,
                    )
                )
                _queue_production(conn, courseware.courseware_id, dispatch)
        except IntegrityError:
            winner = self.get_by_create_command(courseware.guardian_id, command_id)
            if winner is None:
                raise
            if (
                winner.material_refs != courseware.material_refs
                or winner.prompt_text != courseware.prompt_text
                or winner.attachment_keys != courseware.attachment_keys
            ):
                raise CoursewareConflictError(
                    "idempotency_payload_mismatch", "重复请求的题目不同"
                ) from None
            return winner

    def save_cas(self, courseware, *, expected_state_revision, photos=None, dispatch=None):
        now = datetime.now(timezone.utc)
        payload = courseware.to_dict()
        chain = payload.pop("versions")
        commands = payload.pop("processed_command_ids")
        baseline = courseware.current_baseline
        payload["question_text"] = (
            baseline.stem_text if baseline else ""
        ) or courseware.prompt_text
        cid = courseware.courseware_id
        predicate = and_(
            root.c.artifact_type == "interactive_courseware",
            root.c.artifact_id == cid,
            root.c.state_revision == expected_state_revision,
            live(now),
        )
        with self.db.begin() as conn:
            if courseware.retention_status == "deleted":
                res = conn.execute(delete(root).where(predicate))
            else:
                values = dict(
                    payload=payload,
                    branch=[v["version_no"] for v in chain],
                    cursor=courseware.cursor,
                    title=courseware.display_title,
                    retention_status=courseware.retention_status,
                    state_revision=courseware.state_revision,
                    updated_at=now,
                    expires_at=None,
                )
                if photos is not None:
                    values["photos"] = photos
                res = conn.execute(update(root).where(predicate).values(**values))
            if res.rowcount != 1:
                if self.legacy and self.legacy.get(cid):
                    if courseware.retention_status != "temporary":
                        raise CoursewareConflictError(
                            "legacy_courseware", "请重新生成此旧课件后保存"
                        )
                    self.legacy.save_cas(
                        courseware, expected_state_revision=expected_state_revision
                    )
                    return
                raise CoursewareConflictError(
                    "revision_base_changed", "课件已过期或已更新"
                )
            if courseware.retention_status == "deleted":
                return
            _queue_production(conn, cid, dispatch)
            recorded = set(
                conn.execute(
                    select(receipts.c.command_id).where(receipts.c.artifact_id == cid)
                ).scalars()
            )
            for command_id, result in commands.items():
                if command_id not in recorded:
                    _record_revision_request(conn, courseware, result)
                    digest = sha256(
                        json.dumps(result, sort_keys=True, ensure_ascii=False).encode()
                    ).hexdigest()
                    conn.execute(
                        insert(receipts).values(
                            artifact_id=cid,
                            command_id=command_id,
                            digest=digest,
                            result=result,
                        )
                    )
            _record_revision_outcome(conn, courseware)
            scope = versions.c.artifact_id == cid
            existing = set(
                conn.execute(select(versions.c.version_no).where(scope)).scalars()
            )
            for v in chain:
                if v["version_no"] not in existing:
                    conn.execute(
                        insert(versions).values(
                            artifact_id=cid, version_no=v["version_no"], payload=v
                        )
                    )

    def expire_temporary(self):
        with self.db.begin() as conn:
            return conn.execute(
                delete(root).where(
                    root.c.retention_status == "temporary",
                    root.c.expires_at.isnot(None),
                    root.c.expires_at <= datetime.now(timezone.utc),
                )
            ).rowcount

    def list_saved(self, guardian_id, before=None, limit=30):
        stmt = select(
            root.c.artifact_id.label("courseware_id"),
            root.c.title,
            func.coalesce(
                root.c.payload["question_text"].as_string(),
                root.c.payload["prompt_text"].as_string(),
            ).label("question_text"),
            root.c.updated_at,
            root.c.state_revision,
            root.c.payload["thumbnail"].as_string().label("thumbnail"),
            root.c.payload["subject"].as_string().label("subject"),
        ).where(
            root.c.artifact_type == "interactive_courseware",
            root.c.owner_id == guardian_id,
            root.c.retention_status == "saved",
        )
        if before:
            date, cid = before
            stmt = stmt.where(
                or_(
                    root.c.updated_at < date,
                    and_(root.c.updated_at == date, root.c.artifact_id < cid),
                )
            )
        with self.db.connect() as conn:
            return [
                dict(r)
                for r in conn.execute(
                    stmt.order_by(
                        root.c.updated_at.desc(), root.c.artifact_id.desc()
                    ).limit(limit)
                ).mappings()
            ]

    def saved_photos(self, guardian_id, cid):
        with self.db.connect() as conn:
            return (
                conn.scalar(
                    select(root.c.photos).where(
                        root.c.artifact_id == cid,
                        root.c.owner_id == guardian_id,
                        root.c.retention_status == "saved",
                    )
                )
                or []
            )

def _revision_reply(courseware, *, status, base, version=None, content):
    artifact = {
        "artifact_id": str(courseware.courseware_id),
        "artifact_type": "interactive_courseware",
        "title": courseware.display_title,
        "delivery_status": status,
        "version": version.version_no if version else base,
    }
    if version is not None:
        artifact["verification_status"] = version.verification_status
    return {"content": content, "artifacts": [artifact]}


def _record_revision_request(conn, courseware, receipt):
    request = receipt.get("request") or {}
    thread_id = request.get("conversation_id") if receipt.get("op") == "revision" else None
    if not thread_id:
        return
    threads = ConversationThread.__table__
    turns = GuardianConversationTurn.__table__
    thread = conn.execute(select(
        threads.c.id, threads.c.version, threads.c.history_generation,
    ).where(
        threads.c.id == thread_id,
        threads.c.guardian_id == str(courseware.guardian_id),
        threads.c.deleted.is_(False),
    ).with_for_update()).one_or_none()
    if thread is None:
        raise CoursewareConflictError("conversation_unavailable", "对话不可用，请重新打开")
    position = thread.version + 1
    revision_id = receipt["revision_id"]
    conn.execute(update(threads).where(threads.c.id == thread.id).values(version=position))
    conn.execute(insert(turns).values(
        id=revision_id, thread_id=thread.id, command_id=revision_id,
        position=position, generation=thread.history_generation, mode="guardian_explain",
        content=request["instruction"], attachments=[], continuation={},
        reply=_revision_reply(
            courseware, status="revising", base=receipt["base_version_no"],
            content=f"正在修订 v{receipt['base_version_no']}。",
        ),
    ))


def _record_revision_outcome(conn, courseware):
    turns = GuardianConversationTurn.__table__
    for event in courseware.domain_events:
        payload = event.payload
        revision_id = payload.get("revision_id") or payload.get("discarded_revision_id")
        if not revision_id:
            continue
        if event.event_type == "CoursewareVersionPublished":
            version = courseware.current_version
            text = f"已从 v{version.parent_version_no} 修订至 v{version.version_no}。"
            reply = _revision_reply(
                courseware, status="ready", base=version.parent_version_no, version=version,
                content=text + (version.change_summary or ""),
            )
        elif event.event_type in {"CoursewareProductionFailed", "CoursewareCursorMoved"}:
            version = courseware.current_version
            reply = _revision_reply(
                courseware, status="failed", base=version.version_no, version=version,
                content=(
                    "本次修订未完成，已保留可用版本。"
                    if event.event_type == "CoursewareProductionFailed"
                    else "已切换版本，本次修订已取消。"
                ),
            )
            reply["failure_reason"] = payload.get("reason_code")
        else:
            continue
        conn.execute(update(turns).where(turns.c.id == revision_id).values(reply=reply))
