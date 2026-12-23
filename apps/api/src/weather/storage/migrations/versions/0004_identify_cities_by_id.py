"""Identify cities by a stable id, not by name: namesakes ("Springfield") no longer collide.

Cities get their own table, keyed by `geonames:<id>`. Readings point to it, and each run keeps which
place every requested name became (`resolutions`).

Existing data is kept: the 10 predefined cities get their GeoNames ids; any other stored city gets
`legacy:<lowercased name>`, and the next geocoding of that name nearby continues it.

Downgrade loses what the old schema cannot hold: the `cities` table, with every GeoNames id, region
and country name (readings keep the name, country code and coordinates); each run's `resolutions`;
and, as namesakes share one name again, all but one reading per name and time.

Revision: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

# Frozen here on purpose: a migration must not change when the application's city list does.
PREDEFINED = {
    "new york": ("geonames:5128581", "United States", "New York"),
    "tokyo": ("geonames:1850147", "Japan", "Tokyo"),
    "london": ("geonames:2643743", "United Kingdom", "England"),
    "paris": ("geonames:2988507", "France", "Île-de-France Region"),
    "berlin": ("geonames:2950159", "Germany", "State of Berlin"),
    "sydney": ("geonames:2147714", "Australia", "New South Wales"),
    "mumbai": ("geonames:1275339", "India", "Maharashtra"),
    "cape town": ("geonames:3369157", "South Africa", "Western Cape"),
    "moscow": ("geonames:524901", "Russia", "Moscow"),
    "rio de janeiro": ("geonames:3451190", "Brazil", "Rio de Janeiro"),
}


def upgrade() -> None:
    op.execute("""
        CREATE TABLE cities (
            id           text             PRIMARY KEY,
            name         text             NOT NULL,
            country_code text,
            country      text,
            region       text,
            latitude     double precision NOT NULL CHECK (latitude BETWEEN -90 AND 90),
            longitude    double precision NOT NULL CHECK (longitude BETWEEN -180 AND 180)
        )
    """)
    op.execute("CREATE INDEX cities_name_ci_idx ON cities (lower(name))")
    op.execute("CREATE TEMPORARY TABLE predefined (key text, id text, country text, region text)")
    op.get_bind().execute(
        sa.text("INSERT INTO predefined VALUES (:key, :id, :country, :region)"),
        [
            {"key": key, "id": city_id, "country": country, "region": region}
            for key, (city_id, country, region) in PREDEFINED.items()
        ],
    )

    # Each stored name becomes one city, with its latest coordinates.
    op.execute("""
        INSERT INTO cities (id, name, country_code, country, region, latitude, longitude)
        SELECT DISTINCT ON (lower(r.city))
               coalesce(p.id, 'legacy:' || lower(r.city)), r.city, r.country_code,
               p.country, p.region, r.latitude, r.longitude
        FROM weather_readings r
        LEFT JOIN predefined p ON p.key = lower(r.city)
        ORDER BY lower(r.city), r.observed_at DESC
    """)
    op.execute("ALTER TABLE weather_readings ADD COLUMN city_id text")
    op.execute("""
        UPDATE weather_readings r
        SET city_id = coalesce(
            (SELECT p.id FROM predefined p WHERE p.key = lower(r.city)), 'legacy:' || lower(r.city)
        )
    """)
    # "Tokyo" and "tokyo" stored at the same time are one observation: keep one.
    op.execute("""
        DELETE FROM weather_readings r
        USING weather_readings other
        WHERE r.city_id = other.city_id AND r.observed_at = other.observed_at
          AND r.ctid > other.ctid
    """)
    op.execute("DROP TABLE predefined")

    op.execute("DROP INDEX weather_readings_city_ci_idx")
    op.execute("ALTER TABLE weather_readings DROP CONSTRAINT weather_readings_pkey")
    op.execute("ALTER TABLE weather_readings ALTER COLUMN city_id SET NOT NULL")
    op.execute("ALTER TABLE weather_readings ADD PRIMARY KEY (city_id, observed_at)")
    op.execute(
        "ALTER TABLE weather_readings ADD CONSTRAINT weather_readings_city_id_fkey "
        "FOREIGN KEY (city_id) REFERENCES cities (id)"
    )
    op.execute(
        "ALTER TABLE weather_readings "
        "DROP COLUMN city, DROP COLUMN country_code, DROP COLUMN latitude, DROP COLUMN longitude"
    )
    op.execute("ALTER TABLE collection_runs ADD COLUMN resolutions jsonb NOT NULL DEFAULT '[]'")


def downgrade() -> None:
    op.execute("ALTER TABLE collection_runs DROP COLUMN resolutions")
    op.execute("""
        ALTER TABLE weather_readings
            ADD COLUMN city         text,
            ADD COLUMN country_code text,
            ADD COLUMN latitude     double precision,
            ADD COLUMN longitude    double precision
    """)
    op.execute("""
        UPDATE weather_readings r
        SET city = c.name, country_code = c.country_code,
            latitude = c.latitude, longitude = c.longitude
        FROM cities c
        WHERE c.id = r.city_id
    """)
    op.execute("""
        DELETE FROM weather_readings r
        USING weather_readings other
        WHERE r.city = other.city AND r.observed_at = other.observed_at
          AND r.ctid > other.ctid
    """)
    op.execute("ALTER TABLE weather_readings DROP CONSTRAINT weather_readings_pkey")
    op.execute("ALTER TABLE weather_readings DROP COLUMN city_id")
    op.execute("""
        ALTER TABLE weather_readings
            ALTER COLUMN city SET NOT NULL,
            ALTER COLUMN latitude SET NOT NULL,
            ALTER COLUMN longitude SET NOT NULL,
            ADD CONSTRAINT weather_readings_latitude_check CHECK (latitude BETWEEN -90 AND 90),
            ADD CONSTRAINT weather_readings_longitude_check CHECK (longitude BETWEEN -180 AND 180),
            ADD PRIMARY KEY (city, observed_at)
    """)
    op.execute(
        "CREATE INDEX weather_readings_city_ci_idx "
        "ON weather_readings (lower(city), observed_at DESC)"
    )
    op.execute("DROP TABLE cities")
