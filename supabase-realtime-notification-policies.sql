-- Run once in the Supabase project's SQL Editor when the workspace data lives
-- in a separate/local PostgreSQL database. This secures only notification
-- topics and preserves policies for other Realtime topics.

DROP POLICY IF EXISTS workspace_notification_receive ON realtime.messages;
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

DROP POLICY IF EXISTS workspace_notification_topic_guard ON realtime.messages;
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

DO $$
DECLARE
    action text;
    policy_name text;
    policy_clauses text;
BEGIN
    FOREACH action IN ARRAY ARRAY['INSERT', 'UPDATE', 'DELETE'] LOOP
        policy_name := 'workspace_notification_no_' || lower(action);
        EXECUTE format('DROP POLICY IF EXISTS %I ON realtime.messages', policy_name);
        policy_clauses := $policy$
            NOT starts_with(topic, 'workspace-notifications:')
            AND (NULLIF(current_setting('request.jwt.claims', true), '')::jsonb
                ->> 'workspace_realtime') IS DISTINCT FROM 'notifications'
        $policy$;
        IF action = 'INSERT' THEN
            EXECUTE format(
                'CREATE POLICY %I ON realtime.messages AS RESTRICTIVE FOR INSERT TO anon, authenticated WITH CHECK (%s)',
                policy_name, policy_clauses
            );
        ELSIF action = 'UPDATE' THEN
            EXECUTE format(
                'CREATE POLICY %I ON realtime.messages AS RESTRICTIVE FOR UPDATE TO anon, authenticated USING (%s) WITH CHECK (%s)',
                policy_name, policy_clauses, policy_clauses
            );
        ELSE
            EXECUTE format(
                'CREATE POLICY %I ON realtime.messages AS RESTRICTIVE FOR DELETE TO anon, authenticated USING (%s)',
                policy_name, policy_clauses
            );
        END IF;
    END LOOP;
END $$;
