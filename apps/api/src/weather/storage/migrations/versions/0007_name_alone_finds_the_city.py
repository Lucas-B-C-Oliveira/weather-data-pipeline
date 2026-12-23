"""Remember whether a city's name alone finds it, so every view names it the same way.

`resolves_by_name` is true for the predefined cities and for a city a run found from its bare
name; false for one found only through a qualifier ("Paris, US" is Paris, Texas). A city whose
flag is false, or that shares its name with another stored city, is shown with its region and
country (`weather.models.CityNames`).

Existing cities: true for the 10 predefined ones; true for a `legacy:` city, since before ids
every name was geocoded alone and took the first match; true for a city that some stored run
resolved from a name without a qualifier (no comma); false otherwise.

Downgrade: the column is dropped, and with it what each city's name alone finds.

Revision: 0007
Revises: 0006
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

# Frozen here on purpose: a migration must not change when the application's city list does.
PREDEFINED_IDS = (
    "geonames:5128581",
    "geonames:1850147",
    "geonames:2643743",
    "geonames:2988507",
    "geonames:2950159",
    "geonames:2147714",
    "geonames:1275339",
    "geonames:3369157",
    "geonames:524901",
    "geonames:3451190",
)


def upgrade() -> None:
    op.execute("ALTER TABLE cities ADD COLUMN resolves_by_name boolean NOT NULL DEFAULT false")
    predefined = ", ".join(f"'{city_id}'" for city_id in PREDEFINED_IDS)
    op.execute(f"""
        UPDATE cities c SET resolves_by_name = true
        WHERE c.id IN ({predefined})
           OR c.id LIKE 'legacy:%'
           OR EXISTS (
               SELECT 1
               FROM collection_runs r, jsonb_array_elements(r.resolutions) resolution
               WHERE resolution -> 'city' ->> 'id' = c.id
                 AND strpos(resolution ->> 'query', ',') = 0
           )
    """)  # noqa: S608 - the ids are the constants above


def downgrade() -> None:
    op.execute("ALTER TABLE cities DROP COLUMN resolves_by_name")
