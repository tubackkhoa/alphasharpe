"""Accounts 0003: what the operator set for each plan.

``account_plan_settings`` holds one row per plan whose models or daily turns
the operator changed on the admin page. A plan with no row keeps the defaults
in ``plans.json``; a row holds both settings, so it is read whole.

- ``models``: the models the plan runs, NULL for every model.
- ``daily_queries``: the agent turns a day, NULL for no limit.

Rollback: ``python -m src.packs.migrate downgrade accounts 0002``
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

requires_base = "166"


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE account_plan_settings (
            plan character varying(32) PRIMARY KEY,
            models text[],
            daily_queries integer CHECK (daily_queries >= 0),
            updated_by text,
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS account_plan_settings")
