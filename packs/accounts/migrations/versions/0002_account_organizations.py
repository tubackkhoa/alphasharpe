"""Accounts 0002: organizations, their members and their teams.

``account_orgs`` holds the organizations an operator made. A user belongs to
at most one (``account_org_members`` is keyed by the user), as ``admin`` or
``member``. ``account_teams`` are an organization's teams, and
``account_team_members`` who is in each, as ``admin`` or ``member``; a team
member must be a member of the team's organization, so taking someone out of
the organization takes them out of its teams with it. An organization is
deleted only once it has no members.

Rollback: ``python -m src.packs.migrate downgrade accounts 0001``
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

requires_base = "166"


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE account_orgs (
            org_id character varying(64) PRIMARY KEY,
            name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 120),
            created_by text,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX account_orgs_name_key ON account_orgs (lower(name))"
    )
    op.execute(
        """
        CREATE TABLE account_org_members (
            user_id character varying(255) PRIMARY KEY
                REFERENCES users (user_id) ON DELETE CASCADE,
            org_id character varying(64) NOT NULL
                REFERENCES account_orgs (org_id) ON DELETE RESTRICT,
            role character varying(16) NOT NULL
                CHECK (role IN ('admin', 'member')),
            added_by text,
            added_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (org_id, user_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE account_teams (
            team_id character varying(64) PRIMARY KEY,
            org_id character varying(64) NOT NULL
                REFERENCES account_orgs (org_id) ON DELETE CASCADE,
            name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 120),
            created_by text,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (org_id, team_id)
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX account_teams_name_key"
        " ON account_teams (org_id, lower(name))"
    )
    op.execute(
        """
        CREATE TABLE account_team_members (
            team_id character varying(64) NOT NULL,
            org_id character varying(64) NOT NULL,
            user_id character varying(255) NOT NULL,
            role character varying(16) NOT NULL
                CHECK (role IN ('admin', 'member')),
            added_by text,
            added_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (team_id, user_id),
            FOREIGN KEY (org_id, team_id)
                REFERENCES account_teams (org_id, team_id) ON DELETE CASCADE,
            FOREIGN KEY (org_id, user_id)
                REFERENCES account_org_members (org_id, user_id) ON DELETE CASCADE
        )
        """
    )
    op.execute(
        "CREATE INDEX account_team_members_user_idx ON account_team_members (user_id)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS account_team_members")
    op.execute("DROP TABLE IF EXISTS account_teams")
    op.execute("DROP TABLE IF EXISTS account_org_members")
    op.execute("DROP TABLE IF EXISTS account_orgs")
