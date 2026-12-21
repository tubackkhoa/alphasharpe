"""Desk 0004: the central bank officials a user follows, and what they said.

``desk_official_follows`` holds one row per official, or per whole bank, the
user follows; the roster itself is ``officials.json``, so a key here names a
row there. ``desk_official_items`` holds each speech, announcement or post the
agent found for the user, once per address: a second run that meets the same
page records nothing.

Rollback: ``python -m src.packs.migrate downgrade desk 0003``
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

requires_base = "163"


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE desk_official_follows (
            user_id character varying(255) NOT NULL
                REFERENCES users (user_id) ON DELETE CASCADE,
            subject character varying(16) NOT NULL
                CHECK (subject IN ('official', 'bank')),
            subject_key character varying(64) NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id, subject, subject_key)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE desk_official_items (
            item_id uuid DEFAULT gen_random_uuid() PRIMARY KEY,
            user_id character varying(255) NOT NULL
                REFERENCES users (user_id) ON DELETE CASCADE,
            workspace_id character varying(255),
            thread_id character varying(255),
            bank character varying(16) NOT NULL,
            official_key character varying(64),
            kind character varying(16) NOT NULL
                CHECK (kind IN ('speech', 'announcement', 'post')),
            title text NOT NULL,
            url text NOT NULL,
            published_at timestamptz NOT NULL,
            summary text,
            found_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (user_id, url)
        )
        """
    )
    op.execute(
        "CREATE INDEX desk_official_items_user_idx "
        "ON desk_official_items (user_id, published_at DESC)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS desk_official_items")
    op.execute("DROP TABLE IF EXISTS desk_official_follows")
