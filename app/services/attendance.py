from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
import hashlib
import logging
import math
import secrets
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import (
    AttendanceDailySummary,
    AttendanceChallenge,
    AttendanceEntry,
    AttendanceExclusion,
    AuditLog,
    DailyUpdate,
    LeaveRequest,
    Profile,
    Role,
    UserAccount,
    UserRole,
)

from app.services.attendance_exclusions import attendance_eligible_profile, require_attendance_enabled
from app.services.notification_policy import notify_once

logger = logging.getLogger(__name__)

NORMAL_HOURS_REQUIREMENT = Decimal("9.00")
ATTENDANCE_CHALLENGE_LIFETIME = timedelta(minutes=2)
ATTENDANCE_CHALLENGE_RATE_WINDOW = timedelta(minutes=10)
ATTENDANCE_CHALLENGE_MAX_CREATIONS = 5
ATTENDANCE_CHALLENGE_RETENTION = timedelta(days=1)


def get_current_date(tz_name: str | None = None) -> date:
    tz = ZoneInfo(tz_name or get_settings().app_timezone or "Asia/Kolkata")
    return datetime.now(tz).date()


def get_current_time(tz_name: str | None = None) -> datetime:
    tz = ZoneInfo(tz_name or get_settings().app_timezone or "Asia/Kolkata")
    return datetime.now(tz)


def _require_daily_update_for_checkout(db: Session, user_id: UUID, work_date: date) -> None:
    update_id = db.scalar(select(DailyUpdate.id).where(
        DailyUpdate.author_id == user_id,
        DailyUpdate.work_date == work_date,
    ))
    if update_id is None:
        raise HTTPException(409, detail={
            "code": "daily_update_required",
            "message": "Submit today's daily update before checking out.",
        })


def create_attendance_challenge(db: Session, user_id: UUID, action: str) -> dict:
    """Create a two-minute one-time QR capability; persist only its SHA-256 digest."""
    if action not in {"entry", "exit"}:
        raise HTTPException(422, "Unsupported attendance action")

    now = datetime.now(timezone.utc)
    # Lock the profile row so concurrent requests for this user cannot all
    # pass the creation limit before any one of them commits its challenge.
    profile_id = db.scalar(
        select(Profile.id).where(Profile.id == user_id).with_for_update()
    )
    if profile_id is None:
        raise HTTPException(404, "Attendance user not found")
    require_attendance_enabled(db, user_id)
    if action == "exit":
        _require_daily_update_for_checkout(db, user_id, get_current_date())

    # Challenges are valid for only two minutes. Keep a short audit window,
    # while deleting stale rows on the indexed expiry column during issuance.
    db.execute(
        delete(AttendanceChallenge)
        .where(AttendanceChallenge.expires_at < now - ATTENDANCE_CHALLENGE_RETENTION)
        .execution_options(synchronize_session=False)
    )

    window_start = now - ATTENDANCE_CHALLENGE_RATE_WINDOW
    recent_count = db.scalar(
        select(func.count())
        .select_from(AttendanceChallenge)
        .where(
            AttendanceChallenge.user_id == user_id,
            AttendanceChallenge.created_at >= window_start,
        )
    ) or 0
    if recent_count >= ATTENDANCE_CHALLENGE_MAX_CREATIONS:
        oldest_creation = db.scalar(
            select(func.min(AttendanceChallenge.created_at)).where(
                AttendanceChallenge.user_id == user_id,
                AttendanceChallenge.created_at >= window_start,
            )
        )
        retry_after = 1
        if oldest_creation is not None:
            if oldest_creation.tzinfo is None:
                oldest_creation = oldest_creation.replace(tzinfo=timezone.utc)
            retry_after = max(
                1,
                math.ceil(
                    (oldest_creation + ATTENDANCE_CHALLENGE_RATE_WINDOW - now).total_seconds()
                ),
            )
        raise HTTPException(
            429,
            "Too many attendance QR codes were created. Wait briefly before trying again.",
            headers={"Retry-After": str(retry_after)},
        )

    token = secrets.token_urlsafe(32)
    challenge = AttendanceChallenge(
        id=uuid4(),
        user_id=user_id,
        action=action,
        token_hash=hashlib.sha256(token.encode("utf-8")).hexdigest(),
        expires_at=now + ATTENDANCE_CHALLENGE_LIFETIME,
        created_at=now,
    )
    db.add(challenge)
    db.commit()
    return {
        "id": str(challenge.id),
        "challenge_token": token,
        "action": action,
        "expires_at": challenge.expires_at.isoformat(),
    }


def get_attendance_challenge_status(db: Session, user_id: UUID, challenge_id: UUID) -> dict:
    challenge = db.scalar(
        select(AttendanceChallenge).where(
            AttendanceChallenge.id == challenge_id,
            AttendanceChallenge.user_id == user_id,
        )
    )
    if challenge is None:
        raise HTTPException(404, "Attendance QR challenge not found")
    now = datetime.now(timezone.utc)
    expires_at = challenge.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    status = "completed" if challenge.consumed_at else "expired" if expires_at <= now else "pending"
    return {"id": str(challenge.id), "action": challenge.action, "status": status}


def _distance_meters(latitude_a: float, longitude_a: float, latitude_b: float, longitude_b: float) -> float:
    earth_radius_meters = 6_371_000
    lat_a, lat_b = math.radians(latitude_a), math.radians(latitude_b)
    delta_lat = math.radians(latitude_b - latitude_a)
    delta_lon = math.radians(longitude_b - longitude_a)
    haversine = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat_a) * math.cos(lat_b) * math.sin(delta_lon / 2) ** 2
    )
    return earth_radius_meters * 2 * math.asin(math.sqrt(min(1.0, haversine)))


def complete_attendance_challenge(db: Session, token: str, location: dict) -> dict:
    """Consume a valid QR token and record attendance with a conservative geofence check."""
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    # Read the immutable owner ID first, then always acquire locks in the
    # profile -> account -> challenge order. This serializes different live QR
    # tokens for the same employee and avoids deadlocks with cleanup on issue.
    challenge_user_id = db.scalar(
        select(AttendanceChallenge.user_id).where(
            AttendanceChallenge.token_hash == token_hash
        )
    )
    if challenge_user_id is None:
        raise HTTPException(404, "This attendance QR code is invalid")
    profile = db.scalar(
        select(Profile)
        .where(Profile.id == challenge_user_id)
        .with_for_update()
    )
    if profile is None:
        raise HTTPException(404, "This attendance QR code is invalid")

    account = db.scalar(
        select(UserAccount)
        .where(UserAccount.id == challenge_user_id)
        .with_for_update()
    )
    if (
        not profile.is_active
        or account is None
        or not account.is_active
        or profile.email.strip().casefold() != account.email.strip().casefold()
    ):
        raise HTTPException(403, "This attendance QR code is no longer valid for this account")

    current_roles = {
        name.casefold()
        for name in db.scalars(
            select(Role.name)
            .join(UserRole, UserRole.role_id == Role.id)
            .where(UserRole.user_id == challenge_user_id)
        ).all()
    }
    if "admin" in current_roles or not current_roles.intersection({"employee", "lead"}):
        raise HTTPException(403, "An active Employee or Lead account is required for attendance")
    require_attendance_enabled(db, challenge_user_id)

    challenge = db.scalar(
        select(AttendanceChallenge)
        .where(AttendanceChallenge.token_hash == token_hash)
        .with_for_update()
    )
    if challenge is None:
        raise HTTPException(404, "This attendance QR code is invalid")
    if challenge.consumed_at is not None:
        raise HTTPException(410, "This attendance QR code has already been used")

    now = datetime.now(timezone.utc)
    expires_at = challenge.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= now:
        raise HTTPException(410, "This attendance QR code expired. Create a new code on your computer")

    settings = get_settings()
    accuracy = location["accuracy_meters"]
    maximum_accuracy = min(settings.attendance_max_location_accuracy_meters, 100)
    if not math.isfinite(accuracy) or accuracy < 0 or accuracy > maximum_accuracy:
        raise HTTPException(
            422,
            f"Location accuracy must be within ±{maximum_accuracy} m. Enable precise location and retry",
        )

    distance = _distance_meters(
        location["latitude"],
        location["longitude"],
        settings.attendance_office_latitude,
        settings.attendance_office_longitude,
    )
    radius = settings.attendance_geofence_radius_meters
    if radius <= 0 or distance + accuracy > radius:
        raise HTTPException(
            403,
            f"Location is outside the {radius} m office attendance area (reported distance about {round(distance)} m, accuracy ±{round(accuracy)} m)",
        )

    challenge.consumed_at = now
    if challenge.action == "entry":
        record_entry(
            db,
            challenge.user_id,
            latitude=location["latitude"],
            longitude=location["longitude"],
            accuracy_meters=accuracy,
        )
    else:
        record_exit(
            db,
            challenge.user_id,
            latitude=location["latitude"],
            longitude=location["longitude"],
            accuracy_meters=accuracy,
        )
    return {"status": "ok", "action": challenge.action}


def _attendance_location(latitude: float | None, longitude: float | None, accuracy_meters: float | None) -> dict | None:
    if latitude is None or longitude is None or accuracy_meters is None:
        return None
    return {
        "latitude": latitude,
        "longitude": longitude,
        "accuracy_meters": accuracy_meters,
    }


def _local_day_bounds(target_date: date, tz_name: str | None = None) -> tuple[datetime, datetime]:
    tz = ZoneInfo(tz_name or get_settings().app_timezone or "Asia/Kolkata")
    start = datetime.combine(target_date, time.min, tzinfo=tz)
    end = start + timedelta(days=1)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


def _full_day_leave_ids(
    db: Session,
    employee_ids: list[UUID],
    target_date: date,
    tz_name: str | None = None,
) -> set[UUID]:
    """Return employees with approved full-day leave overlapping the local calendar day."""
    if not employee_ids:
        return set()
    start_at, end_at = _local_day_bounds(target_date, tz_name)
    return set(db.scalars(
        select(LeaveRequest.employee_id).where(
            LeaveRequest.employee_id.in_(employee_ids),
            LeaveRequest.status == "approved",
            LeaveRequest.leave_type != "wfh",
            LeaveRequest.duration_days >= 1,
            LeaveRequest.start_at < end_at,
            LeaveRequest.end_at > start_at,
        )
    ).all())


def _find_leads_for_employee(db: Session, _employee_id: UUID) -> list[Profile]:
    """Return all active workspace Leads for organization-wide attendance alerts."""
    return db.scalars(
        select(Profile)
        .join(UserRole, UserRole.user_id == Profile.id)
        .join(Role, Role.id == UserRole.role_id)
        .where(
            func.lower(Role.name) == "lead",
            Profile.is_active.is_(True),
            attendance_eligible_profile(),
        )
        .distinct()
        .order_by(Profile.id)
    ).all()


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
            "entry_location": None,
            "exit_location": None,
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
        "entry_location": _attendance_location(
            entry.entry_latitude, entry.entry_longitude, entry.entry_accuracy_meters,
        ),
        "exit_location": _attendance_location(
            entry.exit_latitude, entry.exit_longitude, entry.exit_accuracy_meters,
        ),
    }


def record_entry(
    db: Session,
    user_id: UUID,
    tz_name: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    accuracy_meters: float | None = None,
) -> dict:
    """Record daily clock-in timestamp. Enforces 1 entry per day."""
    require_attendance_enabled(db, user_id)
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
        entry_latitude=latitude,
        entry_longitude=longitude,
        entry_accuracy_meters=accuracy_meters,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)

    logger.info("Recorded clock-in for user %s on %s at %s", user_id, today, now_utc)
    return get_today_attendance(db, user_id, tz_str)


def record_exit(
    db: Session,
    user_id: UUID,
    tz_name: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    accuracy_meters: float | None = None,
) -> dict:
    """Record daily clock-out timestamp. Prevents exit before entry and calculates working hours."""
    require_attendance_enabled(db, user_id)
    tz_str = tz_name or get_settings().app_timezone or "Asia/Kolkata"
    today = get_current_date(tz_str)
    now_utc = datetime.now(timezone.utc)

    entry = db.scalar(
        select(AttendanceEntry).where(
            AttendanceEntry.user_id == user_id,
            AttendanceEntry.date == today,
        ).with_for_update()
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

    _require_daily_update_for_checkout(db, user_id, today)

    # Calculate working hours
    entry_time = entry.entry_time
    if entry_time.tzinfo is None:
        entry_time = entry_time.replace(tzinfo=timezone.utc)
    diff_seconds = max((now_utc - entry_time).total_seconds(), 0.0)
    hours = Decimal(str(round(diff_seconds / 3600.0, 2)))

    entry.exit_time = now_utc
    entry.working_hours = hours
    entry.exit_latitude = latitude
    entry.exit_longitude = longitude
    entry.exit_accuracy_meters = accuracy_meters
    db.commit()
    db.refresh(entry)

    logger.info(
        "Recorded clock-out for user %s on %s at %s (Worked: %s hours)",
        user_id,
        today,
        now_utc,
        hours,
    )
    # Recompute only this employee's summary. A clock-out must never use a
    # per-user action to finalize every employee in the organization.
    finalize_daily_attendance(db, today, tz_str, employee_ids=[user_id])
    return get_today_attendance(db, user_id, tz_str)


def _recompute_later_attendance_streaks(db: Session, user_id: UUID, corrected_date: date) -> None:
    """Recalculate existing summaries after a corrected date without sending alerts."""
    summaries = db.scalars(
        select(AttendanceDailySummary)
        .where(
            AttendanceDailySummary.user_id == user_id,
            AttendanceDailySummary.date > corrected_date,
        )
        .order_by(AttendanceDailySummary.date)
    ).all()
    if not summaries:
        return

    previous_working_summary = db.scalar(
        select(AttendanceDailySummary)
        .where(
            AttendanceDailySummary.user_id == user_id,
            AttendanceDailySummary.date <= corrected_date,
            AttendanceDailySummary.leave_status.is_(None),
        )
        .order_by(AttendanceDailySummary.date.desc())
    )
    employee_email = db.scalar(select(Profile.email).where(Profile.id == user_id))
    if employee_email is None:
        return

    last_exclusion_end = db.scalar(
        select(func.max(AttendanceExclusion.ends_on)).where(
            AttendanceExclusion.email == employee_email.strip().casefold(),
            AttendanceExclusion.ends_on > AttendanceExclusion.starts_on,
            AttendanceExclusion.ends_on <= corrected_date,
        )
    )
    future_exclusion_ends = db.scalars(
        select(AttendanceExclusion.ends_on)
        .where(
            AttendanceExclusion.email == employee_email.strip().casefold(),
            AttendanceExclusion.ends_on > AttendanceExclusion.starts_on,
            AttendanceExclusion.ends_on > corrected_date,
            AttendanceExclusion.ends_on <= summaries[-1].date,
        )
        .order_by(AttendanceExclusion.ends_on)
    ).all()
    exclusion_index = 0

    for summary in summaries:
        while (
            exclusion_index < len(future_exclusion_ends)
            and future_exclusion_ends[exclusion_index] <= summary.date
        ):
            last_exclusion_end = future_exclusion_ends[exclusion_index]
            exclusion_index += 1

        # Weekends and approved leave have no working-day streak of their own,
        # but the prior working day still seeds the next eligible day.
        if summary.leave_status is not None:
            summary.consecutive_short_days_count = 0
            continue

        if summary.is_short_hours:
            previous_count = 0
            if (
                previous_working_summary is not None
                and (
                    last_exclusion_end is None
                    or previous_working_summary.date >= last_exclusion_end
                )
            ):
                previous_count = previous_working_summary.consecutive_short_days_count
            summary.consecutive_short_days_count = previous_count + 1
        else:
            summary.consecutive_short_days_count = 0

        previous_working_summary = summary


def add_missing_checkout(
    db: Session,
    entry_id: UUID,
    exit_time: datetime,
    *,
    reason: str,
    actor_id: UUID,
    ip_address: str | None = None,
) -> dict:
    """Record one admin-supplied checkout for an entry that has none yet."""
    owner_id = db.scalar(
        select(AttendanceEntry.user_id).where(AttendanceEntry.id == entry_id)
    )
    if owner_id is None:
        raise HTTPException(404, "Attendance entry not found")

    # Match the QR path's profile-before-attendance lock order. This prevents
    # deadlocks with QR checkout, which holds the profile lock before calling
    # record_exit and locking the attendance row.
    profile = db.scalar(
        select(Profile).where(Profile.id == owner_id).with_for_update()
    )
    if profile is None:
        raise HTTPException(404, "Attendance entry not found")

    entry = db.scalar(
        select(AttendanceEntry)
        .where(AttendanceEntry.id == entry_id)
        .with_for_update()
    )
    if entry is None:
        raise HTTPException(404, "Attendance entry not found")
    if entry.user_id != owner_id:
        raise HTTPException(409, "The attendance entry owner changed; reload and try again")
    if entry.exit_time is not None:
        raise HTTPException(409, "This attendance entry already has a checkout")

    timezone_name = entry.timezone or get_settings().app_timezone or "Asia/Kolkata"
    try:
        local_timezone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        raise HTTPException(409, "The attendance entry has an invalid timezone") from None

    entry_time = entry.entry_time
    if entry_time.tzinfo is None:
        entry_time = entry_time.replace(tzinfo=timezone.utc)

    # datetime-local inputs arrive without an offset. Interpret those values in
    # the timezone captured on clock-in, then persist all timestamps in UTC.
    if exit_time.tzinfo is None:
        local_exit_time = exit_time.replace(tzinfo=local_timezone)
    else:
        local_exit_time = exit_time.astimezone(local_timezone)
    if local_exit_time.date() != entry.date:
        raise HTTPException(422, "Checkout must be on the same local date as check-in")
    exit_time_utc = local_exit_time.astimezone(timezone.utc)
    now_utc = datetime.now(timezone.utc)

    if exit_time_utc <= entry_time.astimezone(timezone.utc):
        raise HTTPException(422, "Checkout time must be after the employee's check-in")
    if exit_time_utc > now_utc:
        raise HTTPException(422, "Checkout time cannot be in the future")

    hours = Decimal(str(round((exit_time_utc - entry_time.astimezone(timezone.utc)).total_seconds() / 3600, 2)))
    if hours > Decimal("99.99"):
        raise HTTPException(422, "Checkout time is too far after check-in")

    previous_working_hours = entry.working_hours
    entry.exit_time = exit_time_utc
    entry.working_hours = hours
    db.add(AuditLog(
        actor_id=actor_id,
        action="attendance_missing_checkout_added",
        record_type="attendance_entry",
        record_id=str(entry.id),
        details={
            "employee_id": str(entry.user_id),
            "attendance_date": entry.date.isoformat(),
            "old_exit_time": None,
            "new_exit_time": exit_time_utc.isoformat(),
            "old_working_hours": str(previous_working_hours) if previous_working_hours is not None else None,
            "new_working_hours": f"{hours:.2f}",
            "timezone": timezone_name,
            "reason": reason.strip(),
        },
        ip_address=ip_address,
    ))

    # Recompute this employee's daily summary in the same transaction as the
    # correction and its audit record.
    finalize_daily_attendance(
        db,
        entry.date,
        timezone_name,
        employee_ids=[entry.user_id],
        suppress_alerts=entry.date < get_current_date(timezone_name),
        commit=False,
    )
    _recompute_later_attendance_streaks(db, entry.user_id, entry.date)
    db.commit()
    db.refresh(entry)
    return {
        "attendance_id": str(entry.id),
        "user_id": str(entry.user_id),
        "date": entry.date.isoformat(),
        "exit_time": entry.exit_time.isoformat() if entry.exit_time else None,
        "working_hours": float(entry.working_hours) if entry.working_hours is not None else None,
        "timezone": timezone_name,
    }


def _checkin_role_filters():
    employee_or_lead = select(UserRole.user_id).join(Role, Role.id == UserRole.role_id).where(
        func.lower(Role.name).in_(("employee", "lead")),
    )
    admins = select(UserRole.user_id).join(Role, Role.id == UserRole.role_id).where(
        func.lower(Role.name) == "admin",
    )
    return Profile.id.in_(employee_or_lead), Profile.id.not_in(admins)


def add_missing_checkin(
    db: Session,
    employee_id: UUID,
    target_date: date,
    entry_time: datetime,
    *,
    reason: str,
    actor_id: UUID,
    ip_address: str | None = None,
) -> dict:
    """Record a check-in when the employee has no attendance entry for the date."""
    timezone_name = get_settings().app_timezone or "Asia/Kolkata"
    try:
        local_timezone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        raise HTTPException(409, "The attendance timezone is invalid") from None

    local_entry_time = entry_time.replace(tzinfo=local_timezone)
    entry_time_utc = local_entry_time.astimezone(timezone.utc)
    if local_entry_time.date() != target_date:
        raise HTTPException(422, "Check-in must be on the selected local attendance date")
    if entry_time_utc > datetime.now(timezone.utc):
        raise HTTPException(422, "Check-in time cannot be in the future")
    if entry_time_utc.astimezone(local_timezone).replace(tzinfo=None) != entry_time:
        raise HTTPException(422, "Check-in time does not exist in the attendance timezone")

    # Use the same profile lock as the QR path before checking for an entry.
    if db.scalar(select(Profile.id).where(Profile.id == employee_id).with_for_update()) is None:
        raise HTTPException(404, "Attendance employee not found")
    if db.scalar(select(Profile.id).where(
        Profile.id == employee_id,
        Profile.is_active.is_(True),
        attendance_eligible_profile(target_date),
        *_checkin_role_filters(),
    )) is None:
        raise HTTPException(409, "This employee is not eligible for attendance on the selected date")
    if db.scalar(select(AttendanceEntry.id).where(
        AttendanceEntry.user_id == employee_id,
        AttendanceEntry.date == target_date,
    )) is not None:
        raise HTTPException(409, "This employee already has a check-in on the selected date")

    entry = AttendanceEntry(
        id=uuid4(),
        user_id=employee_id,
        date=target_date,
        entry_time=entry_time_utc,
        timezone=timezone_name,
    )
    db.add(entry)
    db.add(AuditLog(
        actor_id=actor_id,
        action="attendance_missing_checkin_added",
        record_type="attendance_entry",
        record_id=str(entry.id),
        details={
            "employee_id": str(employee_id),
            "attendance_date": target_date.isoformat(),
            "old_entry_time": None,
            "new_entry_time": entry_time_utc.isoformat(),
            "timezone": timezone_name,
            "reason": reason.strip(),
        },
        ip_address=ip_address,
    ))
    finalize_daily_attendance(
        db,
        target_date,
        timezone_name,
        employee_ids=[employee_id],
        suppress_alerts=True,
        commit=False,
    )
    _recompute_later_attendance_streaks(db, employee_id, target_date)
    db.commit()
    return {
        "attendance_id": str(entry.id),
        "user_id": str(employee_id),
        "date": target_date.isoformat(),
        "entry_time": entry_time_utc.isoformat(),
        "timezone": timezone_name,
    }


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
        .join(Profile, Profile.id == AttendanceEntry.user_id)
        .where(
            AttendanceEntry.user_id == user_id,
            AttendanceEntry.date >= start_date,
            AttendanceEntry.date <= end_date,
            attendance_eligible_profile(AttendanceEntry.date),
        )
        .order_by(AttendanceEntry.date.desc())
    ).all()

    summaries = db.scalars(
        select(AttendanceDailySummary)
        .join(Profile, Profile.id == AttendanceDailySummary.user_id)
        .where(
            AttendanceDailySummary.user_id == user_id,
            AttendanceDailySummary.date >= start_date,
            AttendanceDailySummary.date <= end_date,
            attendance_eligible_profile(AttendanceDailySummary.date),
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
            "entry_location": _attendance_location(
                entry.entry_latitude, entry.entry_longitude, entry.entry_accuracy_meters,
            ),
            "exit_location": _attendance_location(
                entry.exit_latitude, entry.exit_longitude, entry.exit_accuracy_meters,
            ),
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
    lead_team_ids: list[UUID] | None,
    target_date: date,
    tz_name: str | None = None,
) -> dict:
    """Deprecated alias for organization attendance; legacy team IDs are ignored."""
    return get_organization_attendance_overview(db, target_date, tz_name, employee_only=True)


def get_organization_attendance_overview(
    db: Session,
    target_date: date,
    tz_name: str | None = None,
    *,
    employee_only: bool = False,
) -> dict:
    """Return organization-wide attendance analytics, optionally limited to employees."""
    employee_query = select(Profile).where(
        Profile.is_active.is_(True), attendance_eligible_profile(target_date)
    )
    if employee_only:
        employee_role_users = select(UserRole.user_id).join(Role, Role.id == UserRole.role_id).where(
            func.lower(Role.name) == "employee"
        )
        management_role_users = select(UserRole.user_id).join(Role, Role.id == UserRole.role_id).where(
            func.lower(Role.name).in_(("admin", "lead"))
        )
        employee_query = employee_query.where(
            Profile.id.in_(employee_role_users),
            Profile.id.not_in(management_role_users),
        )
    employees = db.scalars(employee_query.order_by(Profile.name)).all()
    employee_ids = [e.id for e in employees]
    checkin_eligible_ids = set()
    if not employee_only and target_date <= get_current_date(tz_name):
        checkin_eligible_ids = set(db.scalars(select(Profile.id).where(
            Profile.id.in_(employee_ids),
            *_checkin_role_filters(),
        )).all())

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
    leave_ids = _full_day_leave_ids(db, employee_ids, target_date, tz_name)
    is_weekend = target_date.weekday() in (5, 6)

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

        if emp.id in leave_ids:
            status = "On Approved Leave"
        elif is_weekend:
            status = "Weekend"
        elif e and e.entry_time and not e.exit_time:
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
            "attendance_id": str(e.id) if e else None,
            "can_add_missing_checkin": e is None and emp.id in checkin_eligible_ids,
            "name": emp.name,
            "email": emp.email,
            "department": emp.department,
            "role": emp.role,
            "status": status,
            "entry_time": e.entry_time.isoformat() if (e and e.entry_time) else None,
            "exit_time": e.exit_time.isoformat() if (e and e.exit_time) else None,
            "timezone": e.timezone if e else (tz_name or get_settings().app_timezone or "Asia/Kolkata"),
            "entry_location": _attendance_location(
                e.entry_latitude, e.entry_longitude, e.entry_accuracy_meters,
            ) if e else None,
            "exit_location": _attendance_location(
                e.exit_latitude, e.exit_longitude, e.exit_accuracy_meters,
            ) if e else None,
            "working_hours": hours,
            "is_short_hours": False if emp.id in leave_ids or is_weekend else bool(s and s.is_short_hours) or (hours < float(NORMAL_HOURS_REQUIREMENT) and e is not None and e.exit_time is not None),
            "consecutive_short_days": s.consecutive_short_days_count if s else 0,
        })

    eligible_count = max(len(employees) - len(leave_ids), 0) if not is_weekend else 0
    presence_rate = round((clocked_in_count + completed_count) / eligible_count * 100, 1) if eligible_count else 0.0

    return {
        "date": target_date.isoformat(),
        "total_employees": len(employees),
        "eligible_employee_count": eligible_count,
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
    employee_ids: list[UUID] | None = None,
    *,
    suppress_alerts: bool = False,
    commit: bool = True,
) -> dict:
    """
    Finalize daily attendance records and evaluate Section 4.2 consecutive short-hours alert rule:
    When an employee records < 9 hours on two consecutive working days, create a notification for
    the responsible Lead. Non-working days (weekends) and approved full-day leave are excluded.
    A day >= 9 hours resets the consecutive sequence.
    """
    if target_date is None:
        target_date = get_current_date(tz_name)

    is_weekend = target_date.weekday() in (5, 6)
    employee_query = select(Profile).where(Profile.is_active.is_(True))
    if employee_ids is not None:
        if not employee_ids:
            return {
                "date": target_date.isoformat(),
                "employees_processed": 0,
                "short_hours_detected": 0,
                "alerts_generated": 0,
            }
        employee_query = employee_query.where(Profile.id.in_(employee_ids))
    # Serialize report writes with an admin changing the exclusion list and
    # recheck the exclusion after locks are held under READ COMMITTED.
    candidates = db.scalars(employee_query.order_by(Profile.id).with_for_update(key_share=True)).all()
    active_employees = db.scalars(
        select(Profile).where(
            Profile.id.in_([person.id for person in candidates]),
            attendance_eligible_profile(target_date),
        ).order_by(Profile.id)
    ).all()
    active_employee_ids = [employee.id for employee in active_employees]
    leave_ids = _full_day_leave_ids(db, active_employee_ids, target_date, tz_name)
    entries = db.scalars(
        select(AttendanceEntry).where(
            AttendanceEntry.user_id.in_(active_employee_ids),
            AttendanceEntry.date == target_date,
        )
    ).all()
    entry_by_user = {entry.user_id: entry for entry in entries}
    summaries = db.scalars(
        select(AttendanceDailySummary).where(
            AttendanceDailySummary.user_id.in_(active_employee_ids),
            AttendanceDailySummary.date == target_date,
        )
    ).all()
    summary_by_user = {summary.user_id: summary for summary in summaries}

    processed_count = 0
    short_hours_detected = 0
    alerts_generated = 0

    for emp in active_employees:
        existing_summary = summary_by_user.get(emp.id)

        if is_weekend or emp.id in leave_ids:
            leave_status = "Weekend" if is_weekend else "Approved Leave"
            if existing_summary:
                existing_summary.total_hours = Decimal("0.00")
                existing_summary.is_short_hours = False
                existing_summary.consecutive_short_days_count = 0
                existing_summary.leave_status = leave_status
                existing_summary.finalized_at = datetime.now(timezone.utc)
            else:
                db.add(AttendanceDailySummary(
                    id=uuid4(),
                    user_id=emp.id,
                    date=target_date,
                    total_hours=Decimal("0.00"),
                    is_short_hours=False,
                    consecutive_short_days_count=0,
                    leave_status=leave_status,
                ))
            processed_count += 1
            continue

        entry = entry_by_user.get(emp.id)

        # A clocked-in employee has not completed their shift. Leave the day
        # unfinalized and recalculate it after their clock-out is recorded.
        if entry and entry.entry_time and entry.exit_time is None:
            if existing_summary and existing_summary.leave_status is None:
                db.delete(existing_summary)
            continue

        working_hours = entry.working_hours if entry and entry.working_hours is not None else Decimal("0.00")
        is_short = working_hours < NORMAL_HOURS_REQUIREMENT

        if not is_short:
            # >= 9 hours resets the consecutive short-hours sequence
            consecutive_count = 0
        else:
            short_hours_detected += 1
            # Do not resume a short-hours streak from before an exclusion.
            last_exclusion_end = (
                select(func.max(AttendanceExclusion.ends_on))
                .where(
                    AttendanceExclusion.email == emp.email.strip().casefold(),
                    AttendanceExclusion.ends_on > AttendanceExclusion.starts_on,
                    AttendanceExclusion.ends_on <= target_date,
                )
                .scalar_subquery()
            )
            prev_summary = db.scalar(
                select(AttendanceDailySummary)
                .where(
                    AttendanceDailySummary.user_id == emp.id,
                    AttendanceDailySummary.date < target_date,
                    AttendanceDailySummary.date >= func.coalesce(last_exclusion_end, date.min),
                    AttendanceDailySummary.leave_status.is_(None),
                )
                .order_by(AttendanceDailySummary.date.desc())
            )
            prev_count = prev_summary.consecutive_short_days_count if prev_summary else 0
            consecutive_count = prev_count + 1

            # Trigger Section 4.2 consecutive short-hours alert when sequence reaches 2
            if consecutive_count == 2 and not suppress_alerts:
                prev_date_str = prev_summary.date.isoformat() if prev_summary else "previous working day"
                prev_hours_str = str(prev_summary.total_hours) if prev_summary else "<9.0"

                leads = _find_leads_for_employee(db, emp.id)
                alert_title = "Consecutive Short-Hours Alert"
                alert_message = (
                    f"Short-hours alert: {emp.name} recorded less than 9 hours on two consecutive working days "
                    f"({prev_date_str}: {prev_hours_str}h, {target_date.isoformat()}: {working_hours}h)."
                )

                for lead in leads:
                    alerts_generated += notify_once(
                        db, key=f"{emp.id}:{target_date}", user_id=lead.id,
                        event_type="attendance_consecutive_short_hours",
                        title=alert_title, message=alert_message, link_url="/attendance",
                    )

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

    if commit:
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
