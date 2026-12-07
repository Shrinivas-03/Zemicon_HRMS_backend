from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.dependencies import Principal, get_principal
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import LeavePolicy, NotificationRecord, Profile, Role, UserRole


def test_leave_application_notifies_only_leads_and_preserves_wfh_behavior():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)

    emp_id = uuid4()
    lead1_id = uuid4()
    lead2_id = uuid4()
    admin_id = uuid4()
    coworker_id = uuid4()

    with Session(engine) as session:
        role_emp = Role(id=uuid4(), name="employee")
        role_lead = Role(id=uuid4(), name="lead")
        role_admin = Role(id=uuid4(), name="admin")
        session.add_all([role_emp, role_lead, role_admin])
        session.add_all([
            Profile(id=emp_id, name="Emp One", email="emp1@zemicon.in", role="employee", is_active=True),
            Profile(id=lead1_id, name="Lead One", email="lead1@zemicon.in", role="lead", is_active=True),
            Profile(id=lead2_id, name="Lead Two", email="lead2@zemicon.in", role="lead", is_active=True),
            Profile(id=admin_id, name="Admin One", email="admin@zemicon.in", role="admin", is_active=True),
            Profile(id=coworker_id, name="Emp Two", email="emp2@zemicon.in", role="employee", is_active=True),
        ])
        session.add_all([
            UserRole(id=uuid4(), user_id=emp_id, role_id=role_emp.id),
            UserRole(id=uuid4(), user_id=lead1_id, role_id=role_lead.id),
            UserRole(id=uuid4(), user_id=lead2_id, role_id=role_lead.id),
            UserRole(id=uuid4(), user_id=admin_id, role_id=role_admin.id),
            UserRole(id=uuid4(), user_id=coworker_id, role_id=role_emp.id),
        ])
        session.add_all([
            LeavePolicy(leave_type="casual", minimum_notice_minutes=0),
            LeavePolicy(leave_type="sick", minimum_notice_minutes=0),
            LeavePolicy(leave_type="emergency", minimum_notice_minutes=0),
            LeavePolicy(leave_type="half_day", minimum_notice_minutes=0),
            LeavePolicy(leave_type="wfh", minimum_notice_minutes=0),
        ])
        session.commit()

    def override_db():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_principal] = lambda: Principal(
        emp_id, {"Employee"}, set(), set(), "Emp One", "emp1@zemicon.in"
    )
    try:
        client = TestClient(app)
        start = datetime.now(timezone.utc) + timedelta(days=2)
        end = start + timedelta(hours=4)

        requests = []
        for request_type in ("casual", "wfh"):
            result = client.post("/api/v1/leave/requests", json={
                "leave_type": request_type, "start_at": start.isoformat(),
                "end_at": end.isoformat(), "reason": "Private reason",
            })
            assert result.status_code == 201
            requests.append(result.json()["id"])
        with Session(engine) as db:
            rows = db.scalars(select(NotificationRecord)).all()
            assert len(rows) == 2
            assert {row.user_id for row in rows} == {lead1_id, lead2_id}
            assert all(row.event_type == "leave_request_created" for row in rows)
            assert all("Private reason" not in row.message for row in rows)
        app.dependency_overrides[get_principal] = lambda: Principal(
            lead1_id, {"Lead"}, set(), set(), "Lead One", "lead1@zemicon.in"
        )
        for request_id, decision in zip(requests, ("approved", "rejected"), strict=True):
            result = client.patch(f"/api/v1/leave/requests/{request_id}/decision",
                                  json={"decision": decision, "reason": "Internal decision reasoning"})
            assert result.status_code == 200
        with Session(engine) as db:
            personal = db.scalars(select(NotificationRecord).where(NotificationRecord.user_id == emp_id)).all()
            assert {item.event_type for item in personal} == {"leave_request_approved", "leave_request_rejected"}
            assert all("Internal decision reasoning" not in item.message for item in personal)
            coworker = db.scalar(select(NotificationRecord).where(NotificationRecord.user_id == coworker_id))
            assert coworker.event_type == "leave_approved"
    finally:
        app.dependency_overrides.clear()
