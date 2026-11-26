from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.dependencies import AuthIdentity, get_auth_identity
from app.api.v1 import access as access_module
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import AuditLog, Invitation, Profile, Role, Team, TeamMembership, UserRole


@pytest.fixture
def access_setup():
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    admin_id, lead_id, employee_id, team_id = uuid4(), uuid4(), uuid4(), uuid4()
    identities = {
        admin_id: 'admin@example.com',
        lead_id: 'lead@example.com',
        employee_id: 'employee@example.com',
    }
    with Session(engine) as db:
        profiles = {
            user_id: Profile(id=user_id, name=name, email=email, is_active=True)
            for user_id, name, email in (
                (admin_id, 'Admin User', identities[admin_id]),
                (lead_id, 'Team Lead', identities[lead_id]),
                (employee_id, 'Employee User', identities[employee_id]),
            )
        }
        roles = {name: Role(id=uuid4(), name=name) for name in ('admin', 'lead', 'employee')}
        db.add_all(profiles.values())
        db.add_all(roles.values())
        team = Team(id=team_id, name='Product')
        db.add(team)
        db.flush()
        db.add_all([
            UserRole(user_id=admin_id, role_id=roles['admin'].id),
            UserRole(user_id=lead_id, role_id=roles['lead'].id),
            UserRole(user_id=lead_id, role_id=roles['employee'].id),
            UserRole(user_id=employee_id, role_id=roles['employee'].id),
            TeamMembership(user_id=lead_id, team_id=team_id, is_lead=True),
            TeamMembership(user_id=employee_id, team_id=team_id, is_lead=False),
        ])
        db.commit()

    current_identity = {'id': lead_id, 'email': identities[lead_id]}

    def get_test_db():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = get_test_db
    app.dependency_overrides[get_auth_identity] = lambda: AuthIdentity(
        current_identity['id'], current_identity['email'], True,
    )
    with TestClient(app) as client:
        yield client, current_identity, admin_id, lead_id, employee_id, team_id, engine
    app.dependency_overrides.clear()
    engine.dispose()


@pytest.fixture
def auth_admin_config(monkeypatch):
    settings = SimpleNamespace(
        supabase_url='https://project.example.supabase.co',
        supabase_admin_key='server-only-test-secret',
        frontend_origin='http://localhost:3000',
    )
    monkeypatch.setattr(access_module, 'get_settings', lambda: settings)
    return settings


def set_identity(current_identity, user_id, email):
    current_identity['id'] = user_id
    current_identity['email'] = email


def mock_auth_invites(monkeypatch, identities=None, status_code=200):
    identity_queue = list(identities or [uuid4()])
    calls = []

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        identity = identity_queue.pop(0) if identity_queue else uuid4()
        return SimpleNamespace(
            status_code=status_code,
            json=lambda: {'id': str(identity), 'email': kwargs.get('json', {}).get('email')},
        )

    monkeypatch.setattr(access_module.httpx, 'post', fake_post)
    return calls


def invite_payload(team_id, *, email='new@example.com', employee_code='ZEM025', role='employee'):
    return {
        'full_name': 'New Workspace Member',
        'email': email,
        'employee_code': employee_code,
        'role': role,
        'team_id': str(team_id),
        'expires_in_days': 7,
    }


def test_lead_and_employee_cannot_access_admin_invitation_api(access_setup):
    client, identity, _, _, employee_id, team_id, _ = access_setup
    response = client.post('/api/v1/admin/invitations', json=invite_payload(team_id))
    assert response.status_code == 403
    set_identity(identity, employee_id, 'employee@example.com')
    response = client.post('/api/v1/admin/invitations', json=invite_payload(team_id))
    assert response.status_code == 403


@pytest.mark.parametrize('role', ['employee', 'lead'])
def test_admin_invites_employee_and_lead_via_native_supabase_email(
    access_setup, auth_admin_config, monkeypatch, role,
):
    client, identity, admin_id, _, _, team_id, engine = access_setup
    set_identity(identity, admin_id, 'admin@example.com')
    auth_user_id = uuid4()
    calls = mock_auth_invites(monkeypatch, [auth_user_id])

    response = client.post('/api/v1/admin/invitations', json=invite_payload(
        team_id, email=f'new-{role}@example.com', employee_code=f'ZEM-{role}', role=role,
    ))

    assert response.status_code == 201
    body = response.json()
    assert body['status'] == 'Pending'
    assert body['intended_role'] == role
    assert body['team_name'] == 'Product'
    assert body['invited_by_name'] == 'Admin User'
    assert len(calls) == 1
    url, request = calls[0]
    assert url == f'{auth_admin_config.supabase_url}/auth/v1/invite'
    assert request['headers']['apikey'] == 'server-only-test-secret'
    assert request['json']['email'] == f'new-{role}@example.com'
    assert request['json']['data']['invitation_role'] == role
    assert request['params']['redirect_to'].endswith(f'/accept-invite?invitation={body["id"]}')
    with Session(engine) as db:
        invite = db.get(Invitation, UUID(body['id']))
        assert invite is not None
        assert invite.auth_user_id == auth_user_id
        assert invite.status == 'Pending'
        assert db.scalar(select(UserRole.id).where(UserRole.user_id == auth_user_id)) is None


def test_invalid_email_duplicate_account_and_pending_invitation_are_rejected(
    access_setup, auth_admin_config, monkeypatch,
):
    client, identity, admin_id, _, _, team_id, engine = access_setup
    set_identity(identity, admin_id, 'admin@example.com')
    calls = mock_auth_invites(monkeypatch, [uuid4()])

    invalid = client.post('/api/v1/admin/invitations', json=invite_payload(team_id, email='not-an-email'))
    assert invalid.status_code == 422
    invalid_team = client.post('/api/v1/admin/invitations', json=invite_payload(uuid4()))
    assert invalid_team.status_code == 422
    existing = client.post('/api/v1/admin/invitations', json=invite_payload(team_id, email='employee@example.com'))
    assert existing.status_code == 409
    first = client.post('/api/v1/admin/invitations', json=invite_payload(team_id))
    duplicate = client.post('/api/v1/admin/invitations', json=invite_payload(team_id, employee_code='ZEM026'))
    duplicate_code = client.post('/api/v1/admin/invitations', json=invite_payload(
        team_id, email='another@example.com', employee_code='zem025',
    ))
    assert first.status_code == 201
    assert duplicate.status_code == 409
    assert duplicate_code.status_code == 409
    assert len(calls) == 1
    with Session(engine) as db:
        assert db.scalar(select(Invitation.id).where(Invitation.email == 'new@example.com')) is not None


def test_auth_provider_duplicate_is_mapped_to_conflict(access_setup, auth_admin_config, monkeypatch):
    client, identity, admin_id, _, _, team_id, _ = access_setup
    set_identity(identity, admin_id, 'admin@example.com')
    mock_auth_invites(monkeypatch, status_code=422)
    response = client.post('/api/v1/admin/invitations', json=invite_payload(team_id))
    assert response.status_code == 409
    assert 'already exists' in response.json()['detail']


def test_admin_invitation_search_filters_and_pagination(access_setup, auth_admin_config, monkeypatch):
    client, identity, admin_id, _, _, team_id, _ = access_setup
    set_identity(identity, admin_id, 'admin@example.com')
    mock_auth_invites(monkeypatch, [uuid4(), uuid4()])
    first = client.post('/api/v1/admin/invitations', json=invite_payload(
        team_id, email='first@example.com', employee_code='ZEM031', role='employee',
    ))
    second = client.post('/api/v1/admin/invitations', json=invite_payload(
        team_id, email='lead@example.net', employee_code='ZEM032', role='lead',
    ))
    assert first.status_code == 201 and second.status_code == 201

    response = client.get('/api/v1/admin/invitations?role=lead&status=Pending&search=lead&limit=1&offset=0')
    assert response.status_code == 200
    body = response.json()
    assert body['total'] == 1
    assert len(body['items']) == 1
    assert body['items'][0]['email'] == 'lead@example.net'
    assert body['limit'] == 1 and body['offset'] == 0


def test_resend_issues_new_supabase_invite_and_revoke_blocks_acceptance(
    access_setup, auth_admin_config, monkeypatch,
):
    client, identity, admin_id, _, _, team_id, _ = access_setup
    set_identity(identity, admin_id, 'admin@example.com')
    auth_user_id = uuid4()
    calls = mock_auth_invites(monkeypatch, [auth_user_id, auth_user_id])
    created = client.post('/api/v1/admin/invitations', json=invite_payload(team_id))
    assert created.status_code == 201
    invitation_id = created.json()['id']

    resent = client.post(f'/api/v1/admin/invitations/{invitation_id}/resend')
    assert resent.status_code == 200
    assert len(calls) == 2
    assert calls[1][1]['params']['redirect_to'].endswith(f'/accept-invite?invitation={invitation_id}')

    revoked = client.post(f'/api/v1/admin/invitations/{invitation_id}/revoke')
    assert revoked.status_code == 200
    assert revoked.json()['status'] == 'Revoked'
    set_identity(identity, auth_user_id, 'new@example.com')
    accepted = client.post(f'/api/v1/invitations/{invitation_id}/accept')
    assert accepted.status_code == 410


def test_resend_uses_supabase_recovery_email_for_already_confirmed_auth_user(
    access_setup, auth_admin_config, monkeypatch,
):
    client, identity, admin_id, _, _, team_id, engine = access_setup
    set_identity(identity, admin_id, 'admin@example.com')
    auth_user_id = uuid4()
    calls = []

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        if url.endswith('/auth/v1/invite') and len(calls) == 1:
            return SimpleNamespace(status_code=200, json=lambda: {'id': str(auth_user_id)})
        if url.endswith('/auth/v1/invite'):
            return SimpleNamespace(status_code=422, json=lambda: {'msg': 'User already registered'})
        return SimpleNamespace(status_code=200, json=lambda: {})

    monkeypatch.setattr(access_module.httpx, 'post', fake_post)
    created = client.post('/api/v1/admin/invitations', json=invite_payload(team_id))
    assert created.status_code == 201
    invitation_id = created.json()['id']

    resent = client.post(f'/api/v1/admin/invitations/{invitation_id}/resend')
    assert resent.status_code == 200
    assert len(calls) == 3
    recovery_url, recovery_request = calls[2]
    assert recovery_url == f'{auth_admin_config.supabase_url}/auth/v1/recover'
    assert recovery_request['json'] == {'email': 'new@example.com'}
    assert recovery_request['params']['redirect_to'].endswith(f'/accept-invite?invitation={invitation_id}')
    with Session(engine) as db:
        sent_events = db.scalars(select(AuditLog).where(AuditLog.action == 'invitation_email_sent')).all()
        assert any(event.details.get('provider') == 'supabase_auth_recovery_smtp' and event.details.get('resent')
                   for event in sent_events)


def test_expired_invitation_resend_creates_new_record(access_setup, auth_admin_config, monkeypatch):
    client, identity, admin_id, _, _, team_id, engine = access_setup
    set_identity(identity, admin_id, 'admin@example.com')
    old_id = uuid4()
    with Session(engine) as db:
        expired = Invitation(
            id=old_id, email='expired@example.com', full_name='Expired Invite',
            employee_code='ZEM040', role='employee', department='Product',
            intended_team_id=team_id, invited_by=admin_id, status='Expired',
            expires_at=access_module.datetime.now(access_module.timezone.utc),
        )
        db.add(expired)
        db.commit()
    new_auth_id = uuid4()
    calls = mock_auth_invites(monkeypatch, [new_auth_id])

    response = client.post(f'/api/v1/admin/invitations/{old_id}/resend')
    assert response.status_code == 200
    new_id = UUID(response.json()['id'])
    assert new_id != old_id
    assert calls[0][1]['params']['redirect_to'].endswith(f'/accept-invite?invitation={new_id}')
    with Session(engine) as db:
        assert db.get(Invitation, old_id).status == 'Expired'
        assert db.get(Invitation, new_id).status == 'Pending'


def test_acceptance_assigns_only_the_invited_role_after_verified_identity(access_setup, auth_admin_config, monkeypatch):
    client, identity, admin_id, _, _, team_id, engine = access_setup
    set_identity(identity, admin_id, 'admin@example.com')
    invited_user_id = uuid4()
    mock_auth_invites(monkeypatch, [invited_user_id])
    response = client.post('/api/v1/admin/invitations', json=invite_payload(
        team_id, email='newlead@example.com', employee_code='ZEM050', role='lead',
    ))
    invitation_id = response.json()['id']

    set_identity(identity, invited_user_id, 'wrong@example.com')
    preflight = client.post(f'/api/v1/invitations/{invitation_id}/validate')
    assert preflight.status_code == 403
    assert 'private browser window' in preflight.json()['detail']
    mismatch = client.post(f'/api/v1/invitations/{invitation_id}/accept')
    assert mismatch.status_code == 403
    set_identity(identity, invited_user_id, 'newlead@example.com')
    preflight = client.post(f'/api/v1/invitations/{invitation_id}/validate')
    assert preflight.status_code == 200
    assert preflight.json()['status'] == 'ready'
    accepted = client.post(f'/api/v1/invitations/{invitation_id}/accept')
    assert accepted.status_code == 200
    me = client.get('/api/v1/auth/me')
    assert me.status_code == 200
    assert me.json()['roles'] == ['employee', 'lead']
    assert me.json()['team_memberships'][0]['is_lead'] is True
    with Session(engine) as db:
        invite = db.get(Invitation, UUID(invitation_id))
        assert invite.status == 'Accepted'
        lead_role_id = db.scalar(select(Role.id).where(Role.name == 'lead'))
        assert db.scalar(select(UserRole.id).where(UserRole.user_id == invited_user_id, UserRole.role_id == lead_role_id)) is not None


def test_failed_supabase_delivery_keeps_invitation_retryable(access_setup, auth_admin_config, monkeypatch):
    client, identity, admin_id, _, _, team_id, engine = access_setup
    set_identity(identity, admin_id, 'admin@example.com')
    mock_auth_invites(monkeypatch, status_code=500)
    response = client.post('/api/v1/admin/invitations', json=invite_payload(team_id))
    assert response.status_code == 502
    with Session(engine) as db:
        invite = db.scalar(select(Invitation).where(Invitation.email == 'new@example.com'))
        assert invite is not None
        assert invite.status == 'Pending'
        assert db.scalar(select(AuditLog.id).where(AuditLog.action == 'invitation_email_failed')) is not None
