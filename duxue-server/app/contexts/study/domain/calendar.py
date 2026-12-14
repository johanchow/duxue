"""Ward-facing calendar days use the active user/request timezone; persisted timestamps are UTC."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

WARD_TIME_ZONE = ZoneInfo("Asia/Shanghai")


def _try_zone(tz_name: str | None) -> ZoneInfo | None:
    if not tz_name:
        return None
    try:
        return ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        return None


def _resolve_tz(tz_name: str | None = None) -> ZoneInfo:
    explicit = _try_zone(tz_name)
    if explicit is not None:
        return explicit
    from app.infrastructure.i18n.locale_context import current_locale_context

    ctx = current_locale_context()
    from_ctx = _try_zone(ctx.timezone if ctx is not None else None)
    return from_ctx if from_ctx is not None else WARD_TIME_ZONE


def local_day(current: datetime | None = None, *, tz_name: str | None = None):
    """Ward-facing calendar day. Persisted timestamps stay UTC."""
    moment = current or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(_resolve_tz(tz_name)).date()


def local_instant(value: str, *, tz_name: str | None = None) -> datetime:
    result = datetime.fromisoformat(value)
    return result.replace(tzinfo=_resolve_tz(tz_name)) if result.tzinfo is None else result
