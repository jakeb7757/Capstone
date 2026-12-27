"""Use the local Django settings with an independent full-study SQLite file."""

from .settings import *  # noqa: F403
from .settings import BASE_DIR, DATABASES as LOCAL_DATABASES


DATABASES = {"default": {**LOCAL_DATABASES["default"], "NAME": BASE_DIR / "db.study.sqlite3"}}
GRIDFORECAST_DASHBOARD_MODE = "study"
GRIDFORECAST_WINDOW_MODE = "study_2025"
