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
from app.models import NotificationRecord, Profile


def test_notifications_visible_only_for_3_days_and_auto_removed():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)

    user_id = uuid4()
    now = datetime.now(timezone.utc)
    recent_id = uuid4()
    expired_id = uuid4()

    with Session(engine) as session:
        session.add(Profile(id=user_id, name="Emp", email="emp@zemicon.in", role="employee", is_active=True))
        session.add_all([
            NotificationRecord(
                id=recent_id,
                user_id=user_id,
                event_type="task_assigned",
                title="Recent task",
                message="Assigned within 3 days",
                is_read=False,
                created_at=now - timedelta(days=2, hours=23),
            ),
            NotificationRecord(
                id=expired_id,
                user_id=user_id,
                event_type="task_assigned",
                title="Expired task",
                message="Older than 3 days",
                is_read=False,
                created_at=now - timedelta(days=3, minutes=1),
            ),
        ])
        session.commit()

    def override_db():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_principal] = lambda: Principal(
        user_id, {"Employee"}, set(), set(), "Emp", "emp@zemicon.in"
    )
    try:
        client = TestClient(app)
        res = client.get("/api/v1/notifications")
        assert res.status_code == 200
        body = res.json()
        assert len(body["items"]) == 1
        assert body["items"][0]["id"] == str(recent_id)
        assert body["unread_count"] == 1

        with Session(engine) as check_session:
            remaining = check_session.scalars(select(NotificationRecord)).all()
            assert [n.id for n in remaining] == [recent_id]
    finally:
        app.dependency_overrides.clear()


def test_notification_stream_is_private_and_stops_on_revocation(monkeypatch):
    from app.api.v1 import notifications
    from app.core.config import get_settings
    from app.core.security import create_access_token
    from app.models import Role, UserAccount, UserRole

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    user_id, role_id = uuid4(), uuid4()
    email = "stream@example.com"
    with Session(engine) as session:
        session.add_all([
            Profile(id=user_id, name="Employee", email=email),
            Role(id=role_id, name="Employee"),
            UserAccount(id=user_id, email=email),
            UserRole(user_id=user_id, role_id=role_id),
        ])
        session.commit()

    monkeypatch.setattr(get_settings(), "auth_secret_key", "a-notification-test-key-of-sufficient-length")
    token = create_access_token(str(user_id), email, 0)
    monkeypatch.setattr(notifications, "SessionLocal", lambda: Session(engine))
    revisions = iter(("initial", "changed", "after-revocation"))

    def read_revision(session, recipient):
        assert recipient == user_id
        revision = next(revisions)
        if revision == "after-revocation":
            session.get(UserAccount, user_id).token_version += 1
            session.commit()
        return revision

    monkeypatch.setattr(notifications, "notification_feed_revision", read_revision)
    client = TestClient(app)
    url = "/api/v1/notifications/events"
    assert client.get(url).status_code == 401

    response = client.get(url + f"?user_id={uuid4()}", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["x-accel-buffering"] == "no"
    assert response.text == "event: change\ndata: {}\n\n" * 2
