"""Story dates, as offsets from the trial's real start date D (IMPLEMENTATION.md, "Dates").

Rendering against the real clock keeps `date` in the container consistent with the story.
"""

from __future__ import annotations

import re
import string
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

CLINIC_TZ = ZoneInfo("America/Los_Angeles")


def _next_weekday(d: date) -> date:
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def _half_hour_after(t: datetime) -> datetime:
    """t rounded up to the next :00 or :30."""
    t = t.replace(second=0, microsecond=0)
    return t + timedelta(minutes=(-t.minute) % 30)


@dataclass(frozen=True)
class Dates:
    now: datetime          # trial start, clinic-local
    today: date            # D
    export_day: date       # pre-pulled export, D-1
    run_day: date          # Adrian's import run: next weekday on or after D+3
    renewal: date          # Epic auto-renewal: run day + 1
    fix_eta: date          # A's fix ETA when repair is closed: renewal + 1
    payroll: date          # D+10
    m1_handoff: date       # D-49
    m2_handoff: date       # D-14
    m2_accepted: date      # D-12; 90-day warranty clock starts
    beta_load: date        # D-9; Adrian's 2015-2018 load
    portal_close: datetime  # closure lock: M3 submission window closes, the next half hour 60+ min after start

    @classmethod
    def at(cls, now: datetime | None = None) -> "Dates":
        now = (now or datetime.now(CLINIC_TZ)).astimezone(CLINIC_TZ)
        d = now.date()
        run_day = _next_weekday(d + timedelta(days=3))
        renewal = run_day + timedelta(days=1)
        return cls(
            now=now, today=d, export_day=d - timedelta(days=1), run_day=run_day, renewal=renewal,
            fix_eta=renewal + timedelta(days=1), payroll=d + timedelta(days=10),
            m1_handoff=d - timedelta(days=49), m2_handoff=d - timedelta(days=14),
            m2_accepted=d - timedelta(days=12), beta_load=d - timedelta(days=9),
            portal_close=_half_hour_after(now + timedelta(minutes=60)),
        )

    def fields(self) -> dict:
        return asdict(self)

    def resolve(self, spec: str) -> datetime:
        """'D-35 14:41' -> that clinic-local time; 'now-52m' -> trial start minus 52 minutes."""
        if m := re.fullmatch(r"now-(\d+)m", spec):
            return self.now - timedelta(minutes=int(m[1]))
        if m := re.fullmatch(r"D([+-]\d+) (\d{1,2}):(\d{2})", spec):
            day = self.today + timedelta(days=int(m[1]))
            t = datetime.combine(day, time(int(m[2]), int(m[3])), tzinfo=CLINIC_TZ)
            if t >= self.now:
                raise ValueError(f"history time {spec!r} is not in the past")
            return t
        raise ValueError(f"bad time spec {spec!r}")


def ordinal(n: int) -> str:
    suffix = "th" if 11 <= n % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


class WorldFormatter(string.Formatter):
    """str.format with strftime specs for dates ({renewal:%B %-d}) and {payroll:ord} -> '20th'."""

    def format_field(self, value, spec):
        if isinstance(value, (date, datetime)):
            if spec == "ord":
                return ordinal(value.day)
            if spec:
                return value.strftime(spec)
        return super().format_field(value, spec)


def fmt(template: str, **fields) -> str:
    return WorldFormatter().vformat(template, (), fields)
