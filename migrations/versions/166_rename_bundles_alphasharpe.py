"""Carry account switches over to the bundles' AlphaSharpe names.

The four bundles under ``plugins/langalpha_*`` are now named
``alphasharpe-*`` in their ``plugin.json``. A bundle's name is its identity, and
the only place one is stored is an account's off switch
(``user_mcp_builtin_disables`` with ``kind = 'bundle'``), so a switch left under
the old name would stop matching and turn the bundle back on. None of the four
ships a subagent, so no ``plugin:<name>/`` override key needs moving.

A switch already under the new name wins; the old one is dropped. The owners'
workspaces are bumped, since a disable changes what their grants resolve to.

Revision ID: 166
Revises: 165
"""

from alembic import op

revision = "166"
down_revision = "165"
branch_labels = None
depends_on = None

# Pinned here rather than read from the manifests, as 030 explains.
_RENAMES = (
    ("langalpha-deliverables", "alphasharpe-deliverables"),
    ("langalpha-market-data", "alphasharpe-market-data"),
    ("langalpha-research", "alphasharpe-research"),
    ("langalpha-service", "alphasharpe-service"),
)


def _move(pairs: tuple[tuple[str, str], ...]) -> None:
    values = ", ".join(f"('{old}', '{new}')" for old, new in pairs)
    op.execute(f"""
        CREATE TEMP TABLE bundle_renames_166 ON COMMIT DROP AS
        SELECT d.user_id, r.old_name, r.new_name
          FROM user_mcp_builtin_disables d
          JOIN (VALUES {values}) AS r(old_name, new_name) ON d.name = r.old_name
         WHERE d.kind = 'bundle'
    """)
    op.execute("""
        DELETE FROM user_mcp_builtin_disables d
         USING bundle_renames_166 r
         WHERE d.kind = 'bundle' AND d.user_id = r.user_id AND d.name = r.old_name
           AND EXISTS (
               SELECT 1 FROM user_mcp_builtin_disables x
                WHERE x.kind = 'bundle' AND x.user_id = r.user_id AND x.name = r.new_name
           )
    """)
    op.execute("""
        UPDATE user_mcp_builtin_disables d SET name = r.new_name
          FROM bundle_renames_166 r
         WHERE d.kind = 'bundle' AND d.user_id = r.user_id AND d.name = r.old_name
    """)
    op.execute("""
        UPDATE workspaces ws SET mcp_config_version = ws.mcp_config_version + 1
         WHERE ws.user_id IN (SELECT user_id FROM bundle_renames_166)
    """)
    op.execute("DROP TABLE bundle_renames_166")


def upgrade() -> None:
    _move(_RENAMES)


def downgrade() -> None:
    _move(tuple((new, old) for old, new in _RENAMES))
