"""Allows running the pipeline with `python -m weather_pipeline`."""

import sys

from weather_pipeline.cli import main

sys.exit(main())
