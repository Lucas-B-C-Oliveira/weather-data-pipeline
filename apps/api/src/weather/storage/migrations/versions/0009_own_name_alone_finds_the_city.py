"""A city's name alone finds it only when that name is its own.

Open-Meteo matches names by prefix, so a run for "Spring" collected Springs, South Africa, and
marked it `resolves_by_name`: every view then named it bare, "Springs", as if "Springs" alone
found it. Runs now mark only a city bearing the name asked (`CityQuery.found_by_name_alone`).

Existing cities: the flag stays true for the 10 predefined ones, for a `legacy:` city (its id is
the name it was asked by), and for a city that some stored run resolved from a bare name equal to
the city's own, case and accents aside; it becomes false for any other. The flag is only ever
raised by a save (`cities.resolves_by_name OR excluded.resolves_by_name`), so without this a
wrong flag would stay.

Downgrade: nothing changes; a flag cleared here only names that city with its region and country.

Revision: 0009
Revises: 0008
"""

import unicodedata

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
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

FLAGGED_WITH_BARE_QUERIES = sa.text("""
    SELECT c.id, c.name,
           coalesce(array_agg(q.query) FILTER (WHERE q.query IS NOT NULL), '{}') AS queries
    FROM cities c
    LEFT JOIN LATERAL (
        SELECT resolution ->> 'query' AS query
        FROM collection_runs r, jsonb_array_elements(r.resolutions) resolution
        WHERE resolution -> 'city' ->> 'id' = c.id
          AND strpos(resolution ->> 'query', ',') = 0
    ) q ON true
    WHERE c.resolves_by_name
      AND c.id NOT LIKE 'legacy:%'
      AND NOT c.id = ANY(:predefined)
    GROUP BY c.id, c.name
""")


def _normalized(text: str) -> str:
    """Case, accents and surrounding spaces ignored (as `weather.collect.cities.normalize`)."""
    decomposed = unicodedata.normalize("NFKD", text.strip().casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def upgrade() -> None:
    connection = op.get_bind()
    rows = connection.execute(FLAGGED_WITH_BARE_QUERIES, {"predefined": list(PREDEFINED_IDS)})
    not_own_name = [
        row.id
        for row in rows
        if not any(_normalized(query) == _normalized(row.name) for query in row.queries)
    ]
    if not_own_name:
        connection.execute(
            sa.text("UPDATE cities SET resolves_by_name = false WHERE id = ANY(:ids)"),
            {"ids": not_own_name},
        )


def downgrade() -> None:
    pass
