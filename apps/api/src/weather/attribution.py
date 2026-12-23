"""Credit for the data, as its licence requires.

Open-Meteo's data is CC BY 4.0: "You must give appropriate credit, provide a link to the licence,
and indicate if changes were made" (open-meteo.com/en/licence). Its geocoding is "based on
GeoNames" (open-meteo.com/en/docs/geocoding-api), also CC BY 4.0 (geonames.org). This project
converts the values (°F, mph) and ranks the cities: those are the changes. For the UK and
Ireland, Open-Meteo's default models are the UK Met Office's (open-meteo.com/en/docs, "best
match"), whose data is "provided under the CC BY-SA 4.0 licence" (open-meteo.com/en/docs/
ukmo-api), while Open-Meteo's terms call all API data CC BY 4.0: both are credited.
"""

LICENCE_URL = "https://creativecommons.org/licenses/by/4.0/"
UKMO_LICENCE_URL = "https://creativecommons.org/licenses/by-sa/4.0/"
OPEN_METEO_URL = "https://open-meteo.com/"
GEONAMES_URL = "https://www.geonames.org/"

# One line, for the script's output and the OpenAPI description.
DATA_CREDIT = (
    f"Weather data by Open-Meteo.com ({OPEN_METEO_URL}), locations from GeoNames "
    f"({GEONAMES_URL}), both CC BY 4.0 ({LICENCE_URL}); for the UK and Ireland, UK Met Office "
    f"models, CC BY-SA 4.0 ({UKMO_LICENCE_URL}). Changed here: units converted, cities ranked."
)

# Under every chart: an image cannot link, so the licence's address is written out.
CHART_CREDIT = (
    "Weather data: Open-Meteo.com · Locations: GeoNames · CC BY 4.0 "
    "(creativecommons.org/licenses/by/4.0) · units converted, cities ranked\n"
    "UK and Ireland: UK Met Office models, CC BY-SA 4.0 (creativecommons.org/licenses/by-sa/4.0)"
)

# On every answer that carries the data (JSON, CSV, charts): web links (RFC 8288) with the
# registered relations `license` (RFC 4946) and `via`, the source (RFC 4287), so a file
# downloaded from the API says where its data come from without a row added to it.
LINK_HEADER = ", ".join(
    (
        f'<{LICENCE_URL}>; rel="license"',
        f'<{UKMO_LICENCE_URL}>; rel="license"; title="UK Met Office models (UK and Ireland)"',
        f'<{OPEN_METEO_URL}>; rel="via"; title="Weather data by Open-Meteo.com"',
        f'<{GEONAMES_URL}>; rel="via"; title="Locations from GeoNames"',
    )
)
