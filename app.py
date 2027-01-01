"""Vercel FastAPI entrypoint. Never fall back to local workers or developer secrets."""

import os
import sys
from pathlib import Path

# Vercel can install just the project dependencies without building the local wheel.
sys.path.insert(0, str(Path(__file__).resolve().parent / "packages"))

from inferencegrid.config import Settings

from apps.api.factory import create_app

if os.getenv("IG_ENV") != "production" or os.getenv("IG_EXECUTION_BACKEND") != "serverless":
    raise RuntimeError("Configure production serverless settings before deployment")

app = create_app(Settings())
