"""Desk 0005: the backtests a user keeps.

``desk_backtests`` holds one row per saved run. ``report`` is the whole record
the skill's engine published (settings, trades, equity points); the columns
beside it are what the list reads, so listing never loads a report.

Rollback: ``python -m src.packs.migrate downgrade desk 0004``
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

requires_base = "163"


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE desk_backtests (
            backtest_id uuid DEFAULT gen_random_uuid() PRIMARY KEY,
            user_id character varying(255) NOT NULL
                REFERENCES users (user_id) ON DELETE CASCADE,
            workspace_id character varying(255),
            name text NOT NULL,
            symbol character varying(64) NOT NULL,
            timeframe character varying(16) NOT NULL,
            start_date date NOT NULL,
            end_date date NOT NULL,
            inputs jsonb NOT NULL,
            metrics jsonb NOT NULL,
            report jsonb NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX desk_backtests_user_idx "
        "ON desk_backtests (user_id, created_at DESC)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS desk_backtests")
