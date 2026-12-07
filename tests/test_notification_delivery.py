import base64
import importlib
import os
from datetime import date
from uuid import uuid4

from alembic.migration import MigrationContext
from alembic.operations import Operations
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import HTTPException
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.api.dependencies import Principal
from app.api.v1.notifications import register_device, remove_device
from app.db.base import Base
from app.models import NotificationRecord, Profile, Role, TaskRecord, UserAccount, UserRole
from app.services import notification_worker as worker
from app.services.daily_update_reminders import process_daily_update_reminders
from app.services.notification_policy import channels_for
from app.services.notification_push import PushSubscriptionInput, push_endpoint
from app.services.scheduler import process_task_reminders


@pytest.mark.parametrize("event", ["task_assigned", "leave_request_approved", "leave_request_rejected"])
def test_required_email_cannot_be_disabled(event):
    assert channels_for(event, '{"task_assigned":[]}') == {"in_app", "push", "email"}


@pytest.mark.parametrize("event", [
    "task_updated", "task_commented", "task_completed", "task_status_changed", "task_deadline_reminder",
    "task_overdue", "leave_request_created", "leave_approved", "wfh_approved", "daily_update_reminder",
    "attendance_consecutive_short_hours", "mom_published", "mom_updated", "announcement_created",
])
def test_operational_events_do_not_send_email(event):
    assert channels_for(event) == {"in_app", "push"}
    assert channels_for(event, '{"task_updated":[]}') >= {"in_app"}


@pytest.mark.parametrize("endpoint", [
    "https://fcm.googleapis.com.evil.example/foo", "https://fcm.googleapis.com@127.0.0.1/foo",
    "http://fcm.googleapis.com/foo", "https://127.0.0.1/foo", "https://fcm.googleapis.com:8443/foo",
])
def test_push_destinations_reject_untrusted_hosts(endpoint):
    with pytest.raises(ValueError):
        push_endpoint(endpoint)


@pytest.fixture
def postgres(monkeypatch):
    url = os.getenv("ZEMICON_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Requires a fresh disposable PostgreSQL database")
    engine = create_engine(url)
    with engine.begin() as conn:
        assert conn.scalar(text("SELECT to_regclass('public.profiles')")) is None, "Use an empty disposable database"
        Base.metadata.create_all(conn)
        # Minimal local stand-in for the Supabase schema to exercise the actual RLS DDL.
        conn.exec_driver_sql("""
            CREATE ROLE authenticator NOLOGIN;
            CREATE ROLE supabase_admin NOLOGIN;
            CREATE SCHEMA realtime;
            CREATE TABLE realtime.messages(topic text, extension text, event text, payload jsonb);
            ALTER TABLE realtime.messages ENABLE ROW LEVEL SECURITY;
            CREATE FUNCTION realtime.topic() RETURNS text LANGUAGE sql
                AS $$ SELECT current_setting('realtime.topic', true) $$;
            CREATE FUNCTION realtime.send(jsonb,text,text,boolean) RETURNS void LANGUAGE sql
                AS $$ INSERT INTO realtime.messages VALUES ($3, 'broadcast', $2, $1) $$;
        """)
        module = importlib.import_module("migrations.versions.017_notification_delivery")
        with Operations.context(MigrationContext.configure(conn)):
            module.upgrade()
    monkeypatch.setattr(worker, "SessionLocal", lambda: Session(engine))
    yield engine
    engine.dispose()


def test_outbox_delivery_and_reminders(postgres, monkeypatch):
    employee, lead = uuid4(), uuid4()
    with Session(postgres) as db:
        db.add_all([Profile(id=employee, name="Employee", email="e@example.com", is_active=True),
                    Profile(id=lead, name="Lead", email="l@example.com", is_active=True)])
        db.flush()
        db.add_all([UserAccount(id=employee, email="e@example.com"), UserAccount(id=lead, email="l@example.com")])
        for user, name in ((employee, "employee"), (lead, "lead")):
            role = Role(id=uuid4(), name=name)
            db.add(role)
            db.flush()
            db.add(UserRole(id=uuid4(), user_id=user, role_id=role.id))
        db.add(TaskRecord(title="Overdue", description="", status="New", priority="Low", due_date=date(2020, 1, 1),
                          assigned_to_id=employee, assigned_to_name="Employee", assigned_by_id=lead, assigned_by_name="Lead"))
        for n in range(2):
            db.execute(text("""
                INSERT INTO push_subscriptions(id,user_id,endpoint,p256dh,auth)
                VALUES (:id,:user_id,:endpoint,'test','test')
            """), {"id": uuid4(), "user_id": employee, "endpoint": f"https://fcm.googleapis.com/fcm/send/test{n}"})
        db.commit()

        count = db.scalar(text("SELECT count(*) FROM notification_outbox"))
        db.add(NotificationRecord(user_id=employee, event_type="task_assigned", title="Rollback", message="Never sent"))
        db.flush()
        assert db.scalar(text("SELECT count(*) FROM notification_outbox")) == count + 1
        db.rollback()

        for event in ("task_assigned", "leave_request_approved", "leave_request_rejected"):
            db.add(NotificationRecord(user_id=employee, event_type=event, title=event, message="Private details",
                                      link_url="/leave"))
        db.commit()
        assert process_task_reminders(db) == {"reminders_sent": 1, "overdue_alerts_sent": 1}
        db.commit()
        assert process_task_reminders(db) == {"reminders_sent": 0, "overdue_alerts_sent": 0}
        db.commit()
        assert process_daily_update_reminders(db, date.today())["sent"] == 2
        assert process_daily_update_reminders(db, date.today())["sent"] == 0

    emails, pushes = [], []
    monkeypatch.setattr(worker.settings, "notification_vapid_private_key", "stub")
    monkeypatch.setattr(worker, "webpush", lambda **kwargs: pushes.append(kwargs))
    def send(*args, idempotency_key):
        emails.append(idempotency_key)
        if len(emails) == 1:
            raise RuntimeError("Temporary failure")
    monkeypatch.setattr(worker, "_send_email", send)
    worker._expand()
    worker._expand()
    with Session(postgres) as db:
        claims = '{"sub":"' + str(employee) + '","workspace_realtime":"notifications"}'
        db.execute(text("SET LOCAL ROLE workspace_notification_listener"))
        db.execute(text("SELECT set_config('request.jwt.claims', :claims, true)"), {"claims": claims})
        db.execute(text("SELECT set_config('realtime.topic', :topic, true)"),
                   {"topic": f"workspace-notifications:{employee}"})
        assert db.scalar(text("SELECT count(*) FROM realtime.messages")) == 5
        db.execute(text("SELECT set_config('realtime.topic', :topic, true)"),
                   {"topic": f"workspace-notifications:{lead}"})
        assert db.scalar(text("SELECT count(*) FROM realtime.messages")) == 0
    while worker._deliver_one():
        pass
    assert len(emails) == 3
    assert len(pushes) == 10
    assert all("Private details" not in push["data"] for push in pushes)
    with Session(postgres) as db:
        assert db.scalar(text("SELECT count(*) FROM notification_deliveries WHERE state = 'pending'")) == 1
        db.execute(text("UPDATE notification_deliveries SET next_attempt = now() WHERE state = 'pending'"))
        db.commit()
    assert worker._deliver_one()
    assert not worker._deliver_one()
    assert emails[-1] == emails[0]
    with Session(postgres) as db:
        assert len(db.scalars(select(NotificationRecord).where(NotificationRecord.email_sent)).all()) == 3


    with Session(postgres) as db:
        monkeypatch.setattr(worker.settings, "notification_vapid_public_key", "stub")
        point = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
        encode = lambda value: base64.urlsafe_b64encode(value).decode().rstrip("=")
        subscription = PushSubscriptionInput(endpoint="https://fcm.googleapis.com/fcm/send/new-device",
                                            keys={"p256dh": encode(point), "auth": encode(bytes(16))})
        owner = Principal(employee, {"Employee"}, set(), set(), "Employee", "e@example.com")
        other = Principal(lead, {"Lead"}, set(), set(), "Lead", "l@example.com")
        device_id = register_device(subscription, owner, db)["id"]
        assert register_device(subscription, owner, db)["id"] == device_id
        with pytest.raises(HTTPException) as conflict:
            register_device(subscription, other, db)
        assert conflict.value.status_code == 409
        db.rollback()
        remove_device(device_id, other, db)
        assert db.scalar(text("SELECT id FROM push_subscriptions WHERE id = :id"), {"id": device_id}) == device_id
        remove_device(device_id, owner, db)
        assert db.scalar(text("SELECT id FROM push_subscriptions WHERE id = :id"), {"id": device_id}) is None


def test_essential_resend_payloads_keep_invitation_and_recovery_links(monkeypatch):
    from app.services import email
    import httpx

    letters = []
    monkeypatch.setattr(email.get_settings(), "resend_api_key", "test-only")
    def post(url, **kwargs):
        assert url == email.RESEND_EMAILS_ENDPOINT
        letters.append(kwargs)
        return httpx.Response(200)
    monkeypatch.setattr(email.httpx, "post", post)
    email.send_invitation_email(
        recipient="e@example.com", full_name="Employee", role="employee", team_name=None,
        expires_at="2026-12-10", accept_url="https://workspace.example/accept-invite?token=example",
    )
    email.send_password_reset_email(
        recipient="e@example.com", full_name="Employee",
        reset_url="https://workspace.example/reset-password?token=example", expires_minutes=30,
    )
    assert "/accept-invite?token=example" in letters[0]["json"]["text"]
    assert "/reset-password?token=example" in letters[1]["json"]["text"]
    assert all(letter["json"]["to"] == ["e@example.com"] for letter in letters)
