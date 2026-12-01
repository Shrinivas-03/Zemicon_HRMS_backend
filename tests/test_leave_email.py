from datetime import datetime, timedelta, timezone
from uuid import uuid4
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.dependencies import Principal, get_principal
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import LeavePolicy, Profile, Role, UserRole


def test_leave_application_emails_only_leads_and_skips_wfh():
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

        # 1. Leave request (casual) -> emails sent ONLY to active Leads
        with patch("app.api.v1.leave.send_leave_application_lead_email") as mock_send:
            res = client.post(
                "/api/v1/leave/requests",
                json={
                    "leave_type": "casual",
                    "start_at": start.isoformat(),
                    "end_at": end.isoformat(),
                    "reason": "Family event",
                },
            )
        assert res.status_code == 201
        recipients = {call.kwargs["recipient"] for call in mock_send.call_args_list}
        assert recipients == {"lead1@zemicon.in", "lead2@zemicon.in"}

        # 2. WFH request -> NOT a leave, so NO email sent
        with patch("app.api.v1.leave.send_leave_application_lead_email") as mock_send_wfh:
            wfh_res = client.post(
                "/api/v1/leave/requests",
                json={
                    "leave_type": "wfh",
                    "start_at": start.isoformat(),
                    "end_at": end.isoformat(),
                    "reason": "Working from home",
                },
            )
        assert wfh_res.status_code == 201
        assert mock_send_wfh.call_count == 0
    finally:
        app.dependency_overrides.clear()
