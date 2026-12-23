"""Index each city's readings newest first, for its latest reading.

`DISTINCT ON (city_id) ... ORDER BY city_id, observed_at DESC` cannot use the primary key
`(city_id, observed_at)` for the descending part; this index serves it whole.

Revision: 0005
Revises: 0004
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE INDEX weather_readings_latest_idx ON weather_readings (city_id, observed_at DESC)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX weather_readings_latest_idx")
