from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import ClassVar

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.persistence.database import Base


def uid() -> str:
    return str(uuid.uuid4())


def now() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    type: Mapped[str] = mapped_column(String(20), index=True)
    ui_locale: Mapped[str | None] = mapped_column(String(20), nullable=True)
    timezone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Guardian(Base):
    __tablename__ = "user_guardians"
    __table_args__ = (CheckConstraint("role IN ('admin', 'guardian')", name="ck_guardian_role"),
        UniqueConstraint("phone", name="uq_guardian_phone"),
        CheckConstraint("email IS NOT NULL OR phone IS NOT NULL", name="ck_guardian_contact"),)
    id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    phone: Mapped[str | None] = mapped_column(String(16))
    email: Mapped[str | None] = mapped_column(String(255), unique=True, index=True)
    role: Mapped[str] = mapped_column(String(20), default="guardian")


class EmailAuthChallenge(Base):
    __tablename__ = "email_auth_challenges"

    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    email: Mapped[str] = mapped_column(String(255), index=True)
    code_hash: Mapped[str] = mapped_column(String(64))
    request_ip_hash: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EmailAuthFailure(Base):
    __tablename__ = "email_auth_failures"

    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    email: Mapped[str] = mapped_column(String(255), index=True)
    request_ip_hash: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Ward(Base):
    __tablename__ = "user_wards"
    id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    owner_guardian_id: Mapped[str | None] = mapped_column(ForeignKey("user_guardians.id"))
    display_name: Mapped[str] = mapped_column(String(100))
    history_generation: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    grade_stage: Mapped[str] = mapped_column(String(20), default="primary")
    curriculum: Mapped[str | None] = mapped_column(String(32), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    analysis_profile_id: Mapped[str | None] = mapped_column(ForeignKey("analysis_profiles.id"), nullable=True)


class GuardianWard(Base):
    __tablename__ = "guardian_ward_relations"
    __table_args__ = (UniqueConstraint("guardian_id", "ward_id"),)
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    guardian_id: Mapped[str] = mapped_column(ForeignKey("user_guardians.id"))
    ward_id: Mapped[str] = mapped_column(ForeignKey("user_wards.id"))


class GuardianWardInvite(Base):
    __tablename__ = "guardian_ward_invites"

    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    ward_id: Mapped[str] = mapped_column(ForeignKey("user_wards.id"), index=True)
    email: Mapped[str] = mapped_column(String(255), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    guardian_id: Mapped[str] = mapped_column(ForeignKey("user_guardians.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class WardRefreshToken(Base):
    __tablename__ = "ward_refresh_tokens"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    ward_id: Mapped[str] = mapped_column(ForeignKey("user_wards.id"), index=True)
    session_version: Mapped[int] = mapped_column(Integer)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class AnalysisProfile(Base):
    __tablename__ = "analysis_profiles"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    created_by: Mapped[str] = mapped_column(ForeignKey("user_guardians.id"))
    name: Mapped[str] = mapped_column(String(100))
    extra_observation_prompt: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class BehaviorLabelConfig(Base):
    __tablename__ = "behavior_label_configs"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    profile_id: Mapped[str] = mapped_column(ForeignKey("analysis_profiles.id"), index=True)
    label_name: Mapped[str] = mapped_column(String(100))
    field_prototypes: Mapped[dict] = mapped_column(JSON, default=dict)
    priority: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Device(Base):
    __tablename__ = "devices"
    __table_args__ = (UniqueConstraint("gateway_id", "camera_id", name="uq_device_gateway_camera"),)
    gateway_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    camera_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    assignment_revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    gateway_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    gateway_erased: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    ward_id: Mapped[str] = mapped_column(ForeignKey("user_wards.id"), index=True)
    device_type: Mapped[str] = mapped_column(String(30), default="android")
    device_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    status: Mapped[str] = mapped_column(String(20), default="offline")
    invite_code: Mapped[str | None] = mapped_column(String(6), nullable=True, index=True)
    invite_code_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    invite_failures: Mapped[int] = mapped_column(Integer, default=0)
    capture_interval_seconds: Mapped[int] = mapped_column(Integer, default=15)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    bound_server_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    bound_elapsed_realtime: Mapped[int | None] = mapped_column(Integer, nullable=True)


class Frame(Base):
    __tablename__ = "frames"
    __table_args__ = (UniqueConstraint("gateway_id", "gateway_frame_id", name="uq_frame_gateway_identity"),)
    gateway_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    assignment_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    gateway_frame_id: Mapped[str | None] = mapped_column(Uuid(as_uuid=False), nullable=True)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.id"), index=True)
    ward_id: Mapped[str] = mapped_column(ForeignKey("user_wards.id"), index=True)
    # Sparse camera captures can happen outside an explicit study session.
    study_session_id: Mapped[str | None] = mapped_column(ForeignKey("study_sessions.id"), nullable=True, index=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    oss_key: Mapped[str | None] = mapped_column(String(500), nullable=True, unique=True)
    analyzed: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    batch_id: Mapped[str | None] = mapped_column(ForeignKey("analysis_batches.id"), nullable=True)
    structured_fields: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    training_candidate: Mapped[bool] = mapped_column(Boolean, default=False)
    purge_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class GatewayUploadReservation(Base):
    __tablename__ = "gateway_upload_reservations"
    gateway_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    frame_id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"), index=True)
    oss_key: Mapped[str] = mapped_column(String(500), unique=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    purging: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class GatewayHealth(Base):
    __tablename__ = "gateway_health"
    gateway_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    boot_id: Mapped[str] = mapped_column(Uuid(as_uuid=False))
    sequence: Mapped[int] = mapped_column(Integer)
    retired_boots: Mapped[list] = mapped_column(JSON, default=list)
    cameras: Mapped[list] = mapped_column(JSON, default=list)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class CaptureAudit(Base):
    __tablename__ = "capture_audit"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    ward_id: Mapped[str] = mapped_column(ForeignKey("user_wards.id", ondelete="CASCADE"), index=True)
    aggregate_id: Mapped[str] = mapped_column(String(64))
    event_type: Mapped[str] = mapped_column(String(50))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FramePrediction(Base):
    __tablename__ = "frame_predictions"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    frame_id: Mapped[str] = mapped_column(ForeignKey("frames.id"), unique=True)
    behavior_label: Mapped[str] = mapped_column(String(100))
    confidence: Mapped[float] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(20), default="api")
    model_version: Mapped[str] = mapped_column(String(100), default="qwen3-vl-flash-2026-01-22")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AnalysisBatch(Base):
    __tablename__ = "analysis_batches"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    batch_date: Mapped[date] = mapped_column(Date)
    provider_batch_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="submitted")
    frame_count: Mapped[int] = mapped_column(Integer, default=0)
    fallback_used: Mapped[bool] = mapped_column(Boolean, default=False)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BehaviorSegment(Base):
    __tablename__ = "behavior_segments"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    ward_id: Mapped[str] = mapped_column(ForeignKey("user_wards.id"), index=True)
    study_session_id: Mapped[str | None] = mapped_column(ForeignKey("study_sessions.id"), nullable=True, index=True)
    report_date: Mapped[date] = mapped_column(Date, index=True)
    seg_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    seg_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    behavior_label: Mapped[str] = mapped_column(String(100))
    frame_count: Mapped[int] = mapped_column(Integer)
    confidence_avg: Mapped[float] = mapped_column(Float)


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (UniqueConstraint("ward_id", "report_date"),)
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    ward_id: Mapped[str] = mapped_column(ForeignKey("user_wards.id"), index=True)
    report_date: Mapped[date] = mapped_column(Date, index=True)
    total_seconds: Mapped[int] = mapped_column(Integer, default=0)
    label_breakdown: Mapped[dict] = mapped_column(JSON, default=dict)
    timeline_json: Mapped[list] = mapped_column(JSON, default=list)
    profile_changed: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(30), default="ready")
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


# The daily-story tables deliberately keep the plan and its execution separate:
# guardians can supply work, but only a ward session can confirm/execute it.
class WardCredential(Base):
    __tablename__ = "ward_credentials"
    ward_id: Mapped[str] = mapped_column(ForeignKey("user_wards.id"), primary_key=True)
    session_version: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class WardInvite(Base):
    __tablename__ = "ward_invites"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    ward_id: Mapped[str] = mapped_column(ForeignKey("user_wards.id"), index=True)
    code: Mapped[str] = mapped_column(String(8), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

class Task(Base):
    """A task exists once. schedule_id is set only while status is scheduled."""
    __tablename__ = "tasks"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    ward_id: Mapped[str] = mapped_column(ForeignKey("user_wards.id"), index=True)
    schedule_id: Mapped[str | None] = mapped_column(ForeignKey("daily_schedules.id"), nullable=True, index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    __mapper_args__: ClassVar[dict] = {"version_id_col": version}
    title: Mapped[str] = mapped_column(String(300))
    details: Mapped[str | None] = mapped_column(Text, nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    position: Mapped[int | None] = mapped_column(Integer, nullable=True)
    planned_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_kind: Mapped[str | None] = mapped_column(String(30), nullable=True)
    duration_source: Mapped[str | None] = mapped_column(String(30), nullable=True)
    end_reminder_mode: Mapped[str | None] = mapped_column(String(20), nullable=True)
    source: Mapped[str] = mapped_column(String(20), default="guardian")
    status: Mapped[str] = mapped_column(String(20), default="pool")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class DailySchedule(Base):
    __tablename__ = "daily_schedules"
    __table_args__ = (UniqueConstraint("ward_id", "schedule_date"),)
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    ward_id: Mapped[str] = mapped_column(ForeignKey("user_wards.id"), index=True)
    schedule_date: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(20), default="draft")
    version: Mapped[int] = mapped_column(Integer, default=1)
    items: Mapped[list] = mapped_column(JSON, default=list)
    history: Mapped[list] = mapped_column(JSON, default=list)
    __mapper_args__: ClassVar[dict] = {"version_id_col": version, "version_id_generator": False}
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

class Sprint(Base):
    __tablename__ = "study_sprints"
    __table_args__ = (
        CheckConstraint("target_seconds > 0", name="ck_sprint_positive_duration"),
        CheckConstraint("elapsed_seconds >= 0 AND elapsed_seconds <= target_seconds", name="ck_sprint_elapsed"),
        CheckConstraint("status IN ('ready','active','paused','elapsed','ended','cancelled')", name="ck_sprint_status"),
        Index("uq_sprint_live_ward", "ward_id", unique=True,
              postgresql_where=text("status IN ('active','paused')"),
              sqlite_where=text("status IN ('active','paused')")),
    )
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    ward_id: Mapped[str] = mapped_column(ForeignKey("user_wards.id"), index=True)
    task_id: Mapped[str | None] = mapped_column(ForeignKey("tasks.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    study_session_id: Mapped[str | None] = mapped_column(ForeignKey("study_sessions.id"), nullable=True)
    topic: Mapped[str] = mapped_column(String(300))
    target_seconds: Mapped[int] = mapped_column(Integer)
    elapsed_seconds: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="ready")
    planned_start_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    active_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    end_reason: Mapped[str | None] = mapped_column(String(30), nullable=True)
    intervals: Mapped[list] = mapped_column(JSON, default=list)
    notice_claimed: Mapped[bool] = mapped_column(Boolean, default=False)
    version: Mapped[int] = mapped_column(Integer, default=1)
    __mapper_args__: ClassVar[dict] = {"version_id_col": version}


class SprintCommand(Base):
    __tablename__ = "study_sprint_commands"
    __table_args__ = (UniqueConstraint("ward_id", "command_id", name="uq_sprint_command"),)
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    ward_id: Mapped[str] = mapped_column(ForeignKey("user_wards.id"), index=True)
    command_id: Mapped[str] = mapped_column(String(100))
    fingerprint: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict] = mapped_column(JSON)


class StudySession(Base):
    __tablename__ = "study_sessions"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    ward_id: Mapped[str] = mapped_column(ForeignKey("user_wards.id"), index=True)
    # A session belongs either to a confirmed plan item or an assignment that
    # has not yet entered a plan.  Keeping the source explicit lets Ward start
    # a task from either part of the v3 home page without silently changing
    # their plan.
    task_id: Mapped[str | None] = mapped_column(ForeignKey("tasks.id"), index=True, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    active_seconds: Mapped[int] = mapped_column(Integer, default=0)
    pause_count: Mapped[int] = mapped_column(Integer, default=0)
    last_activity_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    completion_reason: Mapped[str | None] = mapped_column(String(30), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="active")

class StudySessionInterval(Base):
    __tablename__ = "study_session_intervals"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    study_session_id: Mapped[str] = mapped_column(ForeignKey("study_sessions.id"), index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    end_reason: Mapped[str | None] = mapped_column(String(20), nullable=True)
    active_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class StartCueRecord(Base):
    """一张到点开始邀请。同一 Ward 同时至多一张未关闭记录。"""

    __tablename__ = "start_cues"
    __table_args__ = (
        Index(
            "uq_open_start_cue_ward",
            "ward_id",
            unique=True,
            postgresql_where=text("status IN ('pending','held','ready','presented')"),
            sqlite_where=text("status IN ('pending','held','ready','presented')"),
        ),
    )
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    ward_id: Mapped[str] = mapped_column(ForeignKey("user_wards.id"), index=True)
    due_task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), index=True)
    schedule_id: Mapped[str] = mapped_column(ForeignKey("daily_schedules.id"), index=True)
    schedule_version: Mapped[int] = mapped_column(Integer)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    earlier_task_ids: Mapped[list] = mapped_column(JSON, default=list)
    current_session_id: Mapped[str | None] = mapped_column(ForeignKey("study_sessions.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    scene_label: Mapped[str | None] = mapped_column(String(32), nullable=True)
    gap_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    snooze_count: Mapped[int] = mapped_column(Integer, default=0)
    snoozed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    actions: Mapped[list] = mapped_column(JSON, default=list)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class TutoringSession(Base):
    """A bounded AI dialogue inside a study session; a session may have no dialogue."""
    __tablename__ = "tutoring_sessions"
    __table_args__ = (UniqueConstraint("study_session_id", name="uq_tutoring_session_study_session"),)
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    ward_id: Mapped[str] = mapped_column(ForeignKey("user_wards.id"), index=True)
    study_session_id: Mapped[str] = mapped_column(ForeignKey("study_sessions.id"), index=True)
    subject: Mapped[str | None] = mapped_column(String(40), nullable=True)
    question_type: Mapped[str] = mapped_column(String(30), default="general")
    question_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="active")
    model_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ProblemDossierRecord(Base):
    """Aggregate persistence for ProblemSolving (`problem_dossiers`)."""

    __tablename__ = "problem_dossiers"
    __table_args__ = (
        CheckConstraint("scope IN ('ward', 'institution', 'bank')", name="ck_dossier_scope"),
        CheckConstraint("status IN ('pending', 'ready', 'low_confidence', 'failed')", name="ck_dossier_status"),
        CheckConstraint("confidence IN ('high', 'medium', 'low')", name="ck_dossier_confidence"),
        Index("ix_dossier_fingerprint_scope_owner", "fingerprint", "scope", "owner_ward_id"),
    )
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    fingerprint: Mapped[str] = mapped_column(String(80), index=True)
    scope: Mapped[str] = mapped_column(String(20), default="ward", index=True)
    owner_ward_id: Mapped[str | None] = mapped_column(ForeignKey("user_wards.id"), nullable=True, index=True)
    subject: Mapped[str] = mapped_column(String(32), default="general")
    tier: Mapped[str] = mapped_column(String(16), default="T1")
    stem: Mapped[dict] = mapped_column(JSON, default=dict)
    approaches: Mapped[list] = mapped_column(JSON, default=list)
    invariants: Mapped[list] = mapped_column(JSON, default=list)
    scoring_points: Mapped[list] = mapped_column(JSON, default=list)
    final_answers: Mapped[dict] = mapped_column(JSON, default=dict)
    confidence: Mapped[str] = mapped_column(String(16), default="low")
    status: Mapped[str] = mapped_column(String(24), default="pending", index=True)
    evidence: Mapped[dict] = mapped_column(JSON, default=dict)
    solver_version: Mapped[str] = mapped_column(String(64), default="dossier.v1")
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class TutoringProblem(Base):
    """One work-product problem; `submitted` never asserts correctness."""
    __tablename__ = "tutoring_problems"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    tutoring_session_id: Mapped[str] = mapped_column(ForeignKey("tutoring_sessions.id"), index=True)
    dossier_id: Mapped[str | None] = mapped_column(
        ForeignKey("problem_dossiers.id", name="fk_tutoring_problem_dossier"),
        nullable=True,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    active_subgoal: Mapped[str | None] = mapped_column(Text, nullable=True)
    substantive_attempts: Mapped[int] = mapped_column(Integer, default=0)
    hints_given: Mapped[int] = mapped_column(Integer, default=0)
    evidence_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_turn_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    internal_blueprint: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    milestone_progress: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    group_context: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class PronunciationLesson(Base):
    """只读发音教学卡。同一 Run 回合只投影一张，不参与学习事实。"""

    __tablename__ = "pronunciation_lessons"
    __table_args__ = (
        UniqueConstraint("run_id", "turn_id", "attempt", name="uq_pronunciation_lesson_run_turn_attempt"),
    )
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    ward_id: Mapped[str] = mapped_column(ForeignKey("user_wards.id"), index=True)
    thread_id: Mapped[str] = mapped_column(Uuid(as_uuid=False), index=True)
    run_id: Mapped[str] = mapped_column(Uuid(as_uuid=False), index=True)
    turn_id: Mapped[str] = mapped_column(Uuid(as_uuid=False))
    attempt: Mapped[int] = mapped_column(Integer)
    source_text: Mapped[str] = mapped_column(Text)
    locale: Mapped[str] = mapped_column(String(16))
    introduction: Mapped[str] = mapped_column(Text)
    reading_guide: Mapped[str] = mapped_column(Text)
    notes: Mapped[list] = mapped_column(JSON, default=list)
    speech_ref: Mapped[str] = mapped_column(String(64))
    supported_rates: Mapped[list] = mapped_column(JSON, default=list)
    payload_digest: Mapped[str] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class TutoringMessage(Base):
    __tablename__ = "tutoring_messages"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    tutoring_session_id: Mapped[str] = mapped_column(ForeignKey("tutoring_sessions.id"), index=True)
    problem_id: Mapped[str | None] = mapped_column(ForeignKey("tutoring_problems.id", name="fk_tutoring_message_problem"), nullable=True, index=True)
    evidence_kind: Mapped[str | None] = mapped_column(String(20), nullable=True)
    assessment_context: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    role: Mapped[str] = mapped_column(String(20))
    content: Mapped[str] = mapped_column(Text)
    media_urls: Mapped[list] = mapped_column(JSON, default=list)
    hint_level: Mapped[int] = mapped_column(Integer, default=0)
    interest_signal: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    is_stuck_point: Mapped[bool] = mapped_column(Boolean, default=False)
    safety_blocked: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

# These tables are runtime audit and recovery metadata.  They deliberately do
# not replace domain aggregates, learning events, or LangGraph's graph-state
# checkpointer.
class ConversationThread(Base):
    __tablename__ = "conversation_threads"
    __table_args__ = (CheckConstraint("(ward_id IS NULL) <> (guardian_id IS NULL)", name="ck_conversation_one_owner"),)
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    ward_id: Mapped[str | None] = mapped_column(ForeignKey("user_wards.id"), index=True)
    guardian_id: Mapped[str | None] = mapped_column(ForeignKey("user_guardians.id"), index=True)
    context_ward_id: Mapped[str | None] = mapped_column(Uuid(as_uuid=False), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(80), default="新对话", server_default="新对话")
    clear_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    deleted: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")

    # Kept as a validated reference instead of an FK to avoid a circular
    # thread/run dependency; AgentRun.thread_id remains the authoritative FK.
    focus_run_ref: Mapped[str | None] = mapped_column(String(100), nullable=True)
    history_generation: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    version: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class GuardianConversationTurn(Base):
    __tablename__ = "guardian_conversation_turns"
    __table_args__ = (
        UniqueConstraint("thread_id", "command_id"),
        UniqueConstraint("thread_id", "position"),
    )
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    thread_id: Mapped[str] = mapped_column(ForeignKey("conversation_threads.id"), index=True)
    command_id: Mapped[str] = mapped_column(String(128))
    position: Mapped[int] = mapped_column(Integer)
    generation: Mapped[int] = mapped_column(Integer)
    mode: Mapped[str] = mapped_column(String(24))
    content: Mapped[str] = mapped_column(Text)
    attachments: Mapped[list] = mapped_column(JSON)
    reply: Mapped[dict] = mapped_column(JSON)
    continuation: Mapped[dict] = mapped_column(JSON)


class AgentRun(Base):
    __tablename__ = "agent_runs"
    __table_args__ = (UniqueConstraint("thread_id", "run_ref", name="uq_agent_run_thread_ref"),)
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    thread_id: Mapped[str] = mapped_column(ForeignKey("conversation_threads.id"), index=True)
    ward_id: Mapped[str] = mapped_column(ForeignKey("user_wards.id"), index=True)
    agent_type: Mapped[str] = mapped_column(String(20), index=True)
    # A domain aggregate reference (for example tutoring_session:<uuid>), not
    # a copy of that aggregate or its chat history.
    run_ref: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(24), default="active", index=True)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    current_turn_id: Mapped[str | None] = mapped_column(Uuid(as_uuid=False), nullable=True)
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failure: Mapped[dict] = mapped_column(JSON, default=dict)
    outcome: Mapped[dict] = mapped_column(JSON, default=dict)
    policy_version: Mapped[str] = mapped_column(String(40), default="v1")
    context_refs: Mapped[list] = mapped_column(JSON, default=list)
    graph_checkpoint_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    graph_version: Mapped[str] = mapped_column(String(40), default="v1")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_active_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class CompanionCommand(Base):
    """Idempotency fence for a Ward's companion command."""

    __tablename__ = "companion_commands"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True)
    ward_id: Mapped[str] = mapped_column(ForeignKey("user_wards.id"), index=True)
    thread_id: Mapped[str | None] = mapped_column(ForeignKey("conversation_threads.id"), nullable=True)
    payload_digest: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CompanionMessage(Base):
    """Immutable, Ward-visible transcript journal; never an aggregate."""

    __tablename__ = "companion_messages"
    __table_args__ = (
        UniqueConstraint("thread_id", "thread_version", name="uq_companion_messages_thread_version"),
        UniqueConstraint("ward_id", "command_id", "author_type", name="uq_companion_messages_ward_command_author"),
        UniqueConstraint("run_id", "turn_id", "attempt", "author_type", name="uq_companion_messages_run_turn_attempt_author"),
        CheckConstraint("author_type IN ('ward', 'companion')", name="ck_companion_message_author"),
        Index("idx_companion_messages_ward_thread_version", "ward_id", "thread_id", "thread_version"),
    )
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    ward_id: Mapped[str] = mapped_column(ForeignKey("user_wards.id"))
    thread_id: Mapped[str] = mapped_column(ForeignKey("conversation_threads.id"))
    run_id: Mapped[str | None] = mapped_column(ForeignKey("agent_runs.id"), nullable=True)
    command_id: Mapped[str] = mapped_column(ForeignKey("companion_commands.id"))
    turn_id: Mapped[str | None] = mapped_column(Uuid(as_uuid=False), nullable=True)
    attempt: Mapped[int | None] = mapped_column(Integer, nullable=True)
    thread_version: Mapped[int] = mapped_column(Integer)
    author_type: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    attachment_refs: Mapped[list] = mapped_column(JSON, default=list)
    interaction_ref: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AgentStreamEvent(Base):
    """Replayable, redacted Ward-facing stream records for one Run attempt."""

    __tablename__ = "agent_stream_events"
    __table_args__ = (UniqueConstraint("run_id", "attempt", "sequence", name="uq_agent_stream_sequence"),)
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    run_id: Mapped[str] = mapped_column(ForeignKey("agent_runs.id"), index=True)
    attempt: Mapped[int] = mapped_column(Integer)
    sequence: Mapped[int] = mapped_column(Integer)
    event_type: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    policy_version: Mapped[str] = mapped_column(String(40), default="v1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AgentCheckpoint(Base):
    __tablename__ = "agent_checkpoints"
    __table_args__ = (UniqueConstraint("run_id", "checkpoint_ref", name="uq_agent_checkpoint_run_ref"),)
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    run_id: Mapped[str] = mapped_column(ForeignKey("agent_runs.id"), index=True)
    checkpoint_ref: Mapped[str] = mapped_column(String(255))
    graph_version: Mapped[str] = mapped_column(String(40))
    state_digest: Mapped[str] = mapped_column(String(128))
    settlement_version: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AgentTrace(Base):
    __tablename__ = "agent_traces"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    thread_id: Mapped[str] = mapped_column(ForeignKey("conversation_threads.id"), index=True)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("agent_runs.id"), nullable=True, index=True)
    route_target: Mapped[str] = mapped_column(String(20))
    route_mode: Mapped[str] = mapped_column(String(20))
    route_reason: Mapped[str] = mapped_column(String(120))
    context_refs: Mapped[list] = mapped_column(JSON, default=list)
    # Redacted ContextEnvelope metadata only; never chain-of-thought or raw chat.
    context_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    outcome: Mapped[dict] = mapped_column(JSON, default=dict)
    policy_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    model_version: Mapped[str | None] = mapped_column(String(100), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class LearningEvent(Base):
    __tablename__ = "learning_events"
    __table_args__ = (UniqueConstraint("source_type", "source_id", "event_type", "source_version", name="uq_learning_event_source"),)
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    ward_id: Mapped[str] = mapped_column(ForeignKey("user_wards.id"), index=True)
    event_type: Mapped[str] = mapped_column(String(80), index=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    source_type: Mapped[str] = mapped_column(String(80))
    source_id: Mapped[str] = mapped_column(Uuid(as_uuid=False))
    source_version: Mapped[int] = mapped_column(Integer, default=1)
    source: Mapped[str] = mapped_column(String(20))
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    scope: Mapped[dict] = mapped_column(JSON, default=dict)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    evidence_refs: Mapped[list] = mapped_column(JSON, default=list)
    visibility: Mapped[str] = mapped_column(String(20), default="system")
    retention_policy: Mapped[str] = mapped_column(String(40), default="standard")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class OutboxEvent(Base):
    __tablename__ = "outbox_events"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    aggregate_type: Mapped[str] = mapped_column(String(80))
    aggregate_id: Mapped[str] = mapped_column(Uuid(as_uuid=False))
    event_type: Mapped[str] = mapped_column(String(80), index=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class EpisodicMemory(Base):
    __tablename__ = "episodic_memories"
    __table_args__ = (UniqueConstraint("memory_type", "aggregate_ref", "aggregate_version", name="uq_episodic_memory_aggregate"),)
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    ward_id: Mapped[str] = mapped_column(ForeignKey("user_wards.id"), index=True)
    event_type: Mapped[str] = mapped_column(String(80))
    memory_type: Mapped[str] = mapped_column(String(80), default="legacy", index=True)
    aggregate_ref: Mapped[str] = mapped_column(String(120), default="legacy")
    aggregate_version: Mapped[int] = mapped_column(Integer, default=1)
    event_date: Mapped[date] = mapped_column(Date, index=True)
    summary: Mapped[str] = mapped_column(Text)
    raw_cues: Mapped[dict] = mapped_column(JSON, default=dict)
    decay_weight: Mapped[float] = mapped_column(Float, default=1.0)
    hot_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    policy_version: Mapped[str] = mapped_column(String(40), default="v1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class DerivedSignal(Base):
    __tablename__ = "derived_signals"
    __table_args__ = (UniqueConstraint("ward_id", "signal_type", "scope", "dimension_key", name="uq_derived_signal_identity"),)
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    ward_id: Mapped[str] = mapped_column(ForeignKey("user_wards.id"), index=True)
    signal_type: Mapped[str] = mapped_column(String(80))
    subject: Mapped[str | None] = mapped_column(String(40), nullable=True)
    scope: Mapped[str] = mapped_column(String(20))
    dimension_key: Mapped[str] = mapped_column(String(120), default="")
    value: Mapped[dict] = mapped_column(JSON, default=dict)
    statement: Mapped[str] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float)
    observed_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="candidate")
    policy_version: Mapped[str] = mapped_column(String(40), default="v1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class EpisodicMemoryEvent(Base):
    __tablename__ = "episodic_memory_events"
    __table_args__ = (UniqueConstraint("episodic_memory_id", "learning_event_id", name="uq_episodic_memory_event"),)
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    episodic_memory_id: Mapped[str] = mapped_column(ForeignKey("episodic_memories.id"))
    learning_event_id: Mapped[str] = mapped_column(ForeignKey("learning_events.id"))
    role: Mapped[str] = mapped_column(String(20), default="supporting")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class DerivedSignalEvent(Base):
    __tablename__ = "derived_signal_events"
    __table_args__ = (UniqueConstraint("derived_signal_id", "learning_event_id", "role", name="uq_derived_signal_event_role"),)
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    derived_signal_id: Mapped[str] = mapped_column(ForeignKey("derived_signals.id"))
    learning_event_id: Mapped[str] = mapped_column(ForeignKey("learning_events.id"))
    role: Mapped[str] = mapped_column(String(20), default="support")
    weight: Mapped[float] = mapped_column(Float, default=1.0)
    evidence_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class LongTermProfile(Base):
    __tablename__ = "long_term_profiles"
    ward_id: Mapped[str] = mapped_column(ForeignKey("user_wards.id"), primary_key=True)
    focus_endurance_baseline_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    focus_endurance_baseline_meta: Mapped[dict] = mapped_column(JSON, default=dict)
    subject_difficulty_map: Mapped[dict] = mapped_column(JSON, default=dict)
    mature_interest_radar: Mapped[dict] = mapped_column(JSON, default=dict)
    learning_strategy_profile: Mapped[dict] = mapped_column(JSON, default=dict)
    planning_preferences: Mapped[dict] = mapped_column(JSON, default=dict)
    self_regulation_metrics: Mapped[dict] = mapped_column(JSON, default=dict)
    habit_patterns: Mapped[dict] = mapped_column(JSON, default=dict)
    parental_interaction_pref: Mapped[dict] = mapped_column(JSON, default=dict)
    profile_version: Mapped[int] = mapped_column(Integer, default=1)
    calculated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class EvidenceSequence(Base):
    """Transactional counter: the row lock is held until frame commit."""
    __tablename__ = 'evidence_sequence'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    value: Mapped[int] = mapped_column(Integer, default=0)


class AcceptedEvidence(Base):
    __tablename__ = 'accepted_evidence'
    sequence: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    frame_id: Mapped[str] = mapped_column(ForeignKey('frames.id', ondelete='CASCADE'), unique=True)
    ward_id: Mapped[str] = mapped_column(ForeignKey('user_wards.id'), index=True)
    camera_id: Mapped[str] = mapped_column(ForeignKey('devices.id'))
    assignment_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ObservationSettings(Base):
    __tablename__ = 'observation_settings'
    ward_id: Mapped[str] = mapped_column(ForeignKey('user_wards.id'), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    timezone: Mapped[str] = mapped_column(String(64), default='Asia/Shanghai')
    mode: Mapped[str] = mapped_column(String(20), default='shadow')
    camera_id: Mapped[str | None] = mapped_column(ForeignKey('devices.id'), nullable=True)
    generation: Mapped[int] = mapped_column(Integer, default=1)
    policy_version: Mapped[str] = mapped_column(String(40), default='observation.v1')
    report_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    deadline: Mapped[str] = mapped_column(String(5), default='21:30')
    report_next_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Explicit known enabled intervals; unknown remains null.
    observation_ranges: Mapped[list | None] = mapped_column(JSON, nullable=True)


class ObservationWindowRecord(Base):
    __tablename__ = 'observation_windows'
    __table_args__ = (UniqueConstraint('ward_id', 'camera_id', 'assignment_revision', 'start_at'),)
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    ward_id: Mapped[str] = mapped_column(ForeignKey('user_wards.id'), index=True)
    camera_id: Mapped[str] = mapped_column(ForeignKey('devices.id'))
    assignment_revision: Mapped[int] = mapped_column(Integer)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    fingerprint: Mapped[str] = mapped_column(String(64))
    input_version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default='pending')
    manifest: Mapped[dict] = mapped_column(JSON)
    generation: Mapped[int] = mapped_column(Integer)
    attempt_token: Mapped[str | None] = mapped_column(String(36), nullable=True)


class ObservationInterpretation(Base):
    __tablename__ = 'observation_interpretations'
    window_id: Mapped[str] = mapped_column(ForeignKey('observation_windows.id'), primary_key=True)
    input_version: Mapped[int] = mapped_column(Integer, primary_key=True)
    cells: Mapped[list] = mapped_column(JSON)
    provenance: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ObservationDayRecord(Base):
    __tablename__ = 'observation_days'
    __table_args__ = (UniqueConstraint('ward_id', 'local_date'),)
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    ward_id: Mapped[str] = mapped_column(ForeignKey('user_wards.id'), index=True)
    local_date: Mapped[date] = mapped_column(Date)
    timezone: Mapped[str] = mapped_column(String(64))
    revision: Mapped[int] = mapped_column(Integer, default=0)
    fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)


class ObservationRevisionRecord(Base):
    __tablename__ = 'observation_revisions'
    day_id: Mapped[str] = mapped_column(ForeignKey('observation_days.id'), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    snapshot: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ObservationJob(Base):
    __tablename__ = 'observation_jobs'
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    key: Mapped[str] = mapped_column(String(200), unique=True)
    ward_id: Mapped[str] = mapped_column(ForeignKey('user_wards.id'), index=True)
    kind: Mapped[str] = mapped_column(String(30))
    payload: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default='pending', index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    token: Mapped[str | None] = mapped_column(String(36), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)


class ObservationCursor(Base):
    __tablename__ = 'observation_cursors'
    name: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[int] = mapped_column(Integer, default=0)


class SupportAssessment(Base):
    __tablename__ = 'support_assessments'
    fingerprint: Mapped[str] = mapped_column(String(64), primary_key=True)
    ward_id: Mapped[str] = mapped_column(ForeignKey('user_wards.id'), index=True)
    result: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class QuietPeriod(Base):
    __tablename__ = "study_observation_quiet_periods"
    __table_args__ = (
        Index("ix_observation_quiet_latest", "ward_id", "starts_at"),
        CheckConstraint("starts_at < scheduled_until"),
        CheckConstraint("ended_at IS NULL OR (ended_at >= starts_at AND ended_at <= scheduled_until)"),
    )
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    ward_id: Mapped[str] = mapped_column(ForeignKey("user_wards.id", ondelete="CASCADE"))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    scheduled_until: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer)


class QuietCommand(Base):
    __tablename__ = "study_observation_quiet_commands"
    ward_id: Mapped[str] = mapped_column(ForeignKey("user_wards.id", ondelete="CASCADE"), primary_key=True)
    command_id: Mapped[str] = mapped_column(String(200), primary_key=True)
    request_digest: Mapped[str] = mapped_column(String(64))
    period_id: Mapped[str | None] = mapped_column(ForeignKey("study_observation_quiet_periods.id", ondelete="CASCADE"))
    action: Mapped[str] = mapped_column(String(10))
    ward_version: Mapped[int] = mapped_column(Integer)
    result: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class HelpOfferBudgetRecord(Base):
    __tablename__ = 'help_offer_budgets'
    ward_id: Mapped[str] = mapped_column(ForeignKey('user_wards.id'), primary_key=True)
    local_date: Mapped[date] = mapped_column(Date, primary_key=True)
    reserved_count: Mapped[int] = mapped_column(Integer, default=0)
    last_reserved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class HelpOfferRecord(Base):
    __tablename__ = 'help_offers'
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    ward_id: Mapped[str] = mapped_column(ForeignKey('user_wards.id'), index=True)
    local_date: Mapped[date] = mapped_column(Date)
    version: Mapped[int] = mapped_column(Integer, default=1)
    kind: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(20))
    closed_reason: Mapped[str | None] = mapped_column(String(40))
    candidate: Mapped[dict] = mapped_column(JSON)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    presented_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    response_command: Mapped[str | None] = mapped_column(String(36), nullable=True, unique=True)


class SupportChannel(Base):
    __tablename__ = 'support_channels'
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    ward_id: Mapped[str] = mapped_column(ForeignKey('user_wards.id'), unique=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    handsfree: Mapped[bool] = mapped_column(Boolean, default=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SupportReceipt(Base):
    __tablename__ = 'support_receipts'
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    offer_id: Mapped[str] = mapped_column(ForeignKey('help_offers.id'))
    channel_id: Mapped[str] = mapped_column(ForeignKey('support_channels.id'))
    medium: Mapped[str] = mapped_column(String(30))
    presented_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ObservationConsumerInbox(Base):
    __tablename__ = 'observation_consumer_inbox'
    consumer: Mapped[str] = mapped_column(String(40), primary_key=True)
    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    ward_id: Mapped[str] = mapped_column(ForeignKey('user_wards.id'), index=True)


class EveningReportRecord(Base):
    __tablename__ = 'evening_reports'
    __table_args__ = (UniqueConstraint('ward_id', 'report_date'),)
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    ward_id: Mapped[str] = mapped_column(ForeignKey('user_wards.id'), index=True)
    report_date: Mapped[date] = mapped_column(Date)
    timezone: Mapped[str] = mapped_column(String(64))
    current_version: Mapped[int] = mapped_column(Integer, default=0)
    fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)


class EveningReportVersion(Base):
    __tablename__ = 'evening_report_versions'
    report_id: Mapped[str] = mapped_column(ForeignKey('evening_reports.id'), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    content: Mapped[dict] = mapped_column(JSON)
    source_vector: Mapped[dict] = mapped_column(JSON)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class GuardianReportInbox(Base):
    __tablename__ = 'guardian_report_inbox'
    guardian_id: Mapped[str] = mapped_column(ForeignKey('user_guardians.id'), primary_key=True)
    report_id: Mapped[str] = mapped_column(ForeignKey('evening_reports.id'), primary_key=True)
    version: Mapped[int] = mapped_column(Integer)


from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import synonym

from app.infrastructure.persistence.artifact_tables import (
    artifacts,
    contents,
    issue_records,
    receipts,
    versions,
)


class EduArtifact(Base):
    __table__ = artifacts
    id = synonym("artifact_id")
    revision = synonym("state_revision")
    __mapper_args__ = {"polymorphic_on": artifacts.c.artifact_type}

    @hybrid_property
    def saved(self):
        return self.retention_status == "saved"

    @saved.setter
    def saved(self, value):
        self.retention_status = "saved" if value else "temporary"


class CreativeWork(EduArtifact):
    __mapper_args__ = {"polymorphic_identity": "creative_work"}
    ward_id = synonym("owner_id")

    def __init__(self, **kwargs):
        if "owner_role" not in kwargs:
            payload = kwargs.get("payload") or {}
            kwargs["owner_role"] = payload.get(
                "owner_role",
                "ward" if "ward_id" in kwargs else "guardian",
            )
        kwargs.setdefault("container_kind", "block_doc")
        super().__init__(**kwargs)


class InteractiveCourseware(EduArtifact):
    __mapper_args__ = {"polymorphic_identity": "interactive_courseware"}

    def __init__(self, **kwargs):
        if "owner_role" not in kwargs:
            payload = kwargs.get("payload") or {}
            kwargs["owner_role"] = payload.get("owner_role", "guardian")
        kwargs.setdefault("container_kind", "interactive_stage")
        super().__init__(**kwargs)


class LiveTalkReport(EduArtifact):
    __mapper_args__ = {"polymorphic_identity": "live_talk_report"}


class GradingReport(EduArtifact):
    __mapper_args__ = {"polymorphic_identity": "grading_report"}


class LessonPack(EduArtifact):
    __mapper_args__ = {"polymorphic_identity": "lesson_pack"}


class EduContent(Base):
    __table__ = contents


class EduIssueRecord(Base):
    __table__ = issue_records


class ArtifactVersion(Base):
    __table__ = versions
    work_id = synonym("artifact_id")
    number = synonym("version_no")
    pages = synonym("payload")


class ArtifactCommand(Base):
    __table__ = receipts
    work_id = synonym("artifact_id")


CreativeWorkVersion = ArtifactVersion
CreativeWorkCommand = ArtifactCommand


class LiveTalkSession(Base):
    __tablename__ = "live_talk_sessions"
    __table_args__ = (
        UniqueConstraint("thread_id", "request_id", name="uq_live_talk_request"),
    )
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    thread_id: Mapped[str] = mapped_column(ForeignKey("conversation_threads.id"), index=True)
    request_id: Mapped[str] = mapped_column(Uuid(as_uuid=False))
    clear_version: Mapped[int] = mapped_column(Integer)
    objective: Mapped[str] = mapped_column(Text)
    brief: Mapped[dict | None] = mapped_column(JSON)
    instructions: Mapped[str] = mapped_column(Text)
    preview: Mapped[str] = mapped_column(Text)
    review_status: Mapped[str] = mapped_column(String(24))
    review: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24), index=True)
    instance_id: Mapped[str | None] = mapped_column(String(128), unique=True)
    recording_scope: Mapped[str] = mapped_column(String(24), default="none")
    audio_bucket: Mapped[str | None] = mapped_column(String(128))
    audio_object_key: Mapped[str | None] = mapped_column(String(512))
    audio_duration_sec: Mapped[int | None] = mapped_column(Integer)
    audio_recorded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LiveTalkEvent(Base):
    __tablename__ = "live_talk_events"
    session_id: Mapped[str] = mapped_column(ForeignKey("live_talk_sessions.id"),primary_key=True)
    event_id: Mapped[str] = mapped_column(String(128),primary_key=True)
    source: Mapped[str] = mapped_column(String(24))
    speaker: Mapped[str] = mapped_column(String(12))
    content: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)


class CurriculumRelease(Base):
    __tablename__ = "curriculum_releases"
    release_version: Mapped[str] = mapped_column(String(64), primary_key=True)
    subject: Mapped[str] = mapped_column(String(40), primary_key=True)
    checksum: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(24), default="published")
    source_attribution: Mapped[str | None] = mapped_column(String(256), nullable=True)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class CurriculumNode(Base):
    __tablename__ = "curriculum_nodes"
    __table_args__ = (
        Index("ix_curriculum_nodes_subj_grade", "release_version", "subject", "grade_start", "grade_end"),
        Index("ix_curriculum_nodes_parent", "release_version", "primary_parent_key"),
    )
    release_version: Mapped[str] = mapped_column(String(64), primary_key=True)
    node_key: Mapped[str] = mapped_column(String(160), primary_key=True)
    subject: Mapped[str] = mapped_column(String(40), index=True)
    level: Mapped[str] = mapped_column(String(24), index=True)
    primary_parent_key: Mapped[str | None] = mapped_column(String(160), nullable=True)
    title: Mapped[str] = mapped_column(String(256))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    grade_start: Mapped[int] = mapped_column(Integer)
    grade_end: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(24), default="active")
    aliases: Mapped[list] = mapped_column(JSON, default=list)
    standard_ref: Mapped[dict] = mapped_column(JSON, default=dict)
    assessment_rubric: Mapped[dict] = mapped_column(JSON, default=dict)
    redirect_keys: Mapped[list] = mapped_column(JSON, default=list)


class CurriculumRelation(Base):
    __tablename__ = "curriculum_relations"
    __table_args__ = (
        Index("ix_curriculum_relations_target", "release_version", "target_key", "relation_type"),
    )
    release_version: Mapped[str] = mapped_column(String(64), primary_key=True)
    source_key: Mapped[str] = mapped_column(String(160), primary_key=True)
    target_key: Mapped[str] = mapped_column(String(160), primary_key=True)
    relation_type: Mapped[str] = mapped_column(String(24), primary_key=True)
    strength: Mapped[str | None] = mapped_column(String(16), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class CurriculumMapping(Base):
    __tablename__ = "curriculum_mappings"
    __table_args__ = (
        UniqueConstraint(
            "release_version",
            "edition",
            "grade",
            "term",
            "unit_code",
            "node_key",
            name="uq_curriculum_mapping_entry",
        ),
        Index("ix_curriculum_mappings_lookup", "release_version", "edition", "grade", "term"),
        Index("ix_curriculum_mappings_node", "release_version", "node_key"),
    )
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    release_version: Mapped[str] = mapped_column(String(64))
    edition: Mapped[str] = mapped_column(String(64))
    grade: Mapped[int] = mapped_column(Integer)
    term: Mapped[str] = mapped_column(String(16))
    unit_code: Mapped[str] = mapped_column(String(80))
    unit_title: Mapped[str | None] = mapped_column(String(256), nullable=True)
    node_key: Mapped[str] = mapped_column(String(160))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


class EvidenceObservation(Base):
    __tablename__ = "evidence_observations"
    __table_args__ = (
        UniqueConstraint(
            "learning_event_id",
            "objective_id",
            "step_ref",
            "dimension",
            "independence",
            name="uq_evidence_observation_step_dim",
        ),
        Index("ix_evidence_obs_owner_obj_time", "owner_id", "objective_id", "occurred_at"),
    )
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    learning_event_id: Mapped[str] = mapped_column(ForeignKey("learning_events.id"), index=True)
    owner_id: Mapped[str] = mapped_column(Uuid(as_uuid=False), index=True)
    objective_id: Mapped[str] = mapped_column(String(160), index=True)
    curriculum_version: Mapped[str] = mapped_column(String(64), default="")
    step_ref: Mapped[str] = mapped_column(String(80), default="main")
    dimension: Mapped[str] = mapped_column(String(32), default="independence")
    independence: Mapped[str] = mapped_column(String(24), default="independent")
    outcome: Mapped[str] = mapped_column(String(24), default="correct")
    misconception_code: Mapped[str | None] = mapped_column(String(120), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class WardObjectiveState(Base):
    __tablename__ = "ward_objective_states"
    __table_args__ = (
        UniqueConstraint("ward_id", "objective_id", name="uq_ward_objective_state"),
        Index("ix_ward_obj_state_ward_subj", "ward_id", "subject"),
    )
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    ward_id: Mapped[str] = mapped_column(ForeignKey("user_wards.id"), index=True)
    subject: Mapped[str] = mapped_column(String(40), default="math")
    objective_id: Mapped[str] = mapped_column(String(160), index=True)
    curriculum_version: Mapped[str] = mapped_column(String(64), default="")
    state_version: Mapped[int] = mapped_column(Integer, default=1)
    observed_performance: Mapped[dict] = mapped_column(JSON, default=dict)
    estimated_mastery: Mapped[dict] = mapped_column(JSON, default=dict)
    coverage: Mapped[dict] = mapped_column(JSON, default=dict)
    presentation_summary: Mapped[str] = mapped_column(Text, default="")
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class WardObjectiveStateHistory(Base):
    __tablename__ = "ward_objective_state_history"
    __table_args__ = (
        Index("ix_ward_obj_hist_ward_obj_eff", "ward_id", "objective_id", "effective_at"),
    )
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    state_id: Mapped[str] = mapped_column(ForeignKey("ward_objective_states.id"), index=True)
    ward_id: Mapped[str] = mapped_column(ForeignKey("user_wards.id"), index=True)
    objective_id: Mapped[str] = mapped_column(String(160), index=True)
    effective_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    change_type: Mapped[str] = mapped_column(String(32), default="new_observation")
    assessment_version: Mapped[str] = mapped_column(String(40), default="v0-observed-only")
    curriculum_version: Mapped[str] = mapped_column(String(64), default="")
    performance_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    estimated_mastery_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    trigger_evidence_ids: Mapped[list] = mapped_column(JSON, default=list)


class WardClaim(Base):
    __tablename__ = "ward_claims"
    __table_args__ = (
        UniqueConstraint(
            "owner_id",
            "domain",
            "claim_type",
            "claim_key",
            name="uq_ward_claim_identity",
        ),
        Index("ix_ward_claims_owner_domain_status", "owner_id", "domain", "status"),
    )
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(Uuid(as_uuid=False), index=True)
    owner_type: Mapped[str] = mapped_column(String(24), default="ward")
    domain: Mapped[str] = mapped_column(String(24), index=True)
    claim_type: Mapped[str] = mapped_column(String(40), index=True)
    claim_key: Mapped[str] = mapped_column(String(160))
    status: Mapped[str] = mapped_column(String(24), default="candidate", index=True)
    statement: Mapped[str] = mapped_column(Text)
    value: Mapped[dict] = mapped_column(JSON, default=dict)
    confidence: Mapped[float] = mapped_column(Float, default=0.5)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class WardClaimEvidence(Base):
    __tablename__ = "ward_claim_evidences"
    __table_args__ = (
        UniqueConstraint(
            "claim_id",
            "learning_event_id",
            "role",
            name="uq_ward_claim_evidence_role",
        ),
    )
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    claim_id: Mapped[str] = mapped_column(ForeignKey("ward_claims.id"), index=True)
    learning_event_id: Mapped[str] = mapped_column(ForeignKey("learning_events.id"), index=True)
    role: Mapped[str] = mapped_column(String(24), default="support")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class MemoryWikiPage(Base):
    __tablename__ = "memory_wiki_pages"
    __table_args__ = (
        UniqueConstraint("owner_id", "path", name="uq_memory_wiki_owner_path"),
        Index("ix_memory_wiki_owner_dirty", "owner_id", "dirty"),
    )
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(Uuid(as_uuid=False), index=True)
    path: Mapped[str] = mapped_column(String(240))
    domain: Mapped[str] = mapped_column(String(24), index=True)
    level: Mapped[str] = mapped_column(String(24))
    objective_id: Mapped[str | None] = mapped_column(String(160), nullable=True)
    frontmatter: Mapped[dict] = mapped_column(JSON, default=dict)
    markdown: Mapped[str] = mapped_column(Text, default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    source_state_version: Mapped[int] = mapped_column(Integer, default=0)
    dirty: Mapped[bool] = mapped_column(Boolean, default=True)
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    compiled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MemoryWikiRevision(Base):
    __tablename__ = "memory_wiki_revisions"
    __table_args__ = (
        UniqueConstraint("page_id", "version", name="uq_memory_wiki_revision_ver"),
    )
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    page_id: Mapped[str] = mapped_column(ForeignKey("memory_wiki_pages.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    unified_diff: Mapped[str] = mapped_column(Text, default="")
    trigger_reason: Mapped[str] = mapped_column(String(120), default="compile")
    trigger_evidence_ids: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AgentTask(Base):
    __tablename__ = "agent_tasks"
    __table_args__ = (
        UniqueConstraint("owner_id", "command_id"),
        UniqueConstraint("id", "owner_id"),
        CheckConstraint("status in ('active','paused','auto_paused','completed','archived')"),
        Index("ix_agent_tasks_due", "status", "next_run_at"),
    )
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("user_guardians.id"))
    command_id: Mapped[str] = mapped_column(String(100))
    plan: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="active")
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    state_revision: Mapped[int] = mapped_column(default=1)
    state_checkpoint_json: Mapped[dict] = mapped_column(JSON, default=dict)
    failures: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AgentTaskRun(Base):
    __tablename__ = "agent_task_runs"
    __table_args__ = (
        UniqueConstraint("owner_id", "command_id"),
        ForeignKeyConstraint(["task_id", "owner_id"], ["agent_tasks.id", "agent_tasks.owner_id"]),
        Index("ix_task_run_owner", "owner_id", "created_at"),
        Index("ix_task_run_lease", "status", "lease_until"),
        Index("uq_task_active_run", "task_id", unique=True,
              postgresql_where=text("status IN ('queued','running')"),
              sqlite_where=text("status IN ('queued','running')")),
        CheckConstraint("status in ('queued','running','succeeded','partial','failed','cancelled','skipped')"),
    )
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("user_guardians.id"))
    task_id: Mapped[str | None] = mapped_column(Uuid(as_uuid=False))
    command_id: Mapped[str] = mapped_column(String(160))
    trigger: Mapped[str] = mapped_column(String(20))
    snapshot: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="queued")
    lease_token: Mapped[str | None] = mapped_column(Uuid(as_uuid=False))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
