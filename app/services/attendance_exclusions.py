from datetime import date
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import AttendanceChallenge, AttendanceExclusion, AuditLog, Profile


def attendance_exclusion_matches_profile():
    return AttendanceExclusion.email == func.lower(func.trim(Profile.email))


def attendance_eligible_profile(target_date=None):
    """A Profile filter for current access or a dated attendance record."""
    if target_date is None:
        conditions = (AttendanceExclusion.ends_on.is_(None),)
    else:
        conditions = (
            AttendanceExclusion.starts_on <= target_date,
            or_(AttendanceExclusion.ends_on.is_(None), AttendanceExclusion.ends_on > target_date),
        )
    return ~select(AttendanceExclusion.id).where(
        attendance_exclusion_matches_profile(), *conditions
    ).correlate_except(AttendanceExclusion).exists()


def is_attendance_enabled(db: Session, user_id: UUID) -> bool:
    return bool(db.scalar(
        select(Profile.id).where(Profile.id == user_id, attendance_eligible_profile())
    ))


def require_attendance_enabled(db: Session, user_id: UUID) -> None:
    if not is_attendance_enabled(db, user_id):
        raise HTTPException(403, "Attendance is disabled for this account")


def list_attendance_exclusions(db: Session) -> list[str]:
    return list(db.scalars(
        select(AttendanceExclusion.email)
        .where(AttendanceExclusion.ends_on.is_(None))
        .order_by(AttendanceExclusion.email)
    ))


def _active_exclusion(email: str):
    return (AttendanceExclusion.email == email, AttendanceExclusion.ends_on.is_(None))


def _lock_matching_profiles(db: Session, email: str) -> list[UUID]:
    return list(db.scalars(
        select(Profile.id)
        .where(func.lower(func.trim(Profile.email)) == email)
        .order_by(Profile.id)
        .with_for_update(key_share=True)
    ))


def add_attendance_exclusion(db: Session, email: str, today: date, actor_id: UUID) -> None:
    # Match the lock taken by live and QR attendance requests.
    profile_ids = _lock_matching_profiles(db, email)
    if db.scalar(select(AttendanceExclusion.id).where(*_active_exclusion(email))) is not None:
        db.commit()
        return
    exclusion = AttendanceExclusion(email=email, starts_on=today)
    try:
        with db.begin_nested():
            db.add(exclusion)
            db.flush()
    except IntegrityError:
        if db.scalar(select(AttendanceExclusion.id).where(*_active_exclusion(email))) is None:
            raise
        db.commit()
        return
    # Challenges issued before exemption must stay invalid after re-enabling.
    if profile_ids:
        db.execute(delete(AttendanceChallenge).where(
            AttendanceChallenge.user_id.in_(profile_ids),
            AttendanceChallenge.consumed_at.is_(None),
        ))
    db.add(AuditLog(
        actor_id=actor_id,
        action="attendance_exclusion_added",
        record_type="attendance_exclusion",
        record_id=str(exclusion.id),
    ))
    db.commit()


def remove_attendance_exclusion(db: Session, email: str, today: date, actor_id: UUID) -> None:
    _lock_matching_profiles(db, email)
    exclusion_id = db.scalar(
        update(AttendanceExclusion)
        .where(*_active_exclusion(email))
        .values(ends_on=today)
        .returning(AttendanceExclusion.id)
    )
    if exclusion_id is not None:
        db.add(AuditLog(
            actor_id=actor_id,
            action="attendance_exclusion_removed",
            record_type="attendance_exclusion",
            record_id=str(exclusion_id),
        ))
    db.commit()
