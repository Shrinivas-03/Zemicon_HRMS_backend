from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
import logging
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import (
    AttendanceDailySummary,
    AttendanceEntry,
    LeaveRequest,
    NotificationRecord,
    Profile,
    Role,
    Team,
    TeamMembership,
    UserRole,
)

logger = logging.getLogger(__name__)

NORMAL_HOURS_REQUIREMENT = Decimal("9.00")


def get_current_date(tz_name: str | None = None) -> date:
    tz = ZoneInfo(tz_name or get_settings().app_timezone or "Asia/Kolkata")
    return datetime.now(tz).date()


def get_current_time(tz_name: str | None = None) -> datetime:
    tz = ZoneInfo(tz_name or get_settings().app_timezone or "Asia/Kolkata")
    return datetime.now(tz)


def _find_leads_for_employee(db: Session, employee_id: UUID) -> list[Profile]:
    """Find responsible team lead(s) for an employee, or workspace admins if no lead found."""
    team_ids = db.scalars(
        select(TeamMembership.team_id).where(TeamMembership.user_id == employee_id)
    ).all()

    leads: dict[UUID, Profile] = {}
    if team_ids:
        lead_members = db.scalars(
            select(Profile)
            .join(TeamMembership, TeamMembership.user_id == Profile.id)
            .where(
                TeamMembership.team_id.in_(team_ids),
                TeamMembership.is_lead.is_(True),
                Profile.is_active.is_(True),
            )
        ).all()
        for l in lead_members:
            leads[l.id] = l

    if not leads:
        admin_profiles = db.scalars(
            select(Profile)
            .join(UserRole, UserRole.user_id == Profile.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(func.lower(Role.name) == "admin", Profile.is_active.is_(True))
        ).all()
        for a in admin_profiles:
            leads[a.id] = a

    return list(leads.values())


def get_today_attendance(db: Session, user_id: UUID, tz_name: str | None = None) -> dict:
    """Return today's attendance record and status for the specified user."""
    today = get_current_date(tz_name)
    tz_str = tz_name or get_settings().app_timezone or "Asia/Kolkata"

    entry = db.scalar(
        select(AttendanceEntry).where(
            AttendanceEntry.user_id == user_id,
            AttendanceEntry.date == today,
        )
    )

    if not entry:
        return {
            "date": today.isoformat(),
            "status": "NOT_CLOCKED_IN",
            "entry_time": None,
            "exit_time": None,
            "working_hours": None,
            "is_clocked_in": False,
            "is_completed": False,
            "timezone": tz_str,
            "daily_requirement_hours": float(NORMAL_HOURS_REQUIREMENT),
        }

    is_clocked_in = entry.entry_time is not None and entry.exit_time is None
    is_completed = entry.entry_time is not None and entry.exit_time is not None

    status = "COMPLETED" if is_completed else "CLOCKED_IN"

    return {
        "id": str(entry.id),
        "date": entry.date.isoformat(),
        "status": status,
        "entry_time": entry.entry_time.isoformat() if entry.entry_time else None,
        "exit_time": entry.exit_time.isoformat() if entry.exit_time else None,
        "working_hours": float(entry.working_hours) if entry.working_hours is not None else None,
        "is_clocked_in": is_clocked_in,
        "is_completed": is_completed,
        "timezone": entry.timezone,
        "daily_requirement_hours": float(NORMAL_HOURS_REQUIREMENT),
    }


def record_entry(db: Session, user_id: UUID, tz_name: str | None = None) -> dict:
    """Record daily clock-in timestamp. Enforces 1 entry per day."""
    tz_str = tz_name or get_settings().app_timezone or "Asia/Kolkata"
    today = get_current_date(tz_str)
    now_utc = datetime.now(timezone.utc)

    existing = db.scalar(
        select(AttendanceEntry).where(
            AttendanceEntry.user_id == user_id,
            AttendanceEntry.date == today,
        )
    )
    if existing:
        raise HTTPException(status_code=400, detail="Daily entry already recorded for today.")

    entry = AttendanceEntry(
        id=uuid4(),
        user_id=user_id,
        date=today,
        entry_time=now_utc,
        exit_time=None,
        working_hours=None,
        timezone=tz_str,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)

    logger.info("Recorded clock-in for user %s on %s at %s", user_id, today, now_utc)
    return get_today_attendance(db, user_id, tz_str)


def record_exit(db: Session, user_id: UUID, tz_name: str | None = None) -> dict:
    """Record daily clock-out timestamp. Prevents exit before entry and calculates working hours."""
    tz_str = tz_name or get_settings().app_timezone or "Asia/Kolkata"
    today = get_current_date(tz_str)
    now_utc = datetime.now(timezone.utc)

    entry = db.scalar(
        select(AttendanceEntry).where(
            AttendanceEntry.user_id == user_id,
            AttendanceEntry.date == today,
        )
    )
    if not entry:
        raise HTTPException(
            status_code=400,
            detail="Cannot record exit before entry. Please clock in first.",
        )

    if entry.exit_time is not None:
        raise HTTPException(
            status_code=400,
            detail="Daily exit has already been recorded for today.",
        )

    # Calculate working hours
    entry_time = entry.entry_time
    if entry_time.tzinfo is None:
        entry_time = entry_time.replace(tzinfo=timezone.utc)
    diff_seconds = max((now_utc - entry_time).total_seconds(), 0.0)
    hours = Decimal(str(round(diff_seconds / 3600.0, 2)))

    entry.exit_time = now_utc
    entry.working_hours = hours
    db.commit()
    db.refresh(entry)

    logger.info(
        "Recorded clock-out for user %s on %s at %s (Worked: %s hours)",
        user_id,
        today,
        now_utc,
        hours,
    )
    return get_today_attendance(db, user_id, tz_str)


def get_employee_attendance_history(
    db: Session,
    user_id: UUID,
    start_date: date,
    end_date: date,
    tz_name: str | None = None,
) -> dict:
    """Return employee attendance history and analytics across a date range."""
    entries = db.scalars(
        select(AttendanceEntry)
        .where(
            AttendanceEntry.user_id == user_id,
            AttendanceEntry.date >= start_date,
            AttendanceEntry.date <= end_date,
        )
        .order_by(AttendanceEntry.date.desc())
    ).all()

    summaries = db.scalars(
        select(AttendanceDailySummary)
        .where(
            AttendanceDailySummary.user_id == user_id,
            AttendanceDailySummary.date >= start_date,
            AttendanceDailySummary.date <= end_date,
        )
        .order_by(AttendanceDailySummary.date.desc())
    ).all()

    summary_map = {s.date: s for s in summaries}

    total_hours = Decimal("0.00")
    days_present = 0
    days_below_9 = 0
    records = []

    for entry in entries:
        hours = entry.working_hours or Decimal("0.00")
        total_hours += hours
        if entry.entry_time:
            days_present += 1
        if hours < NORMAL_HOURS_REQUIREMENT and entry.exit_time is not None:
            days_below_9 += 1

        summary = summary_map.get(entry.date)
        status_label = "Present"
        if summary and summary.leave_status:
            status_label = summary.leave_status
        elif entry.exit_time is not None:
            status_label = "Full Day (>= 9h)" if hours >= NORMAL_HOURS_REQUIREMENT else "Short Hours (< 9h)"
        elif entry.entry_time is not None:
            status_label = "In Progress"

        records.append({
            "id": str(entry.id),
            "date": entry.date.isoformat(),
            "entry_time": entry.entry_time.isoformat() if entry.entry_time else None,
            "exit_time": entry.exit_time.isoformat() if entry.exit_time else None,
            "working_hours": float(hours),
            "status": status_label,
            "is_short_hours": hours < NORMAL_HOURS_REQUIREMENT and entry.exit_time is not None,
            "consecutive_short_days": summary.consecutive_short_days_count if summary else 0,
            "timezone": entry.timezone,
        })

    avg_hours = float(round(total_hours / max(days_present, 1), 2)) if days_present > 0 else 0.0

    return {
        "user_id": str(user_id),
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "total_hours": float(total_hours),
        "days_present": days_present,
        "days_below_9_hours": days_below_9,
        "normal_daily_requirement": float(NORMAL_HOURS_REQUIREMENT),
        "average_daily_hours": avg_hours,
        "records": records,
    }


def get_team_attendance_overview(
    db: Session,
    lead_team_ids: list[UUID],
    target_date: date,
    tz_name: str | None = None,
) -> dict:
    """Return attendance reports and analytics for a lead's assigned teams."""
    members = db.scalars(
        select(Profile)
        .join(TeamMembership, TeamMembership.user_id == Profile.id)
        .where(
            TeamMembership.team_id.in_(lead_team_ids),
            Profile.is_active.is_(True),
        )
        .distinct()
    ).all()

    member_ids = [m.id for m in members]
    entries = db.scalars(
        select(AttendanceEntry).where(
            AttendanceEntry.user_id.in_(member_ids),
            AttendanceEntry.date == target_date,
        )
    ).all()
    entry_map = {e.user_id: e for e in entries}

    summaries = db.scalars(
        select(AttendanceDailySummary).where(
            AttendanceDailySummary.user_id.in_(member_ids),
            AttendanceDailySummary.date == target_date,
        )
    ).all()
    summary_map = {s.user_id: s for s in summaries}

    items = []
    clocked_in_count = 0
    completed_count = 0
    short_hours_count = 0

    for m in members:
        e = entry_map.get(m.id)
        s = summary_map.get(m.id)
        hours = float(e.working_hours) if (e and e.working_hours) else 0.0

        if e and e.entry_time and not e.exit_time:
            clocked_in_count += 1
            status = "Clocked In"
        elif e and e.exit_time:
            completed_count += 1
            status = "Completed"
            if hours < float(NORMAL_HOURS_REQUIREMENT):
                short_hours_count += 1
        else:
            status = "Not Clocked In"

        items.append({
            "user_id": str(m.id),
            "name": m.name,
            "email": m.email,
            "department": m.department,
            "status": status,
            "entry_time": e.entry_time.isoformat() if (e and e.entry_time) else None,
            "exit_time": e.exit_time.isoformat() if (e and e.exit_time) else None,
            "working_hours": hours,
            "is_short_hours": bool(s and s.is_short_hours) or (hours < float(NORMAL_HOURS_REQUIREMENT) and e is not None and e.exit_time is not None),
            "consecutive_short_days": s.consecutive_short_days_count if s else 0,
        })

    return {
        "date": target_date.isoformat(),
        "total_team_members": len(members),
        "clocked_in_count": clocked_in_count,
        "completed_count": completed_count,
        "short_hours_count": short_hours_count,
        "members": items,
    }


def get_organization_attendance_overview(
    db: Session,
    target_date: date,
    tz_name: str | None = None,
) -> dict:
    """Return organization-wide attendance analytics for Admins."""
    employees = db.scalars(
        select(Profile).where(Profile.is_active.is_(True)).order_by(Profile.name)
    ).all()
    employee_ids = [e.id for e in employees]

    entries = db.scalars(
        select(AttendanceEntry).where(
            AttendanceEntry.user_id.in_(employee_ids),
            AttendanceEntry.date == target_date,
        )
    ).all()
    entry_map = {e.user_id: e for e in entries}

    summaries = db.scalars(
        select(AttendanceDailySummary).where(
            AttendanceDailySummary.user_id.in_(employee_ids),
            AttendanceDailySummary.date == target_date,
        )
    ).all()
    summary_map = {s.user_id: s for s in summaries}

    items = []
    clocked_in_count = 0
    completed_count = 0
    short_hours_count = 0
    total_hours_sum = 0.0

    for emp in employees:
        e = entry_map.get(emp.id)
        s = summary_map.get(emp.id)
        hours = float(e.working_hours) if (e and e.working_hours) else 0.0
        total_hours_sum += hours

        if e and e.entry_time and not e.exit_time:
            clocked_in_count += 1
            status = "Clocked In"
        elif e and e.exit_time:
            completed_count += 1
            status = "Completed"
            if hours < float(NORMAL_HOURS_REQUIREMENT):
                short_hours_count += 1
        else:
            status = "Not Clocked In"

        items.append({
            "user_id": str(emp.id),
            "name": emp.name,
            "email": emp.email,
            "department": emp.department,
            "role": emp.role,
            "status": status,
            "entry_time": e.entry_time.isoformat() if (e and e.entry_time) else None,
            "exit_time": e.exit_time.isoformat() if (e and e.exit_time) else None,
            "working_hours": hours,
            "is_short_hours": bool(s and s.is_short_hours) or (hours < float(NORMAL_HOURS_REQUIREMENT) and e is not None and e.exit_time is not None),
            "consecutive_short_days": s.consecutive_short_days_count if s else 0,
        })

    presence_rate = round((clocked_in_count + completed_count) / max(len(employees), 1) * 100, 1)

    return {
        "date": target_date.isoformat(),
        "total_employees": len(employees),
        "present_count": clocked_in_count + completed_count,
        "presence_rate_percent": presence_rate,
        "clocked_in_count": clocked_in_count,
        "completed_count": completed_count,
        "short_hours_count": short_hours_count,
        "total_hours_worked": round(total_hours_sum, 2),
        "employees": items,
    }


def finalize_daily_attendance(
    db: Session,
    target_date: date | None = None,
    tz_name: str | None = None,
) -> dict:
    """
    Finalize daily attendance records and evaluate Section 4.2 consecutive short-hours alert rule:
    When an employee records < 9 hours on two consecutive working days, create a notification for
    the responsible Lead. Non-working days (weekends) and approved full-day leave are excluded.
    A day >= 9 hours resets the consecutive sequence.
    """
    if target_date is None:
        target_date = get_current_date(tz_name)

    is_weekend = target_date.weekday() in (5, 6)  # 5=Saturday, 6=Sunday

    active_employees = db.scalars(
        select(Profile).where(Profile.is_active.is_(True))
    ).all()

    processed_count = 0
    short_hours_detected = 0
    alerts_generated = 0

    for emp in active_employees:
        # Check approved full-day leave
        start_bound = datetime.combine(target_date, time.max, timezone.utc)
        end_bound = datetime.combine(target_date, time.min, timezone.utc)
        approved_leave = db.scalar(
            select(LeaveRequest).where(
                LeaveRequest.employee_id == emp.id,
                LeaveRequest.status.in_(("approved", "Approved")),
                LeaveRequest.leave_type != "wfh",
                LeaveRequest.start_at <= start_bound,
                LeaveRequest.end_at >= end_bound,
            )
        )

        existing_summary = db.scalar(
            select(AttendanceDailySummary).where(
                AttendanceDailySummary.user_id == emp.id,
                AttendanceDailySummary.date == target_date,
            )
        )

        if is_weekend:
            # Weekend is not counted as a short working day and does not break sequence
            if not existing_summary:
                db.add(AttendanceDailySummary(
                    id=uuid4(),
                    user_id=emp.id,
                    date=target_date,
                    total_hours=Decimal("0.00"),
                    is_short_hours=False,
                    consecutive_short_days_count=0,
                    leave_status="Weekend",
                ))
            continue

        if approved_leave:
            # Approved full-day leave is not counted as a short working day
            if not existing_summary:
                db.add(AttendanceDailySummary(
                    id=uuid4(),
                    user_id=emp.id,
                    date=target_date,
                    total_hours=Decimal("0.00"),
                    is_short_hours=False,
                    consecutive_short_days_count=0,
                    leave_status="Approved Leave",
                ))
            continue

        # Regular working day: evaluate actual hours
        entry = db.scalar(
            select(AttendanceEntry).where(
                AttendanceEntry.user_id == emp.id,
                AttendanceEntry.date == target_date,
            )
        )

        working_hours = entry.working_hours if (entry and entry.working_hours) else Decimal("0.00")
        is_short = working_hours < NORMAL_HOURS_REQUIREMENT

        if not is_short:
            # >= 9 hours resets the consecutive short-hours sequence
            consecutive_count = 0
        else:
            short_hours_detected += 1
            # Find previous working day summary (excluding weekends and approved leaves)
            prev_summary = db.scalar(
                select(AttendanceDailySummary)
                .where(
                    AttendanceDailySummary.user_id == emp.id,
                    AttendanceDailySummary.date < target_date,
                    AttendanceDailySummary.leave_status.is_(None),
                )
                .order_by(AttendanceDailySummary.date.desc())
            )
            prev_count = prev_summary.consecutive_short_days_count if prev_summary else 0
            consecutive_count = prev_count + 1

            # Trigger Section 4.2 consecutive short-hours alert when sequence reaches 2
            if consecutive_count == 2:
                prev_date_str = prev_summary.date.isoformat() if prev_summary else "previous working day"
                prev_hours_str = str(prev_summary.total_hours) if prev_summary else "<9.0"

                leads = _find_leads_for_employee(db, emp.id)
                alert_title = "Consecutive Short-Hours Alert"
                alert_message = (
                    f"Short-hours alert: {emp.name} recorded less than 9 hours on two consecutive working days "
                    f"({prev_date_str}: {prev_hours_str}h, {target_date.isoformat()}: {working_hours}h)."
                )

                for lead in leads:
                    # Check if an alert notification for this employee and target_date was already created
                    existing_notif = db.scalar(
                        select(NotificationRecord).where(
                            NotificationRecord.user_id == lead.id,
                            NotificationRecord.event_type == "attendance_consecutive_short_hours",
                            NotificationRecord.message.contains(f"{target_date.isoformat()}: {working_hours}h"),
                        )
                    )
                    if not existing_notif:
                        db.add(NotificationRecord(
                            id=uuid4(),
                            user_id=lead.id,
                            event_type="attendance_consecutive_short_hours",
                            title=alert_title,
                            message=alert_message,
                            link_url="/attendance",
                        ))
                        alerts_generated += 1
                        logger.info("Created short-hours alert notification for lead %s", lead.email)

        if existing_summary:
            existing_summary.total_hours = working_hours
            existing_summary.is_short_hours = is_short
            existing_summary.consecutive_short_days_count = consecutive_count
            existing_summary.leave_status = None
            existing_summary.finalized_at = datetime.now(timezone.utc)
        else:
            db.add(AttendanceDailySummary(
                id=uuid4(),
                user_id=emp.id,
                date=target_date,
                total_hours=working_hours,
                is_short_hours=is_short,
                consecutive_short_days_count=consecutive_count,
                leave_status=None,
            ))

        processed_count += 1

    db.commit()
    logger.info(
        "Finalized attendance for %s. Processed: %d, Short hours: %d, Alerts: %d",
        target_date,
        processed_count,
        short_hours_detected,
        alerts_generated,
    )
    return {
        "date": target_date.isoformat(),
        "employees_processed": processed_count,
        "short_hours_detected": short_hours_detected,
        "alerts_generated": alerts_generated,
    }
