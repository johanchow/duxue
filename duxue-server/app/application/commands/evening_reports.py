"""Zero-input, evidence-versioned evening delivery with deterministic wording."""

from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from app.application.commands.behavior_observation import digest, lock, utc
from app.application.commands.creation_footprints import list_evening_creation_footprints
from app.application.queries.observation_day import published_day
from app.application.queries.tutoring_evidence import evening_evidence
from app.application.capabilities.observation.observation_workflow import observation_step

from app.infrastructure.persistence.models import (
    GuardianReportInbox,
    GuardianWard,
    ObservationSettings,
    EveningReportRecord,
    EveningReportVersion,
)


class EveningReportCommands:
    def __init__(self, db, clock=lambda: datetime.now(timezone.utc)):
        self.db, self.clock = db, clock

    @observation_step("behavior.report")
    def publish(self, ward_id, day):
        db = self.db
        lock(db, f"observation-ward:{ward_id}")
        setting = db.get(ObservationSettings, ward_id)
        if not setting or not setting.report_enabled:
            return None
        hour, minute = map(int, setting.deadline.split(":"))
        cutoff = datetime.combine(day, time(hour, minute), ZoneInfo(setting.timezone))
        if self.clock() < cutoff:
            return None
        observation = published_day(db, ward_id=ward_id, local_date=day)
        missing = []
        if not observation:
            missing.append("observation_unavailable")
        snapshot = observation.snapshot if observation else {}
        if snapshot.get("coverage", {}).get("ratio") is None:
            missing.append("coverage_unavailable")
        elif snapshot["coverage"].get("missing_seconds", 0) or snapshot["coverage"].get(
            "unknown_seconds", 0
        ):
            missing.append("observation_incomplete")
        # Existing teaching evidence is a process record, not a verified solution.
        # Keep its provenance and do not invent a pass result.
        try:
            with db.begin_nested():
                teaching = evening_evidence(db, ward_id, day, cutoff_at=cutoff)
        except Exception:
            teaching = {
                "verification": "source_unavailable",
                "asked_count": None,
                "verified_count": None,
                "certificates": [],
                "missing_reason": "tutoring_source_unavailable",
                "source_refs": [],
            }
        if teaching["missing_reason"]:
            missing.append(teaching["missing_reason"])
        footsteps = list_evening_creation_footprints(db, ward_id=ward_id, local_date=day, tz_name=setting.timezone, cutoff_at=cutoff)
        source_vector = {
            "creation_footprints": digest(footsteps),
            "observation": observation.revision if observation else 0,
            "tutoring": digest(teaching),
        }
        projection = None
        if observation:
            projection = {
                "totals": snapshot["totals"],
                "coverage": snapshot["coverage"],
                "episodes": [
                    {
                        key: value
                        for key, value in episode.items()
                        if key != "source_refs"
                    }
                    for episode in snapshot.get("episodes", [])
                ],
                "generated_at": utc(observation.generated_at).isoformat(),
            }
        from app.infrastructure.i18n.locale_context import (
            current_locale_context,
            default_locale_for_region,
        )

        locale_ctx = current_locale_context()
        content_locale = (
            locale_ctx.content_locale if locale_ctx is not None else default_locale_for_region()
        )
        summary_code = "evidence_recorded" if observation else "insufficient_evidence"
        if content_locale.lower().startswith("zh"):
            summary_text = (
                "以下为已收到证据的观察结果；缺失或看不清的时段不作行为判断。"
                if observation
                else "本晚观察证据不足，暂时无法还原学习活动。"
            )
        else:
            summary_text = (
                "Observed study activity based on received evidence; missing or unclear intervals are not judged."
                if observation
                else "Insufficient observation evidence tonight to summarize study activity."
            )
        content = {
            "status": "partial" if missing else "ready",
            "timezone": setting.timezone,
            "content_locale": content_locale,
            "cutoff_at": cutoff.isoformat(),
            "observation": projection,
            "creation_footprints": footsteps,
            "tutoring": {
                key: value for key, value in teaching.items() if key != "source_refs"
            },
            "missing_reasons": missing,
            "summary_code": summary_code,
            "summary": summary_text,
        }
        fingerprint = digest({"content": content, "sources": source_vector})
        report = (
            db.query(EveningReportRecord)
            .filter_by(ward_id=ward_id, report_date=day)
            .one_or_none()
        )
        if report and report.fingerprint == fingerprint:
            return report
        if report is None:
            report = EveningReportRecord(
                ward_id=ward_id,
                report_date=day,
                timezone=setting.timezone,
                current_version=0,
            )
            db.add(report)
            db.flush()
        report.current_version += 1
        report.fingerprint = fingerprint
        db.add(
            EveningReportVersion(
                report_id=report.id,
                version=report.current_version,
                content=content,
                source_vector=source_vector,
                published_at=self.clock(),
            )
        )
        for (guardian_id,) in db.query(GuardianWard.guardian_id).filter_by(
            ward_id=ward_id
        ):
            inbox = db.get(GuardianReportInbox, (guardian_id, report.id))
            if inbox:
                inbox.version = report.current_version
            else:
                db.add(
                    GuardianReportInbox(
                        guardian_id=guardian_id,
                        report_id=report.id,
                        version=report.current_version,
                    )
                )
        return report

    def deadlines(self):
        from app.application.commands.behavior_observation import enqueue

        settings = (
            self.db.query(ObservationSettings).filter_by(report_enabled=True).all()
        )
        count = 0
        for setting in settings:
            lock(self.db, f"observation-ward:{setting.ward_id}")
            today = self.clock().astimezone(ZoneInfo(setting.timezone)).date()
            day = setting.report_next_date or today
            # Persist each deadline before advancing the cursor. Bounded catch-up
            # handles long outages without dropping dates or flooding the queue.
            for _ in range(7):
                if day > today + timedelta(days=1):
                    break
                hour, minute = map(int, setting.deadline.split(":"))
                cutoff = datetime.combine(
                    day, time(hour, minute), ZoneInfo(setting.timezone)
                )
                enqueue(
                    self.db,
                    key=f"report:{setting.ward_id}:{day}:{setting.generation}:{setting.deadline}",
                    ward_id=setting.ward_id,
                    kind="report",
                    payload={"date": day.isoformat(), "generation": setting.generation},
                    at=cutoff,
                )
                count += 1
                day += timedelta(days=1)
            setting.report_next_date = day
            self.db.commit()
        return count
