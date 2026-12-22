from pathlib import Path

from weather.api.openapi import render_openapi

COMMITTED_SPEC = Path(__file__).parents[1] / "openapi.json"


def test_the_committed_openapi_document_is_up_to_date():
    """The web app generates its types from this file. Regenerate it with `pnpm openapi`."""
    assert COMMITTED_SPEC.read_text(encoding="utf-8") == render_openapi()
