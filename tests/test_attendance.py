from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.dependencies import Principal, get_principal
from app.api.v1 import attendance as attendance_api
from app.api.v1.reports import _attendance_report, _date_series
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import (
    AttendanceDailySummary,
    AttendanceEntry,
    NotificationRecord,
    Profile,
    Role,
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


def test_admin_exclusion_disables_attendance_and_revokes_outstanding_qr(db_session, monkeypatch):
    employee_id, admin_id = uuid4(), uuid4()
    db_session.add_all([
        Profile(id=employee_id, name="Employee", email="employee@example.com"),
        Profile(id=admin_id, name="Admin", email="admin@example.com"),
    ])
    db_session.commit()

    current = Principal(employee_id, {"Employee"}, set(), set())
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db_session)
    monkeypatch.setitem(app.dependency_overrides, get_principal, lambda: current)
    client = TestClient(app)
    path = "/api/v1/attendance"
    request = {"email": "EmPlOyEe@example.COM"}

    assert client.get(f"{path}/exclusions").status_code == 403
    assert client.post(f"{path}/exclusions", json=request).status_code == 403
    assert client.request("DELETE", f"{path}/exclusions", json=request).status_code == 403
    assert client.get("/api/v1/auth/me").json()["attendance_enabled"] is True
    qr = client.post(f"{path}/challenges", json={"action": "entry"})
    assert qr.status_code == 200
    challenge_id = qr.json()["id"]
    challenge = {
        "challenge_token": qr.json()["challenge_token"],
        "location": {"latitude": 0, "longitude": 0, "accuracy_meters": 1},
    }

    current = Principal(admin_id, {"Admin"}, set(), set())
    assert client.post(f"{path}/exclusions", json=request).status_code == 201
    assert client.post(f"{path}/exclusions", json=request).status_code == 201
    assert client.get(f"{path}/exclusions").json() == [{"email": "employee@example.com"}]

    current = Principal(employee_id, {"Employee"}, set(), set())
    assert client.get("/api/v1/auth/me").json()["attendance_enabled"] is False
    assert client.get(f"{path}/today").status_code == 403
    assert client.get(f"{path}/my-history").status_code == 403
    assert client.post(f"{path}/challenges", json={"action": "entry"}).status_code == 403
    assert client.get(f"{path}/challenges/{challenge_id}/status").status_code == 403
    assert client.post(f"{path}/challenges/complete", json=challenge).status_code == 404

    current = Principal(admin_id, {"Admin"}, set(), set())
    assert client.request("DELETE", f"{path}/exclusions", json=request).status_code == 204
    assert client.get(f"{path}/exclusions").json() == []
    current = Principal(employee_id, {"Employee"}, set(), set())
    assert client.get("/api/v1/auth/me").json()["attendance_enabled"] is True
    assert client.get(f"{path}/today").status_code == 200
    assert client.post(f"{path}/challenges/complete", json=challenge).status_code == 404


def test_historical_exemption_does_not_count_as_absence_or_continue_short_streak(db_session, monkeypatch):
    employee_id, admin_id, role_id = uuid4(), uuid4(), uuid4()
    lead_id, lead_role_id = uuid4(), uuid4()
    db_session.add_all([
        Profile(id=employee_id, name="Employee", email="employee@example.com"),
        Profile(id=admin_id, name="Admin", email="admin@example.com"),
        Profile(id=lead_id, name="Lead", email="lead@example.com"),
        Role(id=role_id, name="Employee"),
        Role(id=lead_role_id, name="Lead"),
    ])
    db_session.flush()
    db_session.add_all([
        UserRole(user_id=employee_id, role_id=role_id),
        UserRole(user_id=lead_id, role_id=lead_role_id),
    ])
    db_session.commit()

    prior_day = date(2026, 11, 23)
    exclusion_day = date(2026, 11, 24)
    resumed_day = date(2026, 11, 25)
    admin = Principal(admin_id, {"Admin"}, set(), set())
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db_session)
    monkeypatch.setitem(app.dependency_overrides, get_principal, lambda: admin)
    monkeypatch.setattr(attendance_api, "get_current_date", lambda: exclusion_day)
    client = TestClient(app)
    path = "/api/v1/attendance"
    request = {"email": "employee@example.com"}

    finalize_daily_attendance(db_session, prior_day, employee_ids=[employee_id])
    assert client.post(f"{path}/exclusions", json=request).status_code == 201
    overview = client.get(f"{path}/organization", params={"target_date": exclusion_day.isoformat()})
    assert overview.status_code == 200
    assert str(employee_id) not in {person["user_id"] for person in overview.json()["employees"]}
    stats = finalize_daily_attendance(db_session, exclusion_day, employee_ids=[employee_id])
    assert stats["employees_processed"] == 0

    monkeypatch.setattr(attendance_api, "get_current_date", lambda: resumed_day)
    assert client.request("DELETE", f"{path}/exclusions", json=request).status_code == 204
    finalize_daily_attendance(db_session, resumed_day, employee_ids=[employee_id])
    summaries = db_session.scalars(
        select(AttendanceDailySummary)
        .where(AttendanceDailySummary.user_id == employee_id)
        .order_by(AttendanceDailySummary.date)
    ).all()
    assert [(summary.date, summary.consecutive_short_days_count) for summary in summaries] == [
        (prior_day, 1),
        (resumed_day, 1),
    ]
    daily = _date_series(prior_day, resumed_day)
    report = _attendance_report(
        db_session, admin, prior_day, resumed_day, ZoneInfo("Asia/Kolkata"),
        resumed_day + timedelta(days=1), daily,
    )
    assert report["eligible_employee_days"] == 2
    assert daily[exclusion_day]["attendance_eligible"] == 0

    next_day = resumed_day + timedelta(days=1)
    monkeypatch.setattr(attendance_api, "get_current_date", lambda: next_day)
    assert client.post(f"{path}/exclusions", json={"email": "lead@example.com"}).status_code == 201
    stats = finalize_daily_attendance(db_session, next_day, employee_ids=[employee_id])
    assert stats["short_hours_detected"] == 1
    assert stats["alerts_generated"] == 0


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

    lead = Profile(id=lead_id, name="Team Lead", email="lead@zemicon.in", is_active=True)
    emp = Profile(id=emp_id, name="Developer", email="dev@zemicon.in", is_active=True)
    role = Role(id=uuid4(), name="Lead")
    db_session.add_all([lead, emp, role])
    db_session.flush()
    db_session.add(UserRole(id=uuid4(), user_id=lead_id, role_id=role.id))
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

    assert finalize_daily_attendance(db_session, target_date=day2)["alerts_generated"] == 0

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
