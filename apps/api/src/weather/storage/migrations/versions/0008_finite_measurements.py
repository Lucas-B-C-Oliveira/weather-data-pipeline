"""Readings hold finite numbers only: no NaN, no infinity.

A NaN stored once broke every read that served it (JSON has no NaN), until it was deleted by hand.
PostgreSQL treats NaN as equal to NaN and greater than every number ("PostgreSQL treats NaN values
as equal", postgresql.org/docs/current/datatype-numeric.html#DATATYPE-FLOAT), so `x = x` would not
catch it; the check names the three special values instead.

Existing rows with one are deleted, not kept with an empty value: a reading is its three values,
the columns are NOT NULL, and a value that is not a number was never a measurement.

Downgrade: the checks are dropped; nothing else changes.

Revision: 0008
Revises: 0007
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

COLUMNS = ("temperature_c", "humidity_percent", "wind_speed_mps")
SPECIAL = "('NaN'::double precision, 'Infinity'::double precision, '-Infinity'::double precision)"


def upgrade() -> None:
    not_finite = " OR ".join(f"{column} IN {SPECIAL}" for column in COLUMNS)
    op.execute(f"DELETE FROM weather_readings WHERE {not_finite}")  # noqa: S608 - constants only
    for column in COLUMNS:
        op.execute(
            f"ALTER TABLE weather_readings ADD CONSTRAINT weather_readings_{column}_finite "
            f"CHECK ({column} NOT IN {SPECIAL})"
        )


def downgrade() -> None:
    for column in COLUMNS:
        op.execute(f"ALTER TABLE weather_readings DROP CONSTRAINT weather_readings_{column}_finite")
