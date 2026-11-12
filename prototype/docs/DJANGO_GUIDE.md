# GridForecast Django guide

This guide describes the current runtime and authority/hour models. Observation models, importers, analytical results, views and templates remain later work. It does not certify student understanding; explanations and practical attempts are logged separately in [AI_LOG.md](../../AI_LOG.md).

## Management entry point and settings

From `prototype/`, running `python manage.py check` starts [manage.py](../manage.py). Its `main()` sets `DJANGO_SETTINGS_MODULE` to `config.settings` unless the process has already set it, then passes command-line arguments to Django's `execute_from_command_line`. Django loads [config/settings.py](../config/settings.py) and registers the installed application before running the selected command. `check`, `migrate`, and `runserver` are Django commands; GridForecast adds no custom commands yet.

`BASE_DIR` is the `prototype/` directory calculated from the settings file's location. SQLite uses `BASE_DIR / "db.sqlite3"`, so its path is independent of the caller's working directory. The database is a generated local artifact, excluded by the root [.gitignore](../../.gitignore), under [ADR-0002](decisions/pr-phase0-design/0002-sqlite-database.md).

`SECRET_KEY` comes from the process environment. An absent or whitespace-only `DJANGO_SECRET_KEY` raises `ImproperlyConfigured` with setup instructions. `.env.example` documents configuration; there is no file loader. `DJANGO_DEBUG` enables DEBUG only when its value is exactly `1`; omission defaults to false. Hosts are limited to `127.0.0.1` and `localhost`. These settings implement [ADR-0014](decisions/pr-phase0-design/0014-local-security.md), not production hosting.

`USE_TZ=True` enables Django's aware-datetime handling, and `TIME_ZONE="UTC"` sets its default timezone. Authority models now expose the operating-clock mappings in ADR-0007. Source-specific EIA hour-ending conversion, raw-label retention and analytical daily grouping remain later ingestion/analysis work; the model does not subtract an hour from a supplied instant.

## One application and two models

`INSTALLED_APPS` contains only `gridforecast.apps.GridforecastConfig`, defined in [gridforecast/apps.py](../gridforecast/apps.py). Its `name` identifies the application package; `default_auto_field` declares BigAutoField surrogate keys. The project-level `DEFAULT_AUTO_FIELD` states the same convention. App registration does not create tables.

[models/__init__.py](../gridforecast/models/__init__.py) exports Authority and AuthorityHour from [models/authorities.py](../gridforecast/models/authorities.py). Django imports this package when registering the app; explicit exports make both classes discoverable. This follows Django's [model-package guidance](https://docs.djangoproject.com/en/5.2/topics/db/models/#organizing-models-in-a-package) and the approved module organization.

Authority stores a unique code, display name and operating_clock. Its choices expose the three study authorities and two clock conventions; its clean() method gives a field-specific error for a mismatched clock. The database `authority_code_clock_valid` check permits only SWPP/ERCO with America/Chicago and MISO with UTC-05:00, including when model validation is bypassed. The operating_timezone property returns a ZoneInfo for Central or a standard-library fixed offset for MISO. Fixed EST remains UTC-05 in summer; America/New_York would impose the wrong DST rule.

AuthorityHour stores an authority foreign key and an interval_start_utc. The `authority_hour_unique_utc` constraint permits one row per authority/instant, independently of demand or forecast availability. Two authorities may share a UTC timestamp; the repeated Central 01:00 hours in November remain two UTC instants. The foreign key uses PROTECT so Django rejects deletion of an authority with dependent hours. No observation value or completeness flag is inferred from a spine row.

### Validation and persistence

For a model instance, full_clean() performs field validation, custom clean(), uniqueness and constraint checks. AuthorityHour.clean() rejects naive timestamps and UTC instants with nonzero minute/second/microsecond components. An aware offset representation of a whole UTC hour is valid; Django's existing SQLite backend persists it in UTC and returns an aware UTC datetime on refresh.

Neither save() nor bulk_create() automatically calls full_clean(). This is Django's documented [validation boundary](https://docs.djangoproject.com/en/5.2/ref/models/instances/#validating-objects), and this task does not override save. Therefore a direct write can persist an off-hour instant even though full_clean() rejects it. The tests demonstrate this limitation explicitly. Later import code must normalize and validate before writing. Database uniqueness/clock constraints still apply to direct writes; ordinary model validation does not replace them or eliminate concurrent-write conflicts.

### Migration and read-only ORM query

[0001_initial.py](../gridforecast/migrations/0001_initial.py) is generated from these model definitions. `makemigrations` writes the schema-change description; `sqlmigrate gridforecast 0001` displays its SQLite SQL; `migrate` applies pending operations and records migration state. It creates two application tables and their constraints/indexes, with no data migration or automatic source acquisition. The ordinary database has no authorities/hours after fresh migration. Later launches reuse it; tests use a separate test database.

This read-only example filters by the authority relation and half-open UTC bounds. With the current empty ordinary database it returns no records:

```python
from datetime import UTC, datetime
from gridforecast.models import AuthorityHour

hours = AuthorityHour.objects.filter(
    authority__code="SWPP",
    interval_start_utc__gte=datetime(2025, 7, 7, tzinfo=UTC),
    interval_start_utc__lt=datetime(2025, 7, 14, tzinfo=UTC),
).order_by("interval_start_utc")
```

The independent target-window count must eventually be 168 for this development slice. A query count of expected hours is not observed-demand coverage; the final three-authority target-year spine is 26,280 expected intervals, with warm-up/boundary rows counted separately. No demand, forecast, provenance, weather or analysis tables exist yet.

## HTTP request path

`runserver 127.0.0.1:8000` starts Django's local development server. [config/wsgi.py](../config/wsgi.py) exposes Django's WSGI callable; [config/asgi.py](../config/asgi.py) exposes the ASGI callable. Both select `config.settings`. They are standard server interfaces; this task adds no hosting service.

For an incoming request, Django runs the configured middleware and resolves the path against `ROOT_URLCONF`, which names [config/urls.py](../config/urls.py). Its `urlpatterns` is empty. No path matches `/`, so Django returns 404; no GridForecast view or database query runs. With DEBUG disabled it is a generic error page; explicit local DEBUG changes diagnostic detail, not the absence of a route.

Middleware in settings order:

1. `SecurityMiddleware` applies Django's configured HTTP security behavior.
2. `CommonMiddleware` performs common request/URL handling, including host access checked against `ALLOWED_HOSTS`.
3. `CsrfViewMiddleware` retains Django's CSRF protection for future applicable views.
4. `XFrameOptionsMiddleware` adds Django's framing protection to responses.

There is no session/auth/message middleware because those applications are absent. Allowed hostnames and the server's bind address serve different purposes: settings validate the HTTP Host header, while `127.0.0.1:8000` binds the listening server to loopback. Neither implies production security.

## Future templates and complete slice

`TEMPLATES` uses DjangoTemplates with `APP_DIRS=True` for future templates inside installed apps. The request context processor is retained; auth/message processors are omitted. Django's default template autoescaping remains enabled, but no template has been created or rendered in this task.

The approved later request path is URL → validated view → selector → ORM/persisted result → template. Imports and model fitting belong in management commands/services outside requests ([ADR-0001](decisions/pr-phase0-design/0001-django-framework.md)). A source-to-screen trace awaits the real data/import/analysis/page components; these two identity tables cannot demonstrate it alone.

## Verification and student review

Follow [README.md](../README.md) for environment/configuration commands. Task A verification includes `python -m pip check`, `python manage.py check`, `python manage.py migrate --noinput`, `python manage.py makemigrations --check --dry-run` and `python manage.py test gridforecast.tests.test_authority_spine --verbosity 2`. The [15 synthetic database tests](../gridforecast/tests/test_authority_spine.py) exercise keys, equivalent instants, clock constraints, validation boundaries, Central DST, MISO fixed EST, target bounds and protected relationships. They do not validate official source data or the complete Phase 1 slice.

Prior runtime outcomes remain in [the runtime plan](PHASE1_RUNTIME_PLAN.md). Task A's actual macOS commands/results are in [its plan](PHASE1_ELECTRICITY_SCHEMA_PLAN.md) and AI_LOG.md. Scoped student answers, a test-only changed-fixture failure, the restored 15-test passing rerun, full-diff review and explicit commit authorization of the supplied staged package are recorded separately. Passing agent checks or reading this guide does not count as demonstrated understanding.
