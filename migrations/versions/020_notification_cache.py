"""Track the version of each recipient's notification feed."""

from alembic import op

revision = "020_notification_cache"
down_revision = "019_attendance_exclusions"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE public.notification_feed_revisions (
            user_id uuid PRIMARY KEY REFERENCES public.profiles(id) ON DELETE CASCADE,
            revision uuid NOT NULL DEFAULT gen_random_uuid()
        );
        ALTER TABLE public.notification_feed_revisions ENABLE ROW LEVEL SECURITY;
        REVOKE ALL ON public.notification_feed_revisions FROM PUBLIC;

        CREATE FUNCTION public.bump_notification_feed_revision() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                -- A profile deletion can cascade to both tables.
                UPDATE public.notification_feed_revisions
                SET revision = gen_random_uuid() WHERE user_id = OLD.user_id;
                RETURN OLD;
            END IF;

            IF TG_OP = 'UPDATE' THEN
                IF (OLD.user_id, OLD.id, OLD.event_type, OLD.title, OLD.message,
                    OLD.link_url, OLD.is_read, OLD.created_at)
                    IS NOT DISTINCT FROM
                   (NEW.user_id, NEW.id, NEW.event_type, NEW.title, NEW.message,
                    NEW.link_url, NEW.is_read, NEW.created_at) THEN
                    RETURN NEW;
                END IF;

                IF OLD.user_id IS DISTINCT FROM NEW.user_id THEN
                    UPDATE public.notification_feed_revisions
                    SET revision = gen_random_uuid() WHERE user_id = OLD.user_id;
                END IF;
            END IF;

            INSERT INTO public.notification_feed_revisions (user_id) VALUES (NEW.user_id)
            ON CONFLICT (user_id) DO UPDATE SET revision = excluded.revision;
            RETURN NEW;
        END;
        $$;
        REVOKE ALL ON FUNCTION public.bump_notification_feed_revision() FROM PUBLIC;

        CREATE TRIGGER bump_notification_feed_revision
        AFTER INSERT OR DELETE OR UPDATE OF user_id, id, event_type, title, message,
            link_url, is_read, created_at ON public.notifications
        FOR EACH ROW EXECUTE FUNCTION public.bump_notification_feed_revision();

        INSERT INTO public.notification_feed_revisions (user_id)
        SELECT DISTINCT user_id FROM public.notifications
        ON CONFLICT (user_id) DO NOTHING;
    """)
    for role in ("anon", "authenticated"):
        op.execute(f"""
            DO $$ BEGIN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') THEN
                    REVOKE ALL ON public.notification_feed_revisions FROM {role};
                END IF;
            END $$;
        """)


def downgrade():
    op.execute("""
        DROP TRIGGER bump_notification_feed_revision ON public.notifications;
        DROP FUNCTION public.bump_notification_feed_revision();
        DROP TABLE public.notification_feed_revisions;
    """)
