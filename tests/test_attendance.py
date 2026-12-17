from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.dialects import postgresql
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
    AuditLog,
    DailyUpdate,
    NotificationRecord,
    Profile,
    Role,
    UserAccount,
    UserRole,
)
from app.services.attendance import (
    finalize_daily_attendance,
    get_employee_attendance_history,
    get_today_attendance,
    record_entry,
    record_exit,
)
from app.services import attendance as attendance_service


@pytest.fixture
def db_session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _past_weekdays(count: int) -> list[date]:
    day = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    result = []
    while len(result) < count:
        day -= timedelta(days=1)
        if day.weekday() < 5:
            result.append(day)
    return sorted(result)


def _local_datetime(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=ZoneInfo("Asia/Kolkata"))


def test_admin_adds_missing_checkin_and_audits_once(db_session, monkeypatch):
    employee_id, admin_id, role_id = uuid4(), uuid4(), uuid4()
    target_date, later_date = _past_weekdays(2)
    db_session.add_all([
        Profile(id=employee_id, name="Employee", email="employee@example.com"),
        Profile(id=admin_id, name="Admin", email="admin@example.com"),
        Role(id=role_id, name="Employee"),
    ])
    db_session.flush()
    db_session.add_all([
        UserRole(user_id=employee_id, role_id=role_id),
        AttendanceDailySummary(
            user_id=employee_id, date=target_date, total_hours=Decimal("0"),
            is_short_hours=True, consecutive_short_days_count=1,
        ),
        AttendanceDailySummary(
            user_id=employee_id, date=later_date, total_hours=Decimal("7"),
            is_short_hours=True, consecutive_short_days_count=2,
        ),
    ])
    db_session.commit()
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db_session)
    monkeypatch.setitem(
        app.dependency_overrides, get_principal,
        lambda: Principal(id=admin_id, roles={"Admin"}, team_ids=set(), lead_team_ids=set()),
    )
    path = f"/api/v1/attendance/employees/{employee_id}/missing-checkin"
    local_time = _local_datetime(target_date, 9)
    payload = {
        "entry_time": local_time.replace(tzinfo=None).isoformat(),
        "target_date": target_date.isoformat(),
        "reason": "Office device was offline",
    }
    with TestClient(app) as client:
        response = client.post(path, json=payload)
        assert response.status_code == 201
        assert response.json()["entry_time"] == local_time.astimezone(timezone.utc).isoformat()
        assert client.post(path, json=payload).status_code == 409

    entry = db_session.scalar(select(AttendanceEntry))
    assert entry.exit_time is None and entry.entry_latitude is None
    audit = db_session.execute(select(AuditLog)).scalar_one()
    assert audit.actor_id == admin_id
    assert audit.action == "attendance_missing_checkin_added"
    assert audit.details["reason"] == payload["reason"]
    assert audit.record_id == str(entry.id)
    summary = db_session.execute(select(AttendanceDailySummary)).scalar_one()
    assert summary.date == later_date
    assert summary.consecutive_short_days_count == 1


def test_admin_adds_missing_checkout_audits_and_recomputes_later_streaks(db_session, monkeypatch):
    employee_id, admin_id, lead_id, lead_role_id = uuid4(), uuid4(), uuid4(), uuid4()
    employee = Profile(id=employee_id, name="Employee", email="employee@example.com")
    admin = Profile(id=admin_id, name="Admin", email="admin@example.com")
    lead = Profile(id=lead_id, name="Lead", email="lead@example.com")
    lead_role = Role(id=lead_role_id, name="Lead")
    prior_date, target_date, later_date_1, later_date_2 = _past_weekdays(4)
    attendance_id = uuid4()
    entry_local = _local_datetime(target_date, 9)
    entry = AttendanceEntry(
        id=attendance_id,
        user_id=employee_id,
        date=target_date,
        entry_time=entry_local.astimezone(timezone.utc),
        exit_time=None,
        working_hours=None,
        timezone="Asia/Kolkata",
    )
    db_session.add_all([
        employee,
        admin,
        lead,
        lead_role,
        entry,
        UserRole(id=uuid4(), user_id=lead_id, role_id=lead_role_id),
        AttendanceDailySummary(
            id=uuid4(), user_id=employee_id, date=prior_date,
            total_hours=Decimal("5.00"), is_short_hours=True,
            consecutive_short_days_count=1, leave_status=None,
        ),
        AttendanceDailySummary(
            id=uuid4(), user_id=employee_id, date=later_date_1,
            total_hours=Decimal("5.00"), is_short_hours=True,
            consecutive_short_days_count=8, leave_status=None,
        ),
        AttendanceDailySummary(
            id=uuid4(), user_id=employee_id, date=later_date_2,
            total_hours=Decimal("5.00"), is_short_hours=True,
            consecutive_short_days_count=9, leave_status=None,
        ),
    ])
    db_session.commit()

    current = Principal(admin_id, {"Admin"}, set(), set())
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db_session)
    monkeypatch.setitem(app.dependency_overrides, get_principal, lambda: current)
    client = TestClient(app)
    reason = "Employee forgot to check out; confirmed with manager."
    response = client.post(
        f"/api/v1/attendance/entries/{attendance_id}/missing-checkout",
        json={"exit_time": f"{target_date.isoformat()}T17:00", "reason": reason},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["attendance_id"] == str(attendance_id)
    assert body["user_id"] == str(employee_id)
    assert body["date"] == target_date.isoformat()
    assert body["working_hours"] == 8.0

    db_session.expire_all()
    saved_entry = db_session.get(AttendanceEntry, attendance_id)
    saved_exit = saved_entry.exit_time
    if saved_exit.tzinfo is None:
        saved_exit = saved_exit.replace(tzinfo=timezone.utc)
    assert saved_exit == _local_datetime(target_date, 17).astimezone(timezone.utc)
    assert saved_entry.working_hours == Decimal("8.00")

    summaries = db_session.scalars(
        select(AttendanceDailySummary)
        .where(AttendanceDailySummary.user_id == employee_id)
        .order_by(AttendanceDailySummary.date)
    ).all()
    assert [(summary.date, summary.consecutive_short_days_count) for summary in summaries] == [
        (prior_date, 1),
        (target_date, 2),
        (later_date_1, 3),
        (later_date_2, 4),
    ]

    audit = db_session.scalar(
        select(AuditLog).where(AuditLog.action == "attendance_missing_checkout_added")
    )
    assert audit.actor_id == admin_id
    assert audit.record_id == str(attendance_id)
    assert audit.details["reason"] == reason
    assert audit.details["old_exit_time"] is None
    assert audit.details["new_working_hours"] == "8.00"
    assert db_session.scalar(select(func.count()).select_from(NotificationRecord)) == 0


@pytest.mark.parametrize(
    ("scenario", "expected_status"),
    [
        ("already_checked_out", 409),
        ("before_entry", 422),
        ("future", 422),
        ("wrong_local_date", 422),
    ],
)
def test_admin_missing_checkout_rejects_invalid_checkout(
    db_session, monkeypatch, scenario, expected_status,
):
    employee_id, admin_id = uuid4(), uuid4()
    timezone_ist = ZoneInfo("Asia/Kolkata")
    if scenario == "future":
        entry_date = datetime.now(timezone_ist).date() + timedelta(days=1)
        requested_local = _local_datetime(entry_date, 10)
    else:
        entry_date = _past_weekdays(3)[0]
        requested_local = {
            "already_checked_out": _local_datetime(entry_date, 18),
            "before_entry": _local_datetime(entry_date, 8),
            "wrong_local_date": _local_datetime(entry_date + timedelta(days=1), 10),
        }[scenario]

    entry_local = _local_datetime(entry_date, 9)
    recorded_exit = (
        _local_datetime(entry_date, 17).astimezone(timezone.utc)
        if scenario == "already_checked_out"
        else None
    )
    attendance_id = uuid4()
    db_session.add_all([
        Profile(id=employee_id, name="Employee", email="employee@example.com"),
        Profile(id=admin_id, name="Admin", email="admin@example.com"),
        AttendanceEntry(
            id=attendance_id,
            user_id=employee_id,
            date=entry_date,
            entry_time=entry_local.astimezone(timezone.utc),
            exit_time=recorded_exit,
            working_hours=Decimal("8.00") if recorded_exit else None,
            timezone="Asia/Kolkata",
        ),
    ])
    db_session.commit()

    current = Principal(admin_id, {"Admin"}, set(), set())
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db_session)
    monkeypatch.setitem(app.dependency_overrides, get_principal, lambda: current)
    client = TestClient(app)
    response = client.post(
        f"/api/v1/attendance/entries/{attendance_id}/missing-checkout",
        json={
            "exit_time": requested_local.strftime("%Y-%m-%dT%H:%M"),
            "reason": "Correction requested by manager.",
        },
    )

    assert response.status_code == expected_status
    db_session.expire_all()
    saved_entry = db_session.get(AttendanceEntry, attendance_id)
    if scenario == "already_checked_out":
        assert saved_entry.exit_time is not None
        assert saved_entry.working_hours == Decimal("8.00")
    else:
        assert saved_entry.exit_time is None
        assert saved_entry.working_hours is None
    assert db_session.scalar(
        select(func.count()).select_from(AuditLog).where(
            AuditLog.action == "attendance_missing_checkout_added"
        )
    ) == 0


def test_non_admin_cannot_add_missing_checkout(db_session, monkeypatch):
    employee_id = uuid4()
    entry_date = _past_weekdays(1)[0]
    attendance_id = uuid4()
    entry_local = _local_datetime(entry_date, 9)
    db_session.add_all([
        Profile(id=employee_id, name="Employee", email="employee@example.com"),
        AttendanceEntry(
            id=attendance_id,
            user_id=employee_id,
            date=entry_date,
            entry_time=entry_local.astimezone(timezone.utc),
            timezone="Asia/Kolkata",
        ),
    ])
    db_session.commit()

    current = Principal(employee_id, {"Employee"}, set(), set())
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db_session)
    monkeypatch.setitem(app.dependency_overrides, get_principal, lambda: current)
    client = TestClient(app)
    response = client.post(
        f"/api/v1/attendance/entries/{attendance_id}/missing-checkout",
        json={
            "exit_time": f"{entry_date.isoformat()}T18:00",
            "reason": "Correction requested by manager.",
        },
    )

    assert response.status_code == 403
    assert db_session.get(AttendanceEntry, attendance_id).exit_time is None
    assert db_session.scalar(select(func.count()).select_from(AuditLog)) == 0


def test_regular_checkout_requests_row_lock(db_session, monkeypatch):
    employee_id = uuid4()
    current = datetime.now(timezone.utc)
    entry_date = current.astimezone(ZoneInfo("Asia/Kolkata")).date()
    entry = AttendanceEntry(
        id=uuid4(),
        user_id=employee_id,
        date=entry_date,
        entry_time=current - timedelta(hours=1),
        timezone="Asia/Kolkata",
    )
    db_session.add(Profile(id=employee_id, name="Employee", email="employee@example.com"))
    db_session.add(entry)
    db_session.add(DailyUpdate(author_id=employee_id, work_date=entry_date, completed="Completed work"))
    db_session.commit()

    captured = {}
    original_scalar = db_session.scalar

    def capture_statement(statement):
        if statement.column_descriptions[0]["entity"] is AttendanceEntry:
            captured["statement"] = statement
        return original_scalar(statement)

    monkeypatch.setattr(attendance_service, "require_attendance_enabled", lambda *_args: None)
    monkeypatch.setattr(attendance_service, "finalize_daily_attendance", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(attendance_service, "get_today_attendance", lambda *_args, **_kwargs: {"status": "COMPLETED"})
    monkeypatch.setattr(db_session, "scalar", capture_statement)

    result = record_exit(db_session, employee_id)

    assert result["status"] == "COMPLETED"
    statement = captured["statement"]
    compiled = str(statement.compile(dialect=postgresql.dialect()))
    assert compiled.rstrip().endswith("FOR UPDATE")


def test_admin_correction_locks_profile_before_attendance_entry(db_session, monkeypatch):
    employee_id, admin_id = uuid4(), uuid4()
    target_date = _past_weekdays(1)[0]
    entry_local = _local_datetime(target_date, 9)
    attendance_id = uuid4()
    db_session.add_all([
        Profile(id=employee_id, name="Employee", email="employee@example.com"),
        Profile(id=admin_id, name="Admin", email="admin@example.com"),
        AttendanceEntry(
            id=attendance_id,
            user_id=employee_id,
            date=target_date,
            entry_time=entry_local.astimezone(timezone.utc),
            timezone="Asia/Kolkata",
        ),
    ])
    db_session.commit()

    lock_order = []
    original_scalar = db_session.scalar

    def capture_lock_order(statement):
        sql = str(statement.compile(dialect=postgresql.dialect())).lower()
        if "from attendance_entries" in sql:
            if statement._for_update_arg is not None:
                lock_order.append("attendance_entry_lock")
            elif "select attendance_entries.user_id" in sql:
                lock_order.append("attendance_owner_read")
        elif "from profiles" in sql and statement._for_update_arg is not None:
            lock_order.append("profile_lock")
        return original_scalar(statement)

    monkeypatch.setattr(db_session, "scalar", capture_lock_order)
    attendance_service.add_missing_checkout(
        db_session,
        attendance_id,
        datetime.combine(target_date, time(17)),
        reason="Employee forgot to check out.",
        actor_id=admin_id,
    )

    assert lock_order[:3] == [
        "attendance_owner_read",
        "profile_lock",
        "attendance_entry_lock",
    ]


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
    role = Role(id=uuid4(), name="Employee")
    db_session.add_all([emp, role])
    db_session.flush()
    db_session.add_all([
        UserAccount(id=emp_id, email=emp.email),
        UserRole(user_id=emp_id, role_id=role.id),
    ])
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

    # 5. An update from a different employee or a previous date cannot qualify.
    today = attendance_service.get_current_date()
    other_id = uuid4()
    db_session.add(Profile(id=other_id, name="Coworker", email="other@zemicon.in"))
    db_session.flush()
    db_session.add_all([
        DailyUpdate(author_id=other_id, work_date=today, completed="Coworker's work"),
        DailyUpdate(author_id=emp_id, work_date=today - timedelta(days=1), completed="Yesterday's work"),
    ])
    db_session.commit()
    for operation in (
        lambda: attendance_service.create_attendance_challenge(db_session, emp_id, "exit"),
        lambda: record_exit(db_session, emp_id),
    ):
        with pytest.raises(HTTPException) as missing_update:
            operation()
        assert missing_update.value.status_code == 409
        assert missing_update.value.detail["code"] == "daily_update_required"
    assert get_today_attendance(db_session, emp_id)["is_clocked_in"]

    # 6. Record clock-out after saving today's own update.
    today_update = DailyUpdate(author_id=emp_id, work_date=today, completed="Today's work")
    db_session.add(today_update)
    db_session.commit()
    qr = attendance_service.create_attendance_challenge(db_session, emp_id, "exit")
    assert qr["action"] == "exit"
    # A previously issued token must still be checked at the point of checkout.
    today_update.work_date = today + timedelta(days=1)
    db_session.commit()
    settings = attendance_service.get_settings()
    location = {
        "latitude": settings.attendance_office_latitude,
        "longitude": settings.attendance_office_longitude,
        "accuracy_meters": 1,
    }
    with pytest.raises(HTTPException) as missing_update:
        attendance_service.complete_attendance_challenge(db_session, qr["challenge_token"], location)
    assert missing_update.value.detail["code"] == "daily_update_required"
    db_session.rollback()
    today_update.work_date = today
    db_session.commit()
    assert attendance_service.complete_attendance_challenge(
        db_session, qr["challenge_token"], location,
    ) == {"status": "ok", "action": "exit"}
    exit_res = get_today_attendance(db_session, emp_id)
    assert exit_res["status"] == "COMPLETED"
    assert exit_res["is_clocked_in"] is False
    assert exit_res["is_completed"] is True
    assert exit_res["exit_time"] is not None
    assert exit_res["working_hours"] is not None

    # 7. Cannot record exit twice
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
