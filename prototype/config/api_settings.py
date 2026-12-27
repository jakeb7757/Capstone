"""Local runtime settings for API-ingested downstream windows (ADR-0066)."""

from .settings import *  # noqa: F403
from .settings import BASE_DIR, DATABASES as LOCAL_DATABASES


DATABASES = {"default": {**LOCAL_DATABASES["default"], "NAME": BASE_DIR / "db.api.sqlite3"}}
GRIDFORECAST_DASHBOARD_MODE = "study"
GRIDFORECAST_WINDOW_MODE = "dynamic"
