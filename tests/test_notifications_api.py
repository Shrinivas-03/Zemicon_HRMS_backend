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
