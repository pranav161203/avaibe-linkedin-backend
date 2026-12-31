"""Time-zone helpers. Everything is stored in UTC; "local" means the company's reporting time zone and posting hours
(its market profile, apps/workspace/services/market.py), set for each request by market.use_company(). Outside a request
(tests, commands) local time is UTC with posting hours 8 AM to 8 PM."""

from collections.abc import Callable
from contextvars import ContextVar
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

DEFAULT_HOURS = (8, 20)
SLOT_HOURS = 2  # posting-time slots are two hours wide

_zone: ContextVar[ZoneInfo] = ContextVar("local_zone", default=ZoneInfo("UTC"))
_hours: ContextVar[tuple[int, int]] = ContextVar("posting_hours", default=DEFAULT_HOURS)


def use_local(zone: str, start: int = DEFAULT_HOURS[0], end: int = DEFAULT_HOURS[1]) -> None:
    """Set the local time zone and posting hours for the rest of this request."""
    _zone.set(ZoneInfo(zone))
    _hours.set((start, end))


def local_zone() -> ZoneInfo:
    return _zone.get()


def as_utc(dt: datetime | None) -> datetime | None:
    """Normalise a datetime to aware UTC. Naive values are assumed to be UTC
    (this is what the database returns on back ends without tz support)."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def from_local(dt: datetime) -> datetime:
    """Interpret a naive datetime as local wall-clock time and convert to UTC."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=local_zone())
    return dt.astimezone(timezone.utc)


def to_local(dt: datetime) -> datetime:
    return as_utc(dt).astimezone(local_zone())


def _hour(h: int) -> tuple[int, str]:
    h %= 24
    return (h % 12 or 12), ("AM" if h < 12 else "PM")


def _span(start: int, end: int) -> str:
    """ "8-10 AM", "10 AM-12 PM", "6-8 PM": the meridiem once when both ends share it."""
    (a, am), (b, bm) = _hour(start), _hour(end)
    return f"{a}-{b} {bm}" if am == bm else f"{a} {am}-{b} {bm}"


def slots() -> list[tuple[int, int, str]]:
    """(start hour, end hour, label) for the posting hours, two hours each (the last may be shorter)."""
    start, end = _hours.get()
    return [(h, min(h + SLOT_HOURS, end), _span(h, min(h + SLOT_HOURS, end))) for h in range(start, end, SLOT_HOURS)]


def outside_slot() -> str:
    start, end = _hours.get()
    return f"Outside {_span(start, end)}"


def slot_labels() -> list[str]:
    """Every slot label in order, the "Outside ..." one last."""
    return [s[2] for s in slots()] + [outside_slot()]


def work_slot_labels() -> list[str]:
    return [s[2] for s in slots()]


def slot_label(local_dt: datetime) -> str:
    for start, end, label in slots():
        if start <= local_dt.hour < end:
            return label
    return outside_slot()


def next_slot_start(day: str, slot: str, skip: Callable[[date], bool] = lambda d: False) -> str | None:
    """The next start of a weekday's posting slot ("Friday", "2-4 PM"), at least an hour from now and on a date `skip`
    doesn't rule out (a public holiday), as a local ISO time."""
    start = next((h for h, _end, label in slots() if label == slot), None)
    if start is None:
        return None
    now = to_local(now_utc())
    for i in range(36):  # five weeks: enough to pass a holiday that falls on that weekday
        d = datetime.combine((now + timedelta(days=i)).date(), time(start), tzinfo=local_zone())
        if d.strftime("%A") == day and d >= now + timedelta(hours=1) and not skip(d.date()):
            return d.isoformat()
    return None


def now_utc() -> datetime:
    return datetime.now(timezone.utc)
