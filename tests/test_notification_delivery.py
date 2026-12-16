import base64
import importlib
import json
import os
from datetime import date
from uuid import uuid4

from alembic.migration import MigrationContext
from alembic.operations import Operations
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat
from fastapi import HTTPException
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.api.dependencies import Principal
from app.api.v1.notifications import (
    PreferencesInput, delivery_config, register_device, remove_device, update_notification_preferences,
)
from app.core.config import Settings
from app.db.base import Base
from app.models import NotificationRecord, Profile, Role, TaskRecord, UserAccount, UserRole
from app.services import notification_worker as worker
from app.services.daily_update_reminders import process_daily_update_reminders
from app.services.notification_policy import channels_for
from app.services.notification_push import PushSubscriptionInput, load_vapid_signer, push_endpoint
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
def vapid_pair(tmp_path):
    private_key = ec.generate_private_key(ec.SECP256R1())
    key_path = tmp_path / "vapid.pem"
    key_path.write_bytes(private_key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    public_key = private_key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(public_key).decode().rstrip("="), str(key_path)


def test_vapid_preflight_requires_matching_keys_and_contact(vapid_pair, tmp_path):
    public_key, private_key = vapid_pair
    subject = "mailto:ops@example.org"
    assert load_vapid_signer(public_key, private_key, subject)
    with pytest.raises(ValueError, match="not a readable"):
        load_vapid_signer(public_key, str(tmp_path / "missing.pem"), subject)
    other_point = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        Encoding.X962, PublicFormat.UncompressedPoint
    )
    with pytest.raises(ValueError, match="do not match"):
        load_vapid_signer(base64.urlsafe_b64encode(other_point).decode(), private_key, subject)
    with pytest.raises(ValueError, match="valid contact URI"):
        load_vapid_signer(public_key, private_key, "not-a-uri")


@pytest.fixture
def postgres(monkeypatch):
    url = os.getenv("ZEMICON_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Requires a fresh disposable PostgreSQL database")
    engine = create_engine(url)
    with engine.begin() as conn:
        assert conn.scalar(text("SELECT to_regclass('public.profiles')")) is None, "Use an empty disposable database"
        conn.exec_driver_sql("""
            CREATE ROLE authenticated NOLOGIN;
            CREATE ROLE anon NOLOGIN;
            CREATE ROLE supabase_admin SUPERUSER NOLOGIN;
            CREATE ROLE authenticator NOLOGIN;
            CREATE ROLE workspace_migrator NOLOGIN NOCREATEROLE NOSUPERUSER;
            GRANT CREATE, USAGE ON SCHEMA public TO workspace_migrator;
            CREATE SCHEMA realtime AUTHORIZATION workspace_migrator;
            SET LOCAL ROLE workspace_migrator;
        """)
        Base.metadata.create_all(conn)
        conn.exec_driver_sql("""
            CREATE TABLE realtime.messages(topic text, extension text, event text, payload jsonb);
            ALTER TABLE realtime.messages ENABLE ROW LEVEL SECURITY;
            CREATE FUNCTION realtime.topic() RETURNS text LANGUAGE sql
                AS $$ SELECT current_setting('realtime.topic', true) $$;
            CREATE FUNCTION realtime.send(jsonb,text,text,boolean) RETURNS void LANGUAGE sql
                AS $$ INSERT INTO realtime.messages VALUES ($3, 'broadcast', $2, $1) $$;
            GRANT USAGE ON SCHEMA realtime TO anon, authenticated;
            GRANT SELECT, INSERT, UPDATE, DELETE ON realtime.messages TO anon, authenticated;
            CREATE POLICY unrelated_permissive_policy ON realtime.messages FOR ALL
                TO PUBLIC USING (true) WITH CHECK (true);
        """)
        module = importlib.import_module("migrations.versions.017_notification_delivery")
        # Force late policy creation to fail, after the outbox DDL ran. PostgreSQL
        # must roll back the migration as a unit so the same revision can be retried.
        with pytest.raises(DBAPIError), conn.begin_nested():
            conn.exec_driver_sql("""
                CREATE POLICY workspace_notification_receive ON realtime.messages USING (true)
            """)
            with Operations.context(MigrationContext.configure(conn)):
                module.upgrade()
        assert conn.scalar(text("SELECT to_regclass('public.notification_outbox')")) is None
        assert conn.scalar(text("SELECT to_regprocedure('public.queue_workspace_notification()')")) is None
        with Operations.context(MigrationContext.configure(conn)):
            module.upgrade()
            with pytest.raises(RuntimeError, match="preserve notification delivery history"):
                module.downgrade()
            importlib.import_module("migrations.versions.018_notification_details").upgrade()
        assert conn.scalar(text("SELECT to_regclass('public.notification_outbox')")) is not None
    monkeypatch.setattr(worker, "SessionLocal", lambda: Session(engine))
    yield engine
    engine.dispose()


def test_outbox_delivery_and_reminders(postgres, monkeypatch, vapid_pair):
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
    monkeypatch.setattr(worker, "webpush", lambda **kwargs: pushes.append(kwargs))
    def send(*args, idempotency_key):
        emails.append(idempotency_key)
        if len(emails) == 1:
            raise RuntimeError("Temporary failure")
    monkeypatch.setattr(worker, "_send_email", send)
    worker._expand()
    worker._expand()
    with Session(postgres) as db:
        db.execute(text("INSERT INTO realtime.messages VALUES ('other-room', 'broadcast', 'test', '{}')"))
        db.execute(text("SET LOCAL ROLE supabase_admin"))
        db.execute(text("SET LOCAL ROLE authenticated"))
        own_topic = f"workspace-notifications:{employee}"
        other_topic = f"workspace-notifications:{lead}"
        claims = json.dumps({"sub": str(uuid4()), "workspace_realtime": "notifications",
                             "workspace_notification_recipient": str(employee)})
        for role, token_claims, topic, expected in (
            ("authenticated", claims, own_topic, 5),
            ("authenticated", claims, other_topic, 0),
            ("authenticated", claims, "other-room", 0),
            ("authenticated", json.dumps({"sub": str(employee)}), own_topic, 0),
            ("authenticated", "", own_topic, 0),
            ("anon", claims, own_topic, 0),
            ("authenticated", "{}", "other-room", 1),
        ):
            db.execute(text("SELECT set_config('role', :role, true)"), {"role": role})
            db.execute(text("SELECT set_config('request.jwt.claims', :claims, true)"), {"claims": token_claims})
            db.execute(text("SELECT set_config('realtime.topic', :topic, true)"), {"topic": topic})
            assert db.scalar(text("SELECT count(*) FROM realtime.messages WHERE topic = :topic"), {"topic": topic}) == expected

        db.execute(text("SELECT set_config('request.jwt.claims', :claims, true)"), {"claims": claims})
        with pytest.raises(DBAPIError, match="row-level security"), db.begin_nested():
            db.execute(text("INSERT INTO realtime.messages VALUES (:topic, 'broadcast', 'forged', '{}')"),
                       {"topic": own_topic})
    # Missing VAPID credentials defer push jobs without blocking email or consuming retries.
    while worker._deliver_one(None):
        pass
    assert len(emails) == 3
    assert not pushes
    with Session(postgres) as db:
        assert db.scalar(text("""SELECT count(*) FROM notification_deliveries
            WHERE destination <> 'email' AND state = 'pending' AND attempts = 0""")) == 10
    vapid_signer = load_vapid_signer(*vapid_pair, "mailto:ops@example.org")
    while worker._deliver_one(vapid_signer):
        pass
    assert len(emails) == 3
    assert len(pushes) == 10
    assert all("Private details" not in push["data"] for push in pushes)
    with Session(postgres) as db:
        assert db.scalar(text("SELECT count(*) FROM notification_deliveries WHERE state = 'pending'")) == 1
        db.execute(text("UPDATE notification_deliveries SET next_attempt = now() WHERE state = 'pending'"))
        db.commit()
    assert worker._deliver_one(vapid_signer)
    assert not worker._deliver_one(vapid_signer)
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
        saved = update_notification_preferences(PreferencesInput(show_details=True), owner, db)
        assert saved["show_details"] is True
        saved = update_notification_preferences(PreferencesInput(sound=False), owner, db)
        assert saved["show_details"] is True
        db.add(NotificationRecord(
            user_id=employee, event_type="task_assigned", title="Task assigned",
            message="Please review the budget.", link_url="/tasks",
        ))
        db.commit()
        worker._expand()
        while worker._deliver_one(vapid_signer):
            pass
        for push in pushes[-2:]:
            payload = json.loads(push["data"])
            assert payload["title"] == "Task assigned"
            assert payload["message"] == "Please review the budget."
            assert payload["silent"] is True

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


@pytest.mark.parametrize(("port", "transport"), [(465, "ssl"), (587, "starttls")])
def test_essential_email_uses_zoho_smtp_and_keeps_invitation_and_recovery_links(
    monkeypatch, port, transport,
):
    from app.services import email
    from types import SimpleNamespace

    letters = []
    sessions = []

    class FakeSMTP:
        def __init__(self, host, smtp_port, **kwargs):
            self.host = host
            self.port = smtp_port
            self.options = kwargs
            self.logins = []
            self.tls_calls = 0
            sessions.append(self)

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def ehlo(self):
            return 250, b"ok"

        def starttls(self, *, context):
            assert context is not None
            self.tls_calls += 1
            return 220, b"ready"

        def login(self, username, password):
            self.logins.append((username, password))
            return 235, b"authenticated"

        def send_message(self, message, *, from_addr, to_addrs):
            letters.append((message, from_addr, to_addrs))
            return {}

    settings = SimpleNamespace(
        zoho_smtp_host="smtppro.zoho.com",
        zoho_smtp_port=port,
        zoho_smtp_username="nexus@zemicon.in",
        zoho_smtp_password="test-app-password",
        zoho_from_email="nexus@zemicon.in",
    )
    monkeypatch.setattr(email, "get_settings", lambda: settings)
    if transport == "ssl":
        monkeypatch.setattr(email.smtplib, "SMTP_SSL", FakeSMTP)
    else:
        monkeypatch.setattr(email.smtplib, "SMTP", FakeSMTP)

    email.send_invitation_email(
        recipient="e@example.com", full_name="Employee", role="employee", team_name=None,
        expires_at="2026-12-10", accept_url="https://workspace.example/accept-invite?token=example",
    )
    email.send_password_reset_email(
        recipient="e@example.com", full_name="Employee",
        reset_url="https://workspace.example/reset-password?token=example", expires_minutes=30,
    )
    email._send_email(
        "e@example.com", "Task assigned", "Please open the task.", "<p>Open the task.</p>",
        idempotency_key="notification/example-id",
    )
    email._send_email(
        "e@example.com", "Task assigned", "Please open the task.", "<p>Open the task.</p>",
        idempotency_key="notification/example-id",
    )

    invite_message, reset_message = letters[0][0], letters[1][0]
    assert "/accept-invite?token=example" in invite_message.get_body(preferencelist=("plain",)).get_content()
    assert "/reset-password?token=example" in reset_message.get_body(preferencelist=("plain",)).get_content()
    assert all(to_addrs == ["e@example.com"] for _, _, to_addrs in letters)
    assert all(from_addr == "nexus@zemicon.in" for _, from_addr, _ in letters)
    assert sessions[0].host == "smtppro.zoho.com"
    assert all(session.port == port for session in sessions)
    assert all(session.logins == [("nexus@zemicon.in", "test-app-password")] for session in sessions)
    if transport == "starttls":
        assert all(session.tls_calls == 1 for session in sessions)
    assert letters[2][0]["Message-ID"] == letters[3][0]["Message-ID"]



def test_realtime_token_requires_enablement_and_carries_only_recipient_scope(monkeypatch):
    settings = Settings(_env_file=None, notification_realtime_enabled=False,
                        notification_realtime_url="https://example.supabase.co",
                        notification_realtime_public_key="test-public-key",
                        notification_realtime_signing_secret="test-signing-key-only-not-production")
    monkeypatch.setattr("app.api.v1.notifications.get_settings", lambda: settings)
    user = Principal(uuid4(), {"Employee"}, set(), set(), "Employee", "emp@example.com")
    monkeypatch.setattr("app.services.notification_realtime.get_settings", lambda: settings)
    monkeypatch.setattr("app.services.notification_realtime.SUPABASE_KEY", "test-service-key")
    config = delivery_config(user)
    assert config["realtime"] is None
    assert config["live_stream"] is True
    settings.notification_realtime_enabled = True
    config = delivery_config(user)
    assert config["live_stream"] is False
    config = config["realtime"]
    claims = jwt.decode(config["token"], settings.notification_realtime_signing_secret,
                        algorithms=["HS256"], audience="authenticated")
    assert claims["role"] == "authenticated"
    assert claims["sub"] != str(user.id)
    assert claims["workspace_notification_recipient"] == str(user.id)
    assert claims["workspace_realtime"] == "notifications"
    assert claims["exp"] - claims["iat"] == 300
    assert config["topic"] == f"workspace-notifications:{user.id}"
