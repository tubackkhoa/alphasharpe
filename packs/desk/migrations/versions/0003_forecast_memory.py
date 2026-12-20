"""Desk 0003: what the agent keeps between forecasts of a recurring event.

``desk_forecasts`` holds each probabilistic call on a recurring event (a data
release, an earnings print, a rate decision), and its score once the outcome
is in. ``desk_reasoning_maps`` holds what was learned from an event after it
resolved: the factors, the links between them and where each came from. A map
has no column for an outcome or a probability, because a past answer carried
into the next forecast anchors it; the structure is what transfers.

Rollback: ``python -m src.packs.migrate downgrade desk 0002``
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

requires_base = "163"


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE desk_forecasts (
            forecast_id uuid DEFAULT gen_random_uuid() PRIMARY KEY,
            user_id character varying(255) NOT NULL
                REFERENCES users (user_id) ON DELETE CASCADE,
            workspace_id character varying(255),
            thread_id character varying(255),
            series_key text NOT NULL,
            series text NOT NULL,
            instrument character varying(32),
            question text NOT NULL,
            options jsonb NOT NULL,
            link_checks jsonb NOT NULL DEFAULT '[]'::jsonb,
            size_support character varying(16) NOT NULL,
            rationale text,
            resolves_on date NOT NULL,
            status character varying(16) NOT NULL DEFAULT 'open'
                CHECK (status IN ('open', 'resolved', 'void')),
            outcome text,
            actual text,
            brier double precision,
            hit boolean,
            resolved_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX desk_forecasts_user_idx ON desk_forecasts (user_id, created_at DESC)"
    )
    op.execute(
        "CREATE INDEX desk_forecasts_series_idx ON desk_forecasts (user_id, series_key, status)"
    )
    op.execute(
        """
        CREATE TABLE desk_reasoning_maps (
            map_id uuid DEFAULT gen_random_uuid() PRIMARY KEY,
            user_id character varying(255) NOT NULL
                REFERENCES users (user_id) ON DELETE CASCADE,
            workspace_id character varying(255),
            thread_id character varying(255),
            forecast_id uuid REFERENCES desk_forecasts (forecast_id) ON DELETE SET NULL,
            series_key text NOT NULL,
            series text NOT NULL,
            event text NOT NULL,
            event_date date NOT NULL,
            factors jsonb NOT NULL,
            links jsonb NOT NULL,
            lesson text,
            reopen text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX desk_reasoning_maps_series_idx "
        "ON desk_reasoning_maps (user_id, series_key, event_date DESC)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS desk_reasoning_maps")
    op.execute("DROP TABLE IF EXISTS desk_forecasts")
