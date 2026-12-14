"""Add workspace community discussions, replies and reactions."""

from alembic import op
import sqlalchemy as sa


revision = "021_community_forum"
down_revision = "020_notification_cache"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "community_posts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("author_id", sa.Uuid(), sa.ForeignKey("public.profiles.id", ondelete="SET NULL")),
        sa.Column("title", sa.String(240), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("category", sa.String(40), nullable=False),
        sa.Column("post_type", sa.String(20), nullable=False, server_default="discussion"),
        sa.Column("tags", sa.JSON(), nullable=False, server_default=sa.text("'[]'::json")),
        sa.Column("is_pinned", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("solution_reply_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("last_activity_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "category IN ('general', 'questions', 'announcements', 'ideas', 'culture', 'recognition')",
            name="ck_community_posts_category",
        ),
        sa.CheckConstraint(
            "post_type IN ('question', 'discussion', 'announcement')",
            name="ck_community_posts_type",
        ),
        schema="public",
    )
    op.create_index("ix_community_posts_category", "community_posts", ["category"], schema="public")
    op.create_index("ix_community_posts_activity", "community_posts", ["last_activity_at"], schema="public")
    op.create_index(
        "ix_community_posts_category_activity",
        "community_posts",
        ["category", "last_activity_at"],
        schema="public",
    )

    op.create_table(
        "community_replies",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "post_id", sa.Uuid(), sa.ForeignKey("public.community_posts.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("author_id", sa.Uuid(), sa.ForeignKey("public.profiles.id", ondelete="SET NULL")),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        schema="public",
    )
    op.create_index(
        "ix_community_replies_post_created",
        "community_replies",
        ["post_id", "created_at"],
        schema="public",
    )
    op.create_foreign_key(
        "fk_community_posts_solution_reply_id_community_replies",
        "community_posts",
        "community_replies",
        ["solution_reply_id"],
        ["id"],
        source_schema="public",
        referent_schema="public",
        ondelete="SET NULL",
    )

    op.create_table(
        "community_post_reactions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "post_id", sa.Uuid(), sa.ForeignKey("public.community_posts.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("public.profiles.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("post_id", "user_id", name="uq_community_post_reactions_post_user"),
        schema="public",
    )
    op.create_index("ix_community_post_reactions_post", "community_post_reactions", ["post_id"], schema="public")

    op.execute("""
        ALTER TABLE public.community_posts ENABLE ROW LEVEL SECURITY;
        ALTER TABLE public.community_replies ENABLE ROW LEVEL SECURITY;
        ALTER TABLE public.community_post_reactions ENABLE ROW LEVEL SECURITY;
        REVOKE ALL ON public.community_posts, public.community_replies,
            public.community_post_reactions FROM PUBLIC;
    """)
    for role in ("anon", "authenticated"):
        op.execute(f"""
            DO $$ BEGIN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') THEN
                    REVOKE ALL ON public.community_posts, public.community_replies,
                        public.community_post_reactions FROM {role};
                END IF;
            END $$;
        """)


def downgrade():
    op.drop_index("ix_community_post_reactions_post", table_name="community_post_reactions", schema="public")
    op.drop_table("community_post_reactions", schema="public")
    op.drop_constraint(
        "fk_community_posts_solution_reply_id_community_replies",
        "community_posts",
        schema="public",
        type_="foreignkey",
    )
    op.drop_index("ix_community_replies_post_created", table_name="community_replies", schema="public")
    op.drop_table("community_replies", schema="public")
    op.drop_index("ix_community_posts_category_activity", table_name="community_posts", schema="public")
    op.drop_index("ix_community_posts_activity", table_name="community_posts", schema="public")
    op.drop_index("ix_community_posts_category", table_name="community_posts", schema="public")
    op.drop_table("community_posts", schema="public")
