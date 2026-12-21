"""Accounts 0004: invitations to an organization.

``account_invitations`` holds each invitation an organization's manager (or
the operator) made: the organization it adds people to, optionally one of its
teams, the role it grants, when it expires, how many times it may be used and
how many it has been, and whether it was revoked. The code itself is kept only
as its SHA-256 (``code_hash``): it is a credential, shown once to the person
who made it. An invitation goes with its organization, and with its team.

Rollback: ``python -m src.packs.migrate downgrade accounts 0003``
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

requires_base = "166"


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE account_invitations (
            invitation_id character varying(64) PRIMARY KEY,
            code_hash character(64) NOT NULL UNIQUE,
            org_id character varying(64) NOT NULL
                REFERENCES account_orgs (org_id) ON DELETE CASCADE,
            team_id character varying(64),
            role character varying(16) NOT NULL DEFAULT 'member'
                CHECK (role IN ('admin', 'member')),
            created_by text,
            created_at timestamptz NOT NULL DEFAULT now(),
            expires_at timestamptz NOT NULL,
            max_uses integer NOT NULL DEFAULT 1 CHECK (max_uses >= 1),
            use_count integer NOT NULL DEFAULT 0
                CHECK (use_count >= 0 AND use_count <= max_uses),
            revoked_at timestamptz,
            revoked_by text,
            FOREIGN KEY (org_id, team_id)
                REFERENCES account_teams (org_id, team_id) ON DELETE CASCADE
        )
        """
    )
    op.execute(
        "CREATE INDEX account_invitations_org_idx"
        " ON account_invitations (org_id, created_at)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS account_invitations")
