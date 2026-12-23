"""Keep suspect readings, with the reasons to doubt them.

Downgrade: the old schema rejects implausible humidity and negative wind speed, so every reading
flagged suspect (`issues` not empty) is deleted, whatever its values; the `issues` of the others are
dropped with the column.

Revision: 0002
Revises: 0001
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE weather_readings ADD COLUMN issues jsonb NOT NULL DEFAULT '[]'")
    # Plausibility is now flagged in `issues` instead of enforced, so suspect values can be stored.
    op.execute(
        "ALTER TABLE weather_readings DROP CONSTRAINT weather_readings_humidity_percent_check"
    )
    op.execute("ALTER TABLE weather_readings DROP CONSTRAINT weather_readings_wind_speed_mps_check")


def downgrade() -> None:
    op.execute("DELETE FROM weather_readings WHERE issues <> '[]'")
    op.execute(
        "ALTER TABLE weather_readings ADD CONSTRAINT weather_readings_wind_speed_mps_check "
        "CHECK (wind_speed_mps >= 0)"
    )
    op.execute(
        "ALTER TABLE weather_readings ADD CONSTRAINT weather_readings_humidity_percent_check "
        "CHECK (humidity_percent BETWEEN 0 AND 100)"
    )
    op.execute("ALTER TABLE weather_readings DROP COLUMN issues")
