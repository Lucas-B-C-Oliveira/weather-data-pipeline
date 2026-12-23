"""Drop the index of migration 0005: the primary key already serves each city's latest reading.

PostgreSQL reads a B-tree index backwards as well as forwards (postgresql.org/docs/current/
indexes-ordering.html), so the primary key `(city_id, observed_at)` gives one city's readings
newest first. The latest-reading query now asks it for exactly that, one row per city (a LATERAL
subquery with `ORDER BY observed_at DESC LIMIT 1`); the extra index only cost every insert.

Revision: 0006
Revises: 0005
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP INDEX weather_readings_latest_idx")


def downgrade() -> None:
    op.execute(
        "CREATE INDEX weather_readings_latest_idx ON weather_readings (city_id, observed_at DESC)"
    )
