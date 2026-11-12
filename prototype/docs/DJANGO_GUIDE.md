# GridForecast Django guide

This guide describes the current runtime code. There are no models, migrations, queries, views, or templates yet. It does not certify student understanding; explanations and practical attempts are logged separately in [AI_LOG.md](../../AI_LOG.md).

## Management entry point and settings

From `prototype/`, running `python manage.py check` starts [manage.py](../manage.py). Its `main()` sets `DJANGO_SETTINGS_MODULE` to `config.settings` unless the process has already set it, then passes command-line arguments to Django's `execute_from_command_line`. Django loads [config/settings.py](../config/settings.py) and registers the installed application before running the selected command. `check`, `migrate`, and `runserver` are Django commands; GridForecast adds no custom commands yet.

`BASE_DIR` is the `prototype/` directory calculated from the settings file's location. SQLite uses `BASE_DIR / "db.sqlite3"`, so its path is independent of the caller's working directory. The database is a generated local artifact, excluded by the root [.gitignore](../../.gitignore), under [ADR-0002](decisions/pr-phase0-design/0002-sqlite-database.md).

`SECRET_KEY` comes from the process environment. An absent or whitespace-only `DJANGO_SECRET_KEY` raises `ImproperlyConfigured` with setup instructions. `.env.example` documents configuration; there is no file loader. `DJANGO_DEBUG` enables DEBUG only when its value is exactly `1`; omission defaults to false. Hosts are limited to `127.0.0.1` and `localhost`. These settings implement [ADR-0014](decisions/pr-phase0-design/0014-local-security.md), not production hosting.

`USE_TZ=True` enables Django's aware-datetime handling, and `TIME_ZONE="UTC"` sets its default timezone. These settings do not implement the authority-specific source conversion/operating-day rules in ADR-0007; those require later ingestion and analysis code with tests.

## One application, no schema yet

`INSTALLED_APPS` contains only `gridforecast.apps.GridforecastConfig`, defined in [gridforecast/apps.py](../gridforecast/apps.py). Its `name` identifies the Python application package; `default_auto_field` declares the default primary-key type for future models. It does not create a table itself. The project-level `DEFAULT_AUTO_FIELD` states the same convention for Django.

There are no model or migration files, and no installed Django admin/auth/contenttypes/session/message/staticfiles applications. Therefore `migrate --noinput` correctly has no migrations to apply. It can open/create the local SQLite file without creating a GridForecast schema. A successful command is runtime plumbing evidence, not data-integrity evidence. Later models and their reviewed migrations will add actual tables and constraints.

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

The approved later request path is URL → validated view → selector → ORM/persisted result → template. Imports and model fitting belong in management commands/services outside requests ([ADR-0001](decisions/pr-phase0-design/0001-django-framework.md)). A source-to-screen trace awaits those later components; it cannot be demonstrated with an empty runtime.

## Verification and student review

Follow [README.md](../README.md) for environment/configuration commands. Run `python --version`, `python -m pip check`, `python manage.py check`, and `python manage.py migrate --noinput`, then start/stop the documented server. Actual agent checks are recorded in [the runtime plan](PHASE1_RUNTIME_PLAN.md); student reruns/attempts are recorded separately in AI_LOG.md. No application test suite exists yet.

The runtime review asks the student to explain entry points, environment settings, app registration/migrations, and empty URL behavior, then attempt a practical change or debugging task. Answers are not supplied before that attempt, and passing agent checks or reading this guide does not count as demonstrated understanding.
