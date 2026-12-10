from datetime import date, datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.dependencies import Principal, get_principal
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import (
    ActionPoint,
    AuditLog,
    Meeting,
    MeetingAttachment,
    NotificationRecord,
    Profile,
    Role,
    TaskRecord,
    UserRole,
    UserAccount,
)


@pytest.fixture
def workspace(monkeypatch):
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    ids = {key: uuid4() for key in ('creator', 'attendee', 'outsider', 'lead', 'admin', 'assignee')}
    role_ids = {name: uuid4() for name in ('Employee', 'Lead', 'Admin')}
    with Session(engine) as db:
        for name, role_id in role_ids.items():
            db.add(Role(id=role_id, name=name))
        for key, user_id in ids.items():
            db.add(Profile(id=user_id, name=key.title(), email=f'{key}@example.com', role='employee', is_active=True))
        db.flush()
        db.add_all([UserAccount(id=uid, email=f'{key}@example.com') for key, uid in ids.items()])
        for key in ('creator', 'attendee', 'outsider', 'assignee'):
            db.add(UserRole(user_id=ids[key], role_id=role_ids['Employee']))
        db.add(UserRole(user_id=ids['lead'], role_id=role_ids['Lead']))
        db.add(UserRole(user_id=ids['admin'], role_id=role_ids['Admin']))
        db.commit()

    current = {'principal': Principal(ids['creator'], {'Employee'}, set(), set(), 'Creator', 'creator@example.com')}

    def get_test_db():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = get_test_db
    app.dependency_overrides[get_principal] = lambda: current['principal']
    with TestClient(app) as client:
        yield client, current, ids, engine
    app.dependency_overrides.clear()
    engine.dispose()


def meeting_payload(ids, *, hidden=False, status='Draft'):
    agenda_id = uuid4()
    action_id = uuid4()
    start = datetime.now(timezone.utc) + timedelta(hours=2)
    return {
        'title': 'Quarterly operations review',
        'department': 'Operations',
        'meeting_date': (start.date()).isoformat(),
        'start_at': start.isoformat(),
        'end_at': (start + timedelta(hours=1)).isoformat(),
        'location_or_url': 'Conference room 2',
        'organizer_id': str(ids['creator']),
        'objective': 'Review operational follow-ups.',
        'is_hidden': hidden,
        'status': status,
        'participants': [{'user_id': str(ids['attendee']), 'attendance_status': 'Invited'}],
        'agenda_items': [{
            'id': str(agenda_id), 'agenda_title': 'Delivery status', 'discussion_notes': 'Current work reviewed.',
            'decisions_made': 'Continue weekly review.', 'open_questions': 'None', 'order_index': 0,
        }],
        'action_points': [{
            'id': str(action_id), 'agenda_item_id': str(agenda_id), 'action_point': 'Prepare the next operations report',
            'context': 'Include outstanding work.', 'expected_outcome': 'Report shared with the team.',
            'priority': 'High', 'reference_link': None,
        }],
        'reference_links': [],
    }


def test_public_draft_publish_update_and_pagination(workspace):
    client, current, ids, _ = workspace
    payload = meeting_payload(ids)
    created = client.post('/api/v1/meetings', json=payload)
    assert created.status_code == 201, created.text
    meeting_id = created.json()['id']
    assert created.json()['status'] == 'Draft'
    assert created.json()['created_by'] == str(ids['creator'])

    current['principal'] = Principal(ids['outsider'], {'Employee'}, set(), set(), 'Outsider', 'outsider@example.com')
    assert client.get(f'/api/v1/meetings/{meeting_id}').status_code == 404
    assert client.get('/api/v1/meetings').json()['total'] == 0

    current['principal'] = Principal(ids['creator'], {'Employee'}, set(), set(), 'Creator', 'creator@example.com')
    published = client.post(f'/api/v1/meetings/{meeting_id}/publish')
    assert published.status_code == 200
    assert published.json()['status'] == 'Published'

    payload['title'] = 'Updated operations review'
    payload['status'] = 'Published'
    updated = client.put(f'/api/v1/meetings/{meeting_id}', json=payload)
    assert updated.status_code == 200, updated.text
    assert updated.json()['title'] == 'Updated operations review'
    assert updated.json()['updated_by'] == str(ids['creator'])

    current['principal'] = Principal(ids['outsider'], {'Employee'}, set(), set(), 'Outsider', 'outsider@example.com')
    listing = client.get('/api/v1/meetings?q=Updated').json()
    assert listing['total'] == 1
    assert listing['items'][0]['id'] == meeting_id
    assert client.get(f'/api/v1/meetings/{meeting_id}').status_code == 200

    current['principal'] = Principal(ids['creator'], {'Employee'}, set(), set(), 'Creator', 'creator@example.com')
    archived = client.post(f'/api/v1/meetings/{meeting_id}/archive')
    assert archived.status_code == 200, archived.text
    assert archived.json()['status'] == 'Archived'
    assert client.get('/api/v1/meetings', params={'status': 'Archived'}).json()['total'] == 1


def test_hidden_mom_is_not_discoverable_but_attendees_leads_and_admins_can_access(workspace):
    client, current, ids, _ = workspace
    payload = meeting_payload(ids, hidden=True, status='Published')
    created = client.post('/api/v1/meetings', json=payload)
    assert created.status_code == 201, created.text
    meeting_id = created.json()['id']

    current['principal'] = Principal(ids['outsider'], {'Employee'}, set(), set())
    assert client.get('/api/v1/meetings').json()['total'] == 0
    assert client.get(f'/api/v1/meetings/{meeting_id}').status_code == 404
    assert client.get('/api/v1/meetings', params={'q': 'Quarterly operations'}).json()['total'] == 0

    for key, role in [('creator', 'Employee'), ('attendee', 'Employee'), ('lead', 'Lead'), ('admin', 'Admin')]:
        current['principal'] = Principal(ids[key], {role}, set(), set())
        response = client.get(f'/api/v1/meetings/{meeting_id}')
        assert response.status_code == 200, response.text
        assert response.json()['title'] == 'Quarterly operations review'
        assert response.json()['is_hidden'] is True


def test_hidden_attachment_download_is_checked_before_signing(workspace, monkeypatch):
    client, current, ids, engine = workspace
    created = client.post('/api/v1/meetings', json=meeting_payload(ids, hidden=True, status='Published'))
    meeting_id = created.json()['id']
    attachment_id = uuid4()
    with Session(engine) as db:
        db.add(MeetingAttachment(
            id=attachment_id, meeting_id=UUID(meeting_id), uploaded_by=ids['creator'],
            original_filename='minutes.pdf', storage_path=f'{meeting_id}/file.pdf',
            mime_type='application/pdf', size_bytes=10,
        ))
        db.commit()
    monkeypatch.setattr('app.api.v1.meetings.create_private_download_url', lambda path: 'https://storage.invalid/signed')

    current['principal'] = Principal(ids['outsider'], {'Employee'}, set(), set())
    denied = client.get(f'/api/v1/meetings/{meeting_id}/attachments/{attachment_id}/download')
    assert denied.status_code == 404

    current['principal'] = Principal(ids['attendee'], {'Employee'}, set(), set())
    allowed = client.get(f'/api/v1/meetings/{meeting_id}/attachments/{attachment_id}/download')
    assert allowed.status_code == 200
    assert allowed.json()['expires_in'] <= 300


def test_hidden_attachment_upload_requires_meeting_access_and_editor(workspace, monkeypatch):
    client, current, ids, engine = workspace
    created = client.post('/api/v1/meetings', json=meeting_payload(ids, hidden=True, status='Published'))
    assert created.status_code == 201, created.text
    meeting_id = created.json()['id']
    uploaded_files = []
    monkeypatch.setattr(
        'app.api.v1.meetings.upload_private_file',
        lambda path, content, mime_type: uploaded_files.append((path, content, mime_type)),
    )

    current['principal'] = Principal(ids['outsider'], {'Employee'}, set(), set())
    denied = client.post(
        f'/api/v1/meetings/{meeting_id}/attachments',
        files={'file': ('minutes.pdf', b'confidential minutes', 'application/pdf')},
    )
    assert denied.status_code == 404
    assert uploaded_files == []

    current['principal'] = Principal(ids['attendee'], {'Employee'}, set(), set())
    forbidden = client.post(
        f'/api/v1/meetings/{meeting_id}/attachments',
        files={'file': ('minutes.pdf', b'confidential minutes', 'application/pdf')},
    )
    assert forbidden.status_code == 403
    assert uploaded_files == []

    current['principal'] = Principal(ids['creator'], {'Employee'}, set(), set())
    uploaded = client.post(
        f'/api/v1/meetings/{meeting_id}/attachments',
        files={'file': ('minutes.pdf', b'confidential minutes', 'application/pdf')},
    )
    assert uploaded.status_code == 201, uploaded.text
    assert uploaded.json()['filename'] == 'minutes.pdf'
    assert 'storage_path' not in uploaded.json()
    assert uploaded_files[0][1:] == (b'confidential minutes', 'application/pdf')
    with Session(engine) as db:
        row = db.scalar(select(MeetingAttachment).where(MeetingAttachment.meeting_id == UUID(meeting_id)))
        assert row is not None
        assert row.uploaded_by == ids['creator']


def test_employee_cannot_create_action_point_task_and_lead_and_admin_can(workspace, monkeypatch):
    client, current, ids, engine = workspace
    created = client.post('/api/v1/meetings', json=meeting_payload(ids, hidden=True, status='Published'))
    assert created.status_code == 201, created.text
    meeting_id = created.json()['id']
    action_id = created.json()['action_points'][0]['id']
    task_payload = {
        'title': 'Prepare a restricted follow-up',
        'description': 'Create a focused follow-up summary without copying meeting notes.',
        'assigned_to_id': str(ids['assignee']),
        'priority': 'High',
        'start_date': date.today().isoformat(),
        'due_date': (date.today() + timedelta(days=5)).isoformat(),
        'is_hidden': True,
        'visibility_confirmed': True,
        'links': [],
    }

    current['principal'] = Principal(ids['creator'], {'Employee'}, set(), set())
    denied = client.post(f'/api/v1/tasks/from-action-point/{action_id}', json=task_payload)
    assert denied.status_code == 403

    current['principal'] = Principal(ids['lead'], {'Lead'}, set(), set(), 'Lead', 'lead@example.com')
    created_task = client.post(f'/api/v1/tasks/from-action-point/{action_id}', json=task_payload)
    assert created_task.status_code == 200, created_task.text
    with Session(engine) as db:
        action = db.get(ActionPoint, UUID(action_id))
        assert str(action.created_task_id) == created_task.json()['id']
        assert db.scalar(select(TaskRecord).where(TaskRecord.id == action.created_task_id)) is not None
        assert db.scalar(select(NotificationRecord).where(NotificationRecord.user_id == ids['assignee'])) is not None

    duplicate = client.post(f'/api/v1/tasks/from-action-point/{action_id}', json=task_payload)
    assert duplicate.status_code == 409

    admin_mom = client.post('/api/v1/meetings', json=meeting_payload(ids, status='Published'))
    assert admin_mom.status_code == 201, admin_mom.text
    admin_action_id = admin_mom.json()['action_points'][0]['id']
    current['principal'] = Principal(ids['admin'], {'Admin'}, set(), set(), 'Admin', 'admin@example.com')
    admin_task = client.post(f'/api/v1/tasks/from-action-point/{admin_action_id}', json=task_payload)
    assert admin_task.status_code == 200, admin_task.text
    with Session(engine) as db:
        assignments = db.scalars(select(NotificationRecord).where(NotificationRecord.event_type == 'task_assigned')).all()
        assert len(assignments) == 2
        assert all(item.user_id == ids['assignee'] and not item.email_sent for item in assignments)
        assert db.scalar(select(func.count()).select_from(NotificationRecord)
                         .where(NotificationRecord.event_type == 'mom_published')) == 2


def test_action_points_do_not_create_notifications(workspace):
    client, _, ids, engine = workspace
    created = client.post('/api/v1/meetings', json=meeting_payload(ids))
    assert created.status_code == 201, created.text
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(NotificationRecord)) == 0


def test_existing_task_api_uses_shared_assignment_notification_service(workspace, monkeypatch):
    client, current, ids, engine = workspace
    current["principal"] = Principal(ids["lead"], {"Lead"}, set(), set(), "Lead", "lead@example.com")
    task_payload = {
        'title': 'Prepare a deployment checklist',
        'description': 'Document the rollout steps for the next release.',
        'assigned_to_id': str(ids['assignee']),
        'assigned_to_name': 'Untrusted client value',
        'priority': 'Medium',
        'start_date': date.today().isoformat(),
        'due_date': (date.today() + timedelta(days=3)).isoformat(),
        'is_hidden': False,
        'links': [],
    }
    response = client.post('/api/v1/tasks', json=task_payload)
    assert response.status_code == 200, response.text
    assert response.json()['assigned_to_name'] == 'Assignee'
    with Session(engine) as db:
        notification = db.scalar(select(NotificationRecord).where(NotificationRecord.user_id == ids['assignee']))
        assert notification is not None
        assert notification.event_type == 'task_assigned'
        assert not notification.email_sent
        assert 'Prepare a deployment checklist' in notification.message


def test_employee_can_assign_a_hidden_task_to_a_lead_and_admin(workspace):
    client, current, ids, engine = workspace
    with Session(engine) as db:
        db.get(UserAccount, ids["assignee"]).is_active = False
        db.commit()

    options = client.get("/api/v1/tasks/assignees")
    assert options.status_code == 200
    assert {row["id"] for row in options.json()} == {
        str(user_id) for key, user_id in ids.items() if key != "assignee"
    }
    assert set(options.json()[0]) == {"id", "name", "employee_code"}

    path = "/api/v1/tasks"
    payload = {"title": "Review rollout", "assigned_to_ids": [str(ids["lead"]), str(ids["admin"])], "is_hidden": True}
    assert client.post(path, json={**payload, "title": "a" * 251}).status_code == 422
    assert client.post(path, json={**payload, "assigned_to_ids": [str(ids["assignee"])]}).status_code == 422
    created = client.post(path, json=payload)
    assert created.status_code == 200, created.text
    task = created.json()
    assert task["assigned_by_id"] == str(ids["creator"])
    assert task["assigned_to_ids"] == payload["assigned_to_ids"]
    assert client.patch(f"{path}/{task['id']}", json={"title": "Changed"}).status_code == 403

    current["principal"] = Principal(ids["outsider"], {"Employee"}, set(), set())
    assert client.get(f"{path}/{task['id']}").status_code == 404
    with Session(engine) as db:
        notifications = db.scalars(select(NotificationRecord).where(NotificationRecord.event_type == "task_assigned")).all()
        assert {notification.user_id for notification in notifications} == {ids["lead"], ids["admin"]}


def test_task_reassignment_shares_the_creation_limit(workspace):
    client, _, ids, engine = workspace
    creator = str(ids["creator"])
    path = "/api/v1/tasks"
    created = client.post(path, json={"title": "Review rollout", "assigned_to_id": creator})
    assert created.status_code == 200, created.text
    task_path = f"{path}/{created.json()['id']}"
    reassigned = client.patch(task_path, json={"assigned_to_ids": [creator, str(ids["lead"])]})
    assert reassigned.status_code == 200, reassigned.text
    with Session(engine) as db:
        assert db.scalar(select(func.count(AuditLog.id)).where(AuditLog.action == "task_reassigned")) == 1
        db.add_all(AuditLog(actor_id=ids["creator"], action="task_created", record_type="task") for _ in range(18))
        db.commit()
    assert client.patch(task_path, json={"assigned_to_ids": [creator, str(ids["admin"])]}).status_code == 429
    assert client.post(path, json={"title": "Another task", "assigned_to_id": creator}).status_code == 429
    assert client.patch(task_path, json={"title": "Updated rollout"}).status_code == 200


def test_task_comment_status_and_completion_notify_assigner_once(workspace):
    client, current, ids, engine = workspace
    current["principal"] = Principal(ids["lead"], {"Lead"}, set(), set(), "Lead", "lead@example.com")
    created = client.post("/api/v1/tasks", json={
        "title": "Review rollout", "description": "Check readiness", "priority": "Medium",
        "assigned_to_id": str(ids["assignee"]),
    })
    assert created.status_code == 200, created.text
    path = "/api/v1/tasks/" + created.json()["id"]
    current["principal"] = Principal(ids["assignee"], {"Employee"}, set(), set(), "Assignee", "assignee@example.com")
    assert client.post(path + "/comments", json={"comment": "Private comment"}).status_code == 200
    blocked = {"status": "Blocked", "blocker_reason": "Waiting for review"}
    for _ in range(2):
        assert client.patch(path + "/status", json=blocked).status_code == 200
    done = {"status": "Done", "completion_note": "Reviewed", "completion_result": "Ready"}
    assert client.patch(path + "/status", json=done).status_code == 200
    with Session(engine) as db:
        rows = db.scalars(select(NotificationRecord).where(NotificationRecord.user_id == ids["lead"])).all()
        assert sorted(row.event_type for row in rows) == ["task_commented", "task_completed", "task_status_changed"]
        assert all("Private comment" not in row.message for row in rows)
