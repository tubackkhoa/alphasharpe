"""Channels 0002: the reply window, for an app that has one (WhatsApp).

``channel_identities.last_inbound_at`` is when the account last wrote to its
bot, which opens the window. ``channel_held`` keeps what the gateway would
have sent past the window, text and the workspace files it named, until the
user writes again; ``noticed`` marks the row whose send told the user that
an update is waiting, so one notice serves every row held after it.

Rollback: ``python -m src.packs.migrate downgrade channels 0001``
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

requires_base = "166"


def upgrade() -> None:
    op.execute("ALTER TABLE channel_identities ADD COLUMN last_inbound_at timestamptz")
    op.execute(
        """
        CREATE TABLE channel_held (
            id bigserial PRIMARY KEY,
            user_id character varying(255) NOT NULL
                REFERENCES users (user_id) ON DELETE CASCADE,
            app character varying(32) NOT NULL,
            text text NOT NULL DEFAULT '',
            files jsonb NOT NULL DEFAULT '[]'::jsonb,
            noticed boolean NOT NULL DEFAULT false,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX channel_held_user_idx ON channel_held (user_id, app, id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS channel_held")
    op.execute("ALTER TABLE channel_identities DROP COLUMN IF EXISTS last_inbound_at")
