"""Index readings by lowercased city, for filters that ignore case.

Revision: 0003
Revises: 0002
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE INDEX weather_readings_city_ci_idx "
        "ON weather_readings (lower(city), observed_at DESC)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX weather_readings_city_ci_idx")
