"""Accounts 0001: each user's plan.

``account_plans`` holds one row per user an operator put on a plan. A user
with no row is on the default plan (``plans.json``), so every user has exactly
one plan and a new user starts on it without a write.

Rollback: ``python -m src.packs.migrate downgrade accounts base``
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
        CREATE TABLE account_plans (
            user_id character varying(255) PRIMARY KEY
                REFERENCES users (user_id) ON DELETE CASCADE,
            plan character varying(32) NOT NULL,
            updated_by text,
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS account_plans")
