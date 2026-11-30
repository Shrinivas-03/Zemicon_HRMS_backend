from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models import (
    AttendanceDailySummary,
    AttendanceEntry,
    NotificationRecord,
    Profile,
    Role,
    Team,
    TeamMembership,
    UserRole,
)
from app.services.attendance import (
    finalize_daily_attendance,
    get_employee_attendance_history,
    get_today_attendance,
    record_entry,
    record_exit,
)


@pytest.fixture
def db_session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def test_attendance_entry_and_exit_flow(db_session: Session):
    emp_id = uuid4()
    emp = Profile(id=emp_id, name="Test Employee", email="test@zemicon.in", is_active=True)
    db_session.add(emp)
    db_session.commit()

    # 1. Initially not clocked in
    today_status = get_today_attendance(db_session, emp_id)
    assert today_status["status"] == "NOT_CLOCKED_IN"
    assert today_status["is_clocked_in"] is False

    # 2. Cannot record exit before entry
    with pytest.raises(Exception) as exc:
        record_exit(db_session, emp_id)
    assert "Cannot record exit before entry" in str(exc.value)

    # 3. Record clock-in
    entry_res = record_entry(db_session, emp_id)
    assert entry_res["status"] == "CLOCKED_IN"
    assert entry_res["is_clocked_in"] is True
    assert entry_res["entry_time"] is not None
    assert entry_res["exit_time"] is None

    # 4. Cannot record clock-in twice in same day
    with pytest.raises(Exception) as exc:
        record_entry(db_session, emp_id)
    assert "Daily entry already recorded" in str(exc.value)

    # 5. Record clock-out
    exit_res = record_exit(db_session, emp_id)
    assert exit_res["status"] == "COMPLETED"
    assert exit_res["is_clocked_in"] is False
    assert exit_res["is_completed"] is True
    assert exit_res["exit_time"] is not None
    assert exit_res["working_hours"] is not None

    # 6. Cannot record exit twice
    with pytest.raises(Exception) as exc:
        record_exit(db_session, emp_id)
    assert "Daily exit has already been recorded" in str(exc.value)


def test_consecutive_short_hours_alert_for_lead(db_session: Session):
    lead_id = uuid4()
    emp_id = uuid4()
    team_id = uuid4()

    lead = Profile(id=lead_id, name="Team Lead", email="lead@zemicon.in", is_active=True)
    emp = Profile(id=emp_id, name="Developer", email="dev@zemicon.in", is_active=True)
    team = Team(id=team_id, name="Engineering")
    db_session.add_all([lead, emp, team])
    db_session.flush()

    db_session.add_all([
        TeamMembership(user_id=lead_id, team_id=team_id, is_lead=True),
        TeamMembership(user_id=emp_id, team_id=team_id, is_lead=False),
    ])
    db_session.commit()

    day1 = date(2026, 11, 23)  # Monday
    day2 = date(2026, 11, 24)  # Tuesday

    # Day 1: Lead works 9h, Employee works 6 hours (< 9 hours -> Short hours day 1)
    e_lead = AttendanceEntry(
        id=uuid4(),
        user_id=lead_id,
        date=day1,
        entry_time=datetime(2026, 11, 23, 9, 0, tzinfo=timezone.utc),
        exit_time=datetime(2026, 11, 23, 18, 0, tzinfo=timezone.utc),
        working_hours=Decimal("9.00"),
    )
    e1 = AttendanceEntry(
        id=uuid4(),
        user_id=emp_id,
        date=day1,
        entry_time=datetime(2026, 11, 23, 9, 0, tzinfo=timezone.utc),
        exit_time=datetime(2026, 11, 23, 15, 0, tzinfo=timezone.utc),
        working_hours=Decimal("6.00"),
    )
    db_session.add_all([e_lead, e1])
    db_session.commit()

    res1 = finalize_daily_attendance(db_session, target_date=day1)
    assert res1["short_hours_detected"] == 1
    assert res1["alerts_generated"] == 0  # 1 day only, no alert yet

    s1 = db_session.scalar(select(AttendanceDailySummary).where(AttendanceDailySummary.user_id == emp_id, AttendanceDailySummary.date == day1))
    assert s1.consecutive_short_days_count == 1

    # Day 2: Lead works 9h, Employee works 7 hours (< 9 hours -> Short hours day 2! Trigger alert)
    e_lead2 = AttendanceEntry(
        id=uuid4(),
        user_id=lead_id,
        date=day2,
        entry_time=datetime(2026, 11, 24, 9, 0, tzinfo=timezone.utc),
        exit_time=datetime(2026, 11, 24, 18, 0, tzinfo=timezone.utc),
        working_hours=Decimal("9.00"),
    )
    e2 = AttendanceEntry(
        id=uuid4(),
        user_id=emp_id,
        date=day2,
        entry_time=datetime(2026, 11, 24, 9, 0, tzinfo=timezone.utc),
        exit_time=datetime(2026, 11, 24, 16, 0, tzinfo=timezone.utc),
        working_hours=Decimal("7.00"),
    )
    db_session.add_all([e_lead2, e2])
    db_session.commit()

    res2 = finalize_daily_attendance(db_session, target_date=day2)
    assert res2["short_hours_detected"] == 1
    assert res2["alerts_generated"] == 1  # 2nd consecutive day generates notification for lead!

    s2 = db_session.scalar(select(AttendanceDailySummary).where(AttendanceDailySummary.user_id == emp_id, AttendanceDailySummary.date == day2))
    assert s2.consecutive_short_days_count == 2

    # Verify notification created for Lead
    notif = db_session.scalar(select(NotificationRecord).where(NotificationRecord.user_id == lead_id))
    assert notif is not None
    assert notif.event_type == "attendance_consecutive_short_hours"
    assert "Developer" in notif.message
    assert "2026-11-23" in notif.message
    assert "2026-11-24" in notif.message
    assert "6.00h" in notif.message or "6h" in notif.message or "6.0" in notif.message

    # Day 3: Employee works 9.5 hours (>= 9 hours -> Resets sequence)
    day3 = date(2026, 11, 25)  # Wednesday
    e3 = AttendanceEntry(
        id=uuid4(),
        user_id=emp_id,
        date=day3,
        entry_time=datetime(2026, 11, 25, 9, 0, tzinfo=timezone.utc),
        exit_time=datetime(2026, 11, 25, 18, 30, tzinfo=timezone.utc),
        working_hours=Decimal("9.50"),
    )
    db_session.add(e3)
    db_session.commit()

    res3 = finalize_daily_attendance(db_session, target_date=day3)
    s3 = db_session.scalar(select(AttendanceDailySummary).where(AttendanceDailySummary.user_id == emp_id, AttendanceDailySummary.date == day3))
    assert s3.consecutive_short_days_count == 0  # Sequence successfully reset!
