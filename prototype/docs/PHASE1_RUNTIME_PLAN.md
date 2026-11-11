# Phase 1 — Proposed first runtime task

**Status:** Proposed task plan for developer review. Phase 0 approval/commit authorization does not authorize implementation of this task.

## Objective

Establish a clean Python 3.12/Django/SQLite runtime under prototype/ so the next small tasks can implement the approved authentic vertical slice. Do not ingest data, fit models, build dashboard pages, or introduce multi-user services in this task.

## Governing decisions

Use the [Phase 0 decision index](decisions/pr-phase0-design/README.md), particularly ADRs 0001, 0002, 0013, 0014, 0018 and 0020. The first real slice follows ADR-0016; final full-study distribution/startup follow ADRs 0017/0021.

Before installation, propose exact compatible dependency pins and show the evidence supporting Python 3.12 compatibility. Approved ADR-0013's stack is not approval of unspecified version numbers. If version selection introduces a substantive dependency choice beyond that decision, document it in the next globally numbered Proposed ADR and obtain approval first.

## Proposed files

| Files under prototype/ unless stated | Purpose |
|---|---|
| requirements.txt | Reviewed compatible pins for the approved Python stack; no unrequested framework/service |
| manage.py; config/__init__.py, settings.py, urls.py, asgi.py, wsgi.py | Minimal local Django entry points and configuration |
| gridforecast/__init__.py, apps.py | Single application registration; data models come in later approved tasks |
| .env.example | Nonsecret configuration examples; no actual key/password |
| README.md | Exact Python/environment/dependency/check/migration/run instructions and current limitations |
| docs/DJANGO_GUIDE.md | Explanations grounded in the actual runtime files and request/management-command paths |
| Root .gitignore and AI_LOG.md | Explicitly ignore generated environments, local DB/secrets/caches as needed; log actual work/verification |

Keep settings explainable. Review any default Django contrib apps and migrations rather than adding deferred account/admin capability without a task need. Do not add speculative schema or copied audit code.

## Acceptance and reproducible verification

After the developer approves the file plan and exact pins:

1. Create a clean Python 3.12 environment and install the reviewed requirements using the documented cross-platform instructions.
2. From prototype/, run `python --version`, `python -m pip check`, `python manage.py check`, and `python manage.py migrate --noinput`. Record exact commands, OS/interpreter/versions and actual results.
3. Start the local server with `python manage.py runserver 127.0.0.1:8000`; verify it starts cleanly and stop it. A working analytics page is a later slice acceptance criterion, not a claim for this runtime task.
4. Review configuration and staged scope for secrets, unsafe host/exposure settings, generated data and accidental dependencies. No application/data/model tests are claimed until those components exist.
5. Have the developer explain the entry points/settings/URLs and attempt a small change/debugging exercise; log the attempt before providing answers.

**Risks:** dependency compatibility, Windows timezone support, unwanted default Django components, and confusing runtime scaffolding with a completed synthesis prototype.

**Rejected alternatives:** building ingestion/models/UI at once; copying the external audit into Django; selecting unpinned latest packages; adding a separate frontend/database service.

## Next tasks after runtime acceptance

Implement the first-tier provenance/demand/DF models/importer, weather/QC path, and persisted error-to-browser slice as separate approved file plans. Expand to the full available 2025 scope and persistent final startup later. All known coverage and archival-vintage caveats remain visible.

[Implementation roadmap](IMPLEMENTATION_PLAN.md) · [Approved design](PHASE0_DESIGN.md) · [AI activity log](../../AI_LOG.md)
