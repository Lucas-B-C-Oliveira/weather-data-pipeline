"""Index each city's readings newest first, for its latest reading.

Written for `DISTINCT ON (city_id) ... ORDER BY city_id, observed_at DESC`, whose mixed directions
the primary key `(city_id, observed_at)` cannot give in one scan. It was never needed: PostgreSQL
reads an index backwards too, so the primary key serves `city_id DESC, observed_at DESC`, and each
city's newest reading (postgresql.org/docs/current/indexes-ordering.html). Migration 0006 drops it;
the query asks the primary key instead.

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
