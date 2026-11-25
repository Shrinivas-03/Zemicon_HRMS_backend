from datetime import datetime, timedelta, timezone
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from app.api.dependencies import Principal, get_principal
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import LeavePolicy, Profile, Role, Team, TeamMembership, UserRole


@pytest.fixture
def setup():
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    employee, lead, outsider, team = uuid4(), uuid4(), uuid4(), uuid4()
    with Session(engine) as db:
        for uid, name in [(employee, 'Employee'), (lead, 'Lead'), (outsider, 'Outsider')]:
            db.add(Profile(id=uid, employee_code=str(uid), full_name=name, email=f'{uid}@example.com'))
        db.add(Team(id=team, name='Team'))
        db.add_all([LeavePolicy(leave_type=k, minimum_notice_minutes=v) for k, v in [('casual',1440),('wfh',120),('half_day',120),('sick',0),('emergency',0)]])
        db.commit()
    def get_test_db():
        with Session(engine) as db:
            yield db
    user = Principal(employee, {'Employee'}, {team}, set())
    app.dependency_overrides[get_db] = get_test_db
    app.dependency_overrides[get_principal] = lambda: user
    with TestClient(app) as client:
        yield client, user, lead, outsider, team
    app.dependency_overrides.clear()
    engine.dispose()


def payload(team, kind, hours):
    start = datetime.now(timezone.utc) + timedelta(hours=hours)
    return {'leave_type': kind, 'team_id': str(team), 'start_at': start.isoformat(), 'end_at': (start + timedelta(hours=1)).isoformat(), 'reason': 'Appointment'}


@pytest.mark.parametrize(('kind','hours','status'), [('casual', 23, 422), ('wfh', 1, 422), ('half_day', 1, 422), ('sick', 0, 201), ('emergency', 0, 201)])
def test_notice(setup, kind, hours, status):
    client, _, _, _, team = setup
    assert client.post('/api/v1/leave/requests', json=payload(team, kind, hours)).status_code == status


def test_team_decision_and_snapshot(setup):
    client, user, lead, outsider, team = setup
    request = client.post('/api/v1/leave/requests', json=payload(team, 'casual', 48)).json()
    assert request['status'] == 'pending' and request['notice_minutes_at_submission'] == 1440
    assert client.patch(f"/api/v1/leave/requests/{request['id']}/decision", json={'decision':'approved','reason':'OK'}).status_code == 403
    user.id = lead
    user.roles = {'Admin', 'Lead'}
    user.lead_team_ids = {team}
    assert client.patch('/api/v1/leave/policies/casual', json={'minimum_notice_minutes': 60}).status_code == 200
    assert client.patch(f"/api/v1/leave/requests/{request['id']}/decision", json={'decision':'approved','reason':'Coverage arranged'}).status_code == 200
    assert client.patch(f"/api/v1/leave/requests/{request['id']}/decision", json={'decision':'rejected','reason':'Duplicate'}).status_code == 409
    assert client.get(f"/api/v1/leave/requests/{request['id']}").json()['notice_minutes_at_submission'] == 1440
    assert len(client.get('/api/v1/leave/requests?scope=team').json()) == 1
    user.id = outsider
    user.roles = {'Lead'}
    user.lead_team_ids = {uuid4()}
    assert client.get('/api/v1/leave/requests?scope=team').json() == []
    assert client.get(f"/api/v1/leave/requests/{request['id']}").status_code == 404
    assert client.get('/api/v1/leave/requests?scope=organization').status_code == 403


def test_missing_and_invalid_authentication(setup, monkeypatch):
    client, _, _, _, _ = setup
    from app.core.config import get_settings
    from unittest.mock import Mock
    app.dependency_overrides.pop(get_principal)
    assert client.get('/api/v1/leave/policies').status_code == 401
    settings = get_settings()
    monkeypatch.setattr(settings, 'supabase_url', 'https://example.supabase.co')
    monkeypatch.setattr(settings, 'supabase_publishable_key', 'test-key')
    monkeypatch.setattr('app.api.dependencies.httpx.get', lambda *args, **kwargs: Mock(status_code=401))
    assert client.get('/api/v1/leave/policies', headers={'Authorization': 'Bearer invalid'}).status_code == 401
