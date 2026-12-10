from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Date, and_, cast, func, or_, select
from sqlalchemy.orm import Session

from app.api.dependencies import Principal, require_lead_or_admin
from app.core.config import get_settings
from app.db.session import get_db
from app.models import (
    AttendanceDailySummary,
    AttendanceEntry,
    AttendanceExclusion,
    LeaveRequest,
    Profile,
    Role,
    TaskRecord,
    UserRole,
)
from app.services.attendance_exclusions import attendance_eligible_profile, attendance_exclusion_matches_profile

router = APIRouter(prefix="/reports", tags=["reports"])
NORMAL_HOURS = Decimal("9.00")


def _timezone() -> tuple[str, ZoneInfo]:
    name = get_settings().app_timezone or "Asia/Kolkata"
    try:
        return name, ZoneInfo(name)
    except Exception:
        return "Asia/Kolkata", ZoneInfo("Asia/Kolkata")


def _report_dates(from_date: date | None, to_date: date | None, tz: ZoneInfo) -> tuple[date, date]:
    today = datetime.now(tz).date()
    end = to_date or today
    start = from_date or (end - timedelta(days=29))
    if end > today:
        raise HTTPException(422, "to_date cannot be in the future")
    if start > end:
        raise HTTPException(422, "from_date must be on or before to_date")
    if (end - start).days + 1 > 366:
        raise HTTPException(422, "Reports can cover at most 366 days")
    return start, end


def _utc_bounds(start: date, end: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    start_local = datetime.combine(start, time.min, tzinfo=tz)
    end_local = datetime.combine(end + timedelta(days=1), time.min, tzinfo=tz)
    return start_local.astimezone(timezone.utc), end_local.astimezone(timezone.utc)


def _employee_scope(user: Principal):
    employee_users = select(UserRole.user_id).join(Role, Role.id == UserRole.role_id).where(
        func.lower(Role.name) == "employee"
    )
    management_users = select(UserRole.user_id).join(Role, Role.id == UserRole.role_id).where(
        func.lower(Role.name).in_(("admin", "lead"))
    )
    employee_filter = and_(
        Profile.is_active.is_(True),
        Profile.id.in_(employee_users),
        Profile.id.not_in(management_users),
    )
    return employee_filter


def _leave_scope(user: Principal):
    return True


def _task_scope(user: Principal):
    return True


def _date_series(start: date, end: date) -> dict[date, dict[str, int | bool]]:
    return {
        start + timedelta(days=offset): {
            "attendance_eligible": 0,
            "attendance_present": 0,
            "clocked_in": 0,
            "completed": 0,
            "short_hours": 0,
            "leave_submitted": 0,
            "leave_approved": 0,
            "tasks_created": 0,
            "tasks_completed": 0,
            "tasks_overdue": 0,
            "attendance_provisional": False,
        }
        for offset in range((end - start).days + 1)
    }


def _full_day_approved_leave_by_date(
    db: Session,
    user: Principal,
    start: date,
    end: date,
    lower: datetime,
    upper: datetime,
    tz: ZoneInfo,
) -> dict[date, set[UUID]]:
    query = (
        select(LeaveRequest.employee_id, LeaveRequest.start_at, LeaveRequest.end_at)
        .join(Profile, Profile.id == LeaveRequest.employee_id)
        .where(
            Profile.is_active.is_(True),
            _employee_scope(user),
            LeaveRequest.status == "approved",
            LeaveRequest.leave_type != "wfh",
            LeaveRequest.duration_days >= 1,
            LeaveRequest.start_at < upper,
            LeaveRequest.end_at > lower,
        )
    )
    by_date: dict[date, set[UUID]] = defaultdict(set)
    for employee_id, start_at, end_at in db.execute(query).all():
        if start_at.tzinfo is None:
            start_at = start_at.replace(tzinfo=timezone.utc)
        if end_at.tzinfo is None:
            end_at = end_at.replace(tzinfo=timezone.utc)
        first = max(start, start_at.astimezone(tz).date())
        end_local = end_at.astimezone(tz)
        last = end_local.date()
        if end_local.timetz().replace(tzinfo=None) == time.min:
            last -= timedelta(days=1)
        last = min(end, last)
        current = first
        while current <= last:
            by_date[current].add(employee_id)
            current += timedelta(days=1)
    return by_date


def _attendance_report(
    db: Session,
    user: Principal,
    start: date,
    end: date,
    tz: ZoneInfo,
    today: date,
    daily: dict[date, dict[str, int | bool]],
) -> dict:
    active_count = db.scalar(
        select(func.count(func.distinct(Profile.id))).where(_employee_scope(user))
    ) or 0
    lower, upper = _utc_bounds(start, end, tz)
    ineligible_by_date = _full_day_approved_leave_by_date(db, user, start, end, lower, upper, tz)
    for profile_id, starts_on, ends_on in db.execute(
        select(Profile.id, AttendanceExclusion.starts_on, AttendanceExclusion.ends_on)
        .join(AttendanceExclusion, attendance_exclusion_matches_profile())
        .where(
            _employee_scope(user),
            AttendanceExclusion.starts_on <= end,
            or_(AttendanceExclusion.ends_on.is_(None), AttendanceExclusion.ends_on > start),
        )
    ):
        day = max(start, starts_on)
        end_exclusive = min(end + timedelta(days=1), ends_on) if ends_on else end + timedelta(days=1)
        while day < end_exclusive:
            ineligible_by_date[day].add(profile_id)
            day += timedelta(days=1)

    entries = db.execute(
        select(
            AttendanceEntry.date,
            AttendanceEntry.user_id,
            AttendanceEntry.exit_time,
            AttendanceEntry.working_hours,
            AttendanceDailySummary.is_short_hours,
        )
        .join(Profile, Profile.id == AttendanceEntry.user_id)
        .outerjoin(
            AttendanceDailySummary,
            (AttendanceDailySummary.user_id == AttendanceEntry.user_id)
            & (AttendanceDailySummary.date == AttendanceEntry.date),
        )
        .where(
            Profile.is_active.is_(True),
            _employee_scope(user),
            AttendanceEntry.date >= start,
            AttendanceEntry.date <= end,
            attendance_eligible_profile(AttendanceEntry.date),
        )
    ).all()

    for entry_date, employee_id, exit_time, working_hours, summary_short in entries:
        if entry_date.weekday() >= 5 or employee_id in ineligible_by_date.get(entry_date, set()):
            continue
        day = daily[entry_date]
        hours = working_hours if working_hours is not None else Decimal("0.00")
        if exit_time is None:
            day["clocked_in"] += 1
        else:
            day["completed"] += 1
            if bool(summary_short) or hours < NORMAL_HOURS:
                day["short_hours"] += 1

    eligible_days = 0
    present_days = 0
    clocked_in = 0
    completed = 0
    short_hours = 0
    for day_date, values in daily.items():
        provisional = day_date == today
        values["attendance_provisional"] = provisional
        if day_date.weekday() < 5 and not provisional:
            values["attendance_eligible"] = max(active_count - len(ineligible_by_date.get(day_date, set())), 0)
        values["attendance_present"] = 0 if provisional else values["clocked_in"] + values["completed"]
        eligible_days += values["attendance_eligible"]
        present_days += values["attendance_present"]
        if not provisional:
            clocked_in += values["clocked_in"]
            completed += values["completed"]
            short_hours += values["short_hours"]

    return {
        "eligible_employee_days": eligible_days,
        "present_employee_days": present_days,
        "presence_rate_percent": round(present_days / eligible_days * 100, 1) if eligible_days else 0.0,
        "clocked_in": clocked_in,
        "completed": completed,
        "short_hours": short_hours,
    }


def _leave_report(
    db: Session,
    user: Principal,
    tz_name: str,
    lower: datetime,
    upper: datetime,
    daily: dict[date, dict[str, int | bool]],
) -> tuple[dict, list[dict[str, str | int]], list[dict[str, str | int]]]:
    overlap = (
        LeaveRequest.start_at < upper,
        LeaveRequest.end_at > lower,
        _leave_scope(user),
    )
    totals_row = db.execute(
        select(
            func.count(LeaveRequest.id),
            func.count(LeaveRequest.id).filter(LeaveRequest.status == "pending"),
            func.count(LeaveRequest.id).filter(LeaveRequest.status == "approved"),
            func.count(LeaveRequest.id).filter(LeaveRequest.status == "rejected"),
        ).where(*overlap)
    ).one()

    status_rows = db.execute(
        select(LeaveRequest.status, func.count(LeaveRequest.id))
        .where(*overlap)
        .group_by(LeaveRequest.status)
        .order_by(LeaveRequest.status)
    ).all()
    type_rows = db.execute(
        select(LeaveRequest.leave_type, func.count(LeaveRequest.id))
        .where(*overlap)
        .group_by(LeaveRequest.leave_type)
        .order_by(LeaveRequest.leave_type)
    ).all()

    created_day = cast(func.timezone(tz_name, LeaveRequest.created_at), Date)
    created_rows = db.execute(
        select(created_day, func.count(LeaveRequest.id))
        .where(*overlap, LeaveRequest.created_at >= lower, LeaveRequest.created_at < upper)
        .group_by(created_day)
    ).all()
    approved_day = cast(func.timezone(tz_name, LeaveRequest.decided_at), Date)
    approved_rows = db.execute(
        select(approved_day, func.count(LeaveRequest.id))
        .where(
            *overlap,
            LeaveRequest.status == "approved",
            LeaveRequest.decided_at.is_not(None),
            LeaveRequest.decided_at >= lower,
            LeaveRequest.decided_at < upper,
        )
        .group_by(approved_day)
    ).all()
    for event_day, count in created_rows:
        if event_day in daily:
            daily[event_day]["leave_submitted"] = int(count)
    for event_day, count in approved_rows:
        if event_day in daily:
            daily[event_day]["leave_approved"] = int(count)

    return (
        {
            "requests": int(totals_row[0] or 0),
            "pending": int(totals_row[1] or 0),
            "approved": int(totals_row[2] or 0),
            "rejected": int(totals_row[3] or 0),
        },
        [{"status": str(status), "count": int(count)} for status, count in status_rows],
        [{"type": str(leave_type), "count": int(count)} for leave_type, count in type_rows],
    )


def _task_report(
    db: Session,
    user: Principal,
    start: date,
    end: date,
    tz_name: str,
    lower: datetime,
    upper: datetime,
    today: date,
    daily: dict[date, dict[str, int | bool]],
) -> tuple[dict, list[dict[str, str | int]]]:
    scope = _task_scope(user)
    created_in_range = (TaskRecord.created_at >= lower, TaskRecord.created_at < upper)
    created_day = cast(func.timezone(tz_name, TaskRecord.created_at), Date)
    created_rows = db.execute(
        select(created_day, TaskRecord.status, func.count(TaskRecord.id))
        .where(scope, *created_in_range)
        .group_by(created_day, TaskRecord.status)
    ).all()
    status_counts: dict[str, int] = defaultdict(int)
    created_count = 0
    for event_day, status, count in created_rows:
        count = int(count)
        created_count += count
        status_counts[str(status)] += count
        if event_day in daily:
            daily[event_day]["tasks_created"] += count

    open_count = int(db.scalar(
        select(func.count(TaskRecord.id)).where(
            scope,
            TaskRecord.status != "Done",
        )
    ) or 0)

    completed_day = cast(func.timezone(tz_name, TaskRecord.completed_at), Date)
    completed_rows = db.execute(
        select(completed_day, func.count(TaskRecord.id))
        .where(
            scope,
            TaskRecord.completed_at.is_not(None),
            TaskRecord.completed_at >= lower,
            TaskRecord.completed_at < upper,
        )
        .group_by(completed_day)
    ).all()
    completed_count = 0
    for event_day, count in completed_rows:
        count = int(count)
        completed_count += count
        if event_day in daily:
            daily[event_day]["tasks_completed"] += count

    overdue_count = int(db.scalar(
        select(func.count(TaskRecord.id)).where(
            scope,
            TaskRecord.due_date.is_not(None),
            TaskRecord.due_date < today,
            TaskRecord.status != "Done",
        )
    ) or 0)
    overdue_rows = db.execute(
        select(TaskRecord.due_date, func.count(TaskRecord.id))
        .where(
            scope,
            TaskRecord.due_date >= start,
            TaskRecord.due_date <= end,
            TaskRecord.due_date < today,
            TaskRecord.status != "Done",
        )
        .group_by(TaskRecord.due_date)
    ).all()
    for due_day, count in overdue_rows:
        count = int(count)
        if due_day in daily:
            daily[due_day]["tasks_overdue"] += count

    return (
        {
            "created": created_count,
            "completed": completed_count,
            "open": open_count,
            "overdue": overdue_count,
        },
        [{"status": status, "count": count} for status, count in sorted(status_counts.items())],
    )


@router.get("/overview")
def report_overview(
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    user: Principal = Depends(require_lead_or_admin),
    db: Session = Depends(get_db),
) -> dict:
    """Return privacy-preserving attendance, leave and task aggregates for the caller's scope."""
    tz_name, tz = _timezone()
    start, end = _report_dates(from_date, to_date, tz)
    lower, upper = _utc_bounds(start, end, tz)
    today = datetime.now(tz).date()
    daily = _date_series(start, end)

    attendance = _attendance_report(db, user, start, end, tz, today, daily)
    leave, leave_by_status, leave_by_type = _leave_report(
        db, user, tz_name, lower, upper, daily
    )
    tasks, task_by_status = _task_report(
        db, user, start, end, tz_name, lower, upper, today, daily
    )

    result = {
        "from_date": start.isoformat(),
        "to_date": end.isoformat(),
        "timezone": tz_name,
        "scope": "organization",
        "attendance_provisional_dates": [today.isoformat()] if start <= today <= end else [],
        "totals": {
            "attendance": attendance,
            "leave": leave,
            "tasks": tasks,
        },
        "daily": [
            {"date": day.isoformat(), **values}
            for day, values in sorted(daily.items())
        ],
        "leave_by_status": leave_by_status,
        "leave_by_type": leave_by_type,
        "task_by_status": task_by_status,
    }

    if "Admin" in user.roles:
        employee_users = select(UserRole.user_id).join(Role, Role.id == UserRole.role_id).where(
            func.lower(Role.name) == "employee"
        )
        management_users = select(UserRole.user_id).join(Role, Role.id == UserRole.role_id).where(
            func.lower(Role.name).in_(("admin", "lead"))
        )
        result["headcount"] = {
            "active_employees": int(db.scalar(
                select(func.count(func.distinct(Profile.id))).where(
                    Profile.is_active.is_(True),
                    Profile.id.in_(employee_users),
                    Profile.id.not_in(management_users),
                )
            ) or 0)
        }
    return result
