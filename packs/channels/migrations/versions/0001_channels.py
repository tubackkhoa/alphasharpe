"""Channels 0001: the channel gateway's own rows.

A bot is the deployment's (``bot_id`` empty, its token in the environment)
or one a user brought (``channel_bots``, its token in that user's vault),
which serves that user alone. ``channel_identities`` links one chat-app
account, through one bot, to one user, with the chat the bot answers it in
and the conversations that chat has running. ``channel_link_codes`` holds
the one-time codes that link one, by hash. ``channel_settings`` is each
user's chat-app settings (``channels.json``), saved only over the version
the writer read. ``channel_updates`` records every inbound update once, so a
redelivered one starts nothing, and leases the one being handled.
``channel_sends`` records each delivery the agent asked for, so a replayed
call sends nothing twice and a turn's final answer is held back once the
agent wrote to its chat. ``channel_automation_runs`` holds the targets an
automation run's start resolved and the record its finish answered.

Rollback: ``python -m src.packs.migrate downgrade channels base``
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

requires_base = "166"


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE channel_bots (
            app character varying(32) NOT NULL,
            bot_id character varying(64) NOT NULL CHECK (bot_id <> ''),
            user_id character varying(255) NOT NULL
                REFERENCES users (user_id) ON DELETE CASCADE,
            username text NOT NULL,
            registered_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (app, bot_id),
            UNIQUE (user_id, app)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE channel_identities (
            app character varying(32) NOT NULL,
            bot_id character varying(64) NOT NULL DEFAULT '',
            external_user_id character varying(128) NOT NULL,
            user_id character varying(255) NOT NULL
                REFERENCES users (user_id) ON DELETE CASCADE,
            chat_id character varying(128) NOT NULL,
            display_name text,
            username text,
            conversations jsonb NOT NULL DEFAULT '{}'::jsonb,
            linked_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (app, bot_id, external_user_id),
            UNIQUE (user_id, app)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE channel_link_codes (
            code_hash character(64) PRIMARY KEY,
            user_id character varying(255) NOT NULL
                REFERENCES users (user_id) ON DELETE CASCADE,
            app character varying(32) NOT NULL,
            bot_id character varying(64) NOT NULL DEFAULT '',
            expires_at timestamptz NOT NULL,
            used_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX channel_link_codes_user_idx ON channel_link_codes (user_id, app)"
    )
    op.execute(
        """
        CREATE TABLE channel_settings (
            user_id character varying(255) PRIMARY KEY
                REFERENCES users (user_id) ON DELETE CASCADE,
            version bigint NOT NULL DEFAULT 0,
            settings jsonb NOT NULL DEFAULT '{}'::jsonb,
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE channel_updates (
            app character varying(32) NOT NULL,
            bot_id character varying(64) NOT NULL DEFAULT '',
            update_id character varying(128) NOT NULL,
            payload jsonb NOT NULL,
            status character varying(16) NOT NULL DEFAULT 'received'
                CHECK (status IN ('received', 'running', 'done')),
            lease_until timestamptz,
            attempts integer NOT NULL DEFAULT 0,
            received_at timestamptz NOT NULL DEFAULT now(),
            done_at timestamptz,
            PRIMARY KEY (app, bot_id, update_id)
        )
        """
    )
    op.execute(
        "CREATE INDEX channel_updates_open_idx ON channel_updates (lease_until) "
        "WHERE status <> 'done'"
    )
    op.execute(
        """
        CREATE TABLE channel_sends (
            user_id character varying(255) NOT NULL
                REFERENCES users (user_id) ON DELETE CASCADE,
            send_key character varying(512) NOT NULL,
            run_id character varying(255),
            thread_id character varying(255),
            automation_execution_id character varying(255),
            app character varying(32),
            address character varying(255),
            chat_id character varying(128),
            has_text boolean NOT NULL DEFAULT false,
            status character varying(16) NOT NULL DEFAULT 'sending'
                CHECK (status IN ('sending', 'done')),
            result jsonb,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id, send_key)
        )
        """
    )
    op.execute("CREATE INDEX channel_sends_run_idx ON channel_sends (run_id)")
    op.execute(
        "CREATE INDEX channel_sends_execution_idx ON channel_sends (automation_execution_id)"
    )
    op.execute(
        """
        CREATE TABLE channel_automation_runs (
            execution_id character varying(255) PRIMARY KEY,
            user_id character varying(255) NOT NULL
                REFERENCES users (user_id) ON DELETE CASCADE,
            automation_name text NOT NULL DEFAULT '',
            thread_id character varying(255),
            targets jsonb NOT NULL,
            finish jsonb,
            finishing_until timestamptz,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS channel_automation_runs")
    op.execute("DROP TABLE IF EXISTS channel_sends")
    op.execute("DROP TABLE IF EXISTS channel_updates")
    op.execute("DROP TABLE IF EXISTS channel_settings")
    op.execute("DROP TABLE IF EXISTS channel_link_codes")
    op.execute("DROP TABLE IF EXISTS channel_identities")
    op.execute("DROP TABLE IF EXISTS channel_bots")
