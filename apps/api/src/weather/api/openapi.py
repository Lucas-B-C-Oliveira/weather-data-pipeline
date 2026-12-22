"""Print the OpenAPI document, so the web app can generate its types without a running server.

Usage: `python -m weather.api.openapi > openapi.json`
"""

import json

from weather.api.app import create_app


def render_openapi() -> str:
    return json.dumps(create_app().openapi(), indent=2, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    print(render_openapi(), end="")
