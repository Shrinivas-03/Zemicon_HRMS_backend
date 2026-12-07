"""Queue notification delivery and enable private Realtime invalidations."""

from alembic import op
import sqlalchemy as sa

revision = "017_notification_delivery"
down_revision = "016_daily_update_reminders"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE public.push_subscriptions (
            id uuid PRIMARY KEY,
            user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
            endpoint text UNIQUE NOT NULL,
            p256dh text NOT NULL,
            auth text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX push_subscriptions_user ON public.push_subscriptions(user_id);
        CREATE TABLE public.notification_preferences (
            user_id uuid PRIMARY KEY REFERENCES public.profiles(id) ON DELETE CASCADE,
            categories jsonb NOT NULL DEFAULT '{}',
            sound boolean NOT NULL DEFAULT true
        );
        CREATE TABLE public.notification_outbox (
            notification_id uuid PRIMARY KEY REFERENCES public.notifications(id) ON DELETE CASCADE,
            expanded boolean NOT NULL DEFAULT false
        );
        CREATE INDEX notification_outbox_pending ON public.notification_outbox(notification_id) WHERE NOT expanded;
        CREATE TABLE public.notification_deliveries (
            notification_id uuid NOT NULL REFERENCES public.notification_outbox(notification_id) ON DELETE CASCADE,
            destination text NOT NULL,
            attempts integer NOT NULL DEFAULT 0,
            next_attempt timestamptz NOT NULL DEFAULT now(),
            state text NOT NULL DEFAULT 'pending',
            PRIMARY KEY (notification_id, destination)
        );
        CREATE INDEX notification_delivery_pending ON public.notification_deliveries(next_attempt) WHERE state = 'pending';
        CREATE FUNCTION public.queue_workspace_notification() RETURNS trigger
        LANGUAGE plpgsql SET search_path = '' AS $$
        BEGIN
            INSERT INTO public.notification_outbox(notification_id) VALUES (NEW.id) ON CONFLICT DO NOTHING;
            RETURN NEW;
        END;
        $$;
        CREATE TRIGGER queue_workspace_notification AFTER INSERT ON public.notifications
        FOR EACH ROW EXECUTE FUNCTION public.queue_workspace_notification();
    """)
    for table in ("push_subscriptions", "notification_preferences", "notification_outbox", "notification_deliveries"):
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"REVOKE ALL ON public.{table} FROM PUBLIC")
        for role in ("anon", "authenticated"):
            op.execute(f"""
                DO $$ BEGIN
                    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') THEN
                        REVOKE ALL ON public.{table} FROM {role};
                    END IF;
                END $$;
            """)
    available = op.get_bind().scalar(sa.text(
        "SELECT to_regclass('realtime.messages') IS NOT NULL AND "
        "to_regprocedure('realtime.send(jsonb,text,text,boolean)') IS NOT NULL"
    ))
    if available:
        op.execute("""
            -- Realtime probes a row as the built-in authenticated role. The topic guard
            -- must also apply to anon and to any other role with a permissive policy.
            CREATE POLICY workspace_notification_receive ON realtime.messages
            FOR SELECT TO authenticated USING (
                extension = 'broadcast'
                AND topic = realtime.topic()
                AND (NULLIF(current_setting('request.jwt.claims', true), '')::jsonb
                    ->> 'workspace_realtime') = 'notifications'
                AND topic = 'workspace-notifications:' ||
                    (NULLIF(current_setting('request.jwt.claims', true), '')::jsonb
                    ->> 'workspace_notification_recipient')
            );
            CREATE POLICY workspace_notification_topic_guard ON realtime.messages
            AS RESTRICTIVE FOR SELECT TO PUBLIC USING (
                CASE WHEN starts_with(topic, 'workspace-notifications:')
                      OR (NULLIF(current_setting('request.jwt.claims', true), '')::jsonb
                          ->> 'workspace_realtime') = 'notifications'
                THEN current_user = 'authenticated'
                    AND extension = 'broadcast'
                    AND topic = realtime.topic()
                    AND (NULLIF(current_setting('request.jwt.claims', true), '')::jsonb
                        ->> 'workspace_realtime') = 'notifications'
                    AND topic = 'workspace-notifications:' ||
                        (NULLIF(current_setting('request.jwt.claims', true), '')::jsonb
                        ->> 'workspace_notification_recipient')
                ELSE true END
            );
            CREATE FUNCTION public.signal_workspace_notification() RETURNS trigger
            LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
            BEGIN
                IF TG_OP = 'INSERT' THEN
                    PERFORM realtime.send(jsonb_build_object('id', NEW.id), 'created',
                        'workspace-notifications:' || NEW.user_id::text, true);
                ELSIF NEW.is_read IS DISTINCT FROM OLD.is_read THEN
                    PERFORM realtime.send('{}'::jsonb, 'changed',
                        'workspace-notifications:' || NEW.user_id::text, true);
                END IF;
                RETURN NEW;
            EXCEPTION WHEN OTHERS THEN
                RAISE WARNING 'Workspace notification Realtime signal failed (%)', SQLSTATE;
                RETURN NEW;
            END;
            $$;
            REVOKE ALL ON FUNCTION public.signal_workspace_notification() FROM PUBLIC;
            CREATE TRIGGER signal_workspace_notification AFTER INSERT OR UPDATE OF is_read
            ON public.notifications FOR EACH ROW EXECUTE FUNCTION public.signal_workspace_notification();
        """)

        # Preserve other topics for normal clients and prevent client writes to
        # workspace topics, even if another policy allows writes.
        writable_topic = """
            NOT starts_with(topic, 'workspace-notifications:')
            AND (NULLIF(current_setting('request.jwt.claims', true), '')::jsonb
                ->> 'workspace_realtime') IS DISTINCT FROM 'notifications'
        """
        for action, clauses in (
            ("INSERT", f"WITH CHECK ({writable_topic})"),
            ("UPDATE", f"USING ({writable_topic}) WITH CHECK ({writable_topic})"),
            ("DELETE", f"USING ({writable_topic})"),
        ):
            op.execute(f"""
                CREATE POLICY workspace_notification_no_{action.lower()} ON realtime.messages
                AS RESTRICTIVE FOR {action} TO anon, authenticated {clauses}
            """)


def downgrade():
    raise RuntimeError("Downgrade is disabled to preserve notification delivery history")
