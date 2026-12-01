from datetime import date
from uuid import uuid4
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.dependencies import Principal, get_principal
from app.db.base import Base
from app.db.session import get_db
from app.main import app, get_current_user
from app.models import NotificationRecord, Profile, TaskRecord
from app.schemas.tasks import Task, TaskPriority, TaskStatus, UserRole as TaskUserRole


def test_get_current_user_maps_roles_without_model_shadowing():
    emp_id = uuid4()
    lead_id = uuid4()
    admin_id = uuid4()

    assert get_current_user(Principal(emp_id, {"Employee"}, set(), set(), "Emp", "emp@zemicon.in")).role == TaskUserRole.EMPLOYEE
    assert get_current_user(Principal(lead_id, {"Lead"}, set(), set(), "Lead", "lead@zemicon.in")).role == TaskUserRole.LEAD
    assert get_current_user(Principal(admin_id, {"Admin"}, set(), set(), "Admin", "admin@zemicon.in")).role == TaskUserRole.ADMIN


def test_employee_can_list_assigned_tasks_and_summary():
    emp_id = uuid4()
    lead_id = uuid4()
    sample_task = Task(
        id=str(uuid4()),
        title="Assigned task",
        description="Complete review",
        assigned_by_id=str(lead_id),
        assigned_by_name="Lead User",
        assigned_to_id=str(emp_id),
        assigned_to_name="Employee User",
        priority=TaskPriority.HIGH,
        status=TaskStatus.NEW,
        is_hidden=False,
    )

    app.dependency_overrides[get_principal] = lambda: Principal(
        emp_id, {"Employee"}, set(), set(), "Employee User", "emp@zemicon.in"
    )
    try:
        with patch("app.main.store.get_tasks_for_user", return_value=[sample_task]) as mock_get:
            client = TestClient(app)
            list_res = client.get("/api/v1/tasks?view=my_tasks")
            summary_res = client.get("/api/v1/tasks/summary")
    finally:
        app.dependency_overrides.clear()

    assert list_res.status_code == 200
    assert len(list_res.json()) == 1
    assert list_res.json()[0]["title"] == "Assigned task"
    assert summary_res.status_code == 200
    assert summary_res.json()["total"] == 1
    assert summary_res.json()["open"] == 1
    mock_get.assert_called_with(str(emp_id), TaskUserRole.EMPLOYEE)


def test_lead_and_admin_can_edit_task_and_employee_is_forbidden():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)

    lead_id = uuid4()
    admin_id = uuid4()
    emp1_id = uuid4()
    emp2_id = uuid4()
    task_id = uuid4()

    with Session(engine) as session:
        session.add_all([
            Profile(id=lead_id, name="Lead One", email="lead@zemicon.in", role="lead", is_active=True),
            Profile(id=admin_id, name="Admin One", email="admin@zemicon.in", role="admin", is_active=True),
            Profile(id=emp1_id, name="Emp One", email="emp1@zemicon.in", role="employee", is_active=True),
            Profile(id=emp2_id, name="Emp Two", email="emp2@zemicon.in", role="employee", is_active=True),
            TaskRecord(
                id=task_id,
                title="Old Title",
                description="Old details",
                assigned_by_id=lead_id,
                assigned_by_name="Lead One",
                assigned_to_id=emp1_id,
                assigned_to_name="Emp One",
                priority="Medium",
                status="New",
                start_date=date(2026, 12, 1),
                due_date=date(2026, 12, 3),
                is_hidden=False,
            ),
        ])
        session.commit()

    def override_db():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    try:
        client = TestClient(app)

        # Employee is forbidden
        app.dependency_overrides[get_principal] = lambda: Principal(
            emp1_id, {"Employee"}, set(), set(), "Emp One", "emp1@zemicon.in"
        )
        emp_res = client.patch(f"/api/v1/tasks/{task_id}", json={"title": "Hacked"})
        assert emp_res.status_code == 403

        # Lead can edit title, schedule (lead time), priority, and reassign
        app.dependency_overrides[get_principal] = lambda: Principal(
            lead_id, {"Lead"}, set(), set(), "Lead One", "lead@zemicon.in"
        )
        with patch("app.services.tasks.send_task_assignment_email") as mock_email:
            lead_res = client.patch(
                f"/api/v1/tasks/{task_id}",
                json={
                    "title": "Updated Task Name",
                    "description": "Updated instructions",
                    "assigned_to_id": str(emp2_id),
                    "priority": "Urgent",
                    "start_date": "2026-12-02",
                    "due_date": "2026-12-10",
                    "is_hidden": True,
                },
            )
        assert lead_res.status_code == 200
        body = lead_res.json()
        assert body["title"] == "Updated Task Name"
        assert body["description"] == "Updated instructions"
        assert body["assigned_to_id"] == str(emp2_id)
        assert body["assigned_to_name"] == "Emp Two"
        assert body["priority"] == "Urgent"
        assert body["start_date"] == "2026-12-02"
        assert body["due_date"] == "2026-12-10"
        assert body["is_hidden"] is True
        assert mock_email.called

        # Admin can also edit
        app.dependency_overrides[get_principal] = lambda: Principal(
            admin_id, {"Admin"}, set(), set(), "Admin One", "admin@zemicon.in"
        )
        admin_res = client.patch(
            f"/api/v1/tasks/{task_id}",
            json={"title": "Admin Final Title", "due_date": "2026-12-12"},
        )
        assert admin_res.status_code == 200
        assert admin_res.json()["title"] == "Admin Final Title"
        assert admin_res.json()["due_date"] == "2026-12-12"

        # Notifications go ONLY to the assigned user (emp2_id) and list what changed
        with Session(engine) as check_session:
            all_notifs = check_session.scalars(select(NotificationRecord)).all()
            assert len(all_notifs) == 2
            assert all(n.user_id == emp2_id for n in all_notifs)
            admin_notif = [n for n in all_notifs if n.event_type == "task_updated"][0]
            assert 'Title: "Updated Task Name" → "Admin Final Title"' in admin_notif.message
            assert 'Due date: 2026-12-10 → 2026-12-12' in admin_notif.message
    finally:
        app.dependency_overrides.clear()
