"""Queue private Supabase Realtime signals from the workspace database."""

from alembic import op


revision = "022_notification_realtime_outbox"
down_revision = "021_community_forum"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE public.notification_realtime_outbox (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            notification_id uuid NOT NULL REFERENCES public.notifications(id) ON DELETE CASCADE,
            user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
            event_type text NOT NULL CHECK (event_type IN ('created', 'changed')),
            payload jsonb NOT NULL DEFAULT '{}'::jsonb,
            attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
            created_at timestamptz NOT NULL DEFAULT now(),
            next_attempt timestamptz NOT NULL DEFAULT now(),
            UNIQUE (notification_id, event_type)
        );
        CREATE INDEX notification_realtime_outbox_pending
            ON public.notification_realtime_outbox(next_attempt, created_at);

        CREATE FUNCTION public.queue_notification_realtime_signal() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        BEGIN
            IF TG_OP = 'INSERT' THEN
                INSERT INTO public.notification_realtime_outbox
                    (notification_id, user_id, event_type, payload)
                VALUES (NEW.id, NEW.user_id, 'created', jsonb_build_object('id', NEW.id))
                ON CONFLICT (notification_id, event_type) DO NOTHING;
            ELSIF NEW.is_read IS DISTINCT FROM OLD.is_read THEN
                INSERT INTO public.notification_realtime_outbox
                    (notification_id, user_id, event_type, payload)
                VALUES (NEW.id, NEW.user_id, 'changed', '{}'::jsonb)
                ON CONFLICT (notification_id, event_type) DO NOTHING;
            END IF;
            RETURN NEW;
        END;
        $$;
        REVOKE ALL ON FUNCTION public.queue_notification_realtime_signal() FROM PUBLIC;

        CREATE TRIGGER queue_notification_realtime_signal
        AFTER INSERT OR UPDATE OF is_read ON public.notifications
        FOR EACH ROW EXECUTE FUNCTION public.queue_notification_realtime_signal();

        ALTER TABLE public.notification_realtime_outbox ENABLE ROW LEVEL SECURITY;
        REVOKE ALL ON public.notification_realtime_outbox FROM PUBLIC;
    """)
    for role in ("anon", "authenticated"):
        op.execute(f"""
            DO $$ BEGIN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') THEN
                    REVOKE ALL ON public.notification_realtime_outbox FROM {role};
                END IF;
            END $$;
        """)


def downgrade():
    op.execute("""
        DROP TRIGGER queue_notification_realtime_signal ON public.notifications;
        DROP FUNCTION public.queue_notification_realtime_signal();
        DROP TABLE public.notification_realtime_outbox;
    """)
