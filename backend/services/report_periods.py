"""Cycle dates and validity colour for periodic reports (Reports Module V8, section 2.3).

Pure functions, no database:

- ``end_date_for(start, value, unit)``: days = start + N days; weeks = start + 7 x N
  days; months = start + N calendar months on the same day of the month, or the last
  day of the target month when that day does not exist (31 Jan + 1 month = 28/29 Feb).
  The calculation always starts from the cycle's own start date; the end date is
  inclusive and nothing is subtracted.
- ``validity_color(...)``: None for preparation and inactive reports; gray when the
  current cycle has no end date or the report has no reminder days; otherwise green
  before the reminder window, yellow from its first day through the end date
  inclusive, red from the next day.
- ``today_il()``: business dates use Asia/Jerusalem.
"""
from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from backend.models.periodic_report import LifecycleState, PeriodicityUnit

ISRAEL_TZ = ZoneInfo("Asia/Jerusalem")


class ValidityColor:
    GRAY = "gray"
    GREEN = "green"
    YELLOW = "yellow"
    RED = "red"


def today_il() -> date:
    return datetime.now(ISRAEL_TZ).date()


def add_months(start: date, months: int) -> date:
    month_index = start.month - 1 + months
    year, month = start.year + month_index // 12, month_index % 12 + 1
    return date(year, month, min(start.day, calendar.monthrange(year, month)[1]))


def end_date_for(start: date, value: int, unit: str) -> date:
    if unit == PeriodicityUnit.DAY:
        return start + timedelta(days=value)
    if unit == PeriodicityUnit.WEEK:
        return start + timedelta(days=7 * value)
    if unit == PeriodicityUnit.MONTH:
        return add_months(start, value)
    raise ValueError(f"Unknown periodicity unit: {unit}")


def validity_color(lifecycle_state: str, end_date: date | None, reminder_days: int | None,
                   today: date | None = None) -> str | None:
    if lifecycle_state != LifecycleState.ACTIVE:
        return None
    if end_date is None or reminder_days is None:
        return ValidityColor.GRAY
    today = today or today_il()
    if today > end_date:
        return ValidityColor.RED
    if today >= end_date - timedelta(days=reminder_days):
        return ValidityColor.YELLOW
    return ValidityColor.GREEN
