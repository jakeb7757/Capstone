# Assessing My Competency in Software Systems

## Overall Assessment

Through my coursework in Software Systems and my capstone build, I have gained practical experience moving from basic Python and web fundamentals to structured, tested Django web applications. CIDM 6303 introduced Python, object-oriented programming, Pandas, and introductory Django development. CIDM 6325 expanded on that through the Evolve project—using Django, Architecture Decision Records (ADRs), containerization, Google Cloud Run deployment, and AI-assisted development—and **GridForecast** brought those practices together in a governed `SS -> DM -> BA -> SS` prototype.

## Areas of Strength

### Building Data-Driven Applications

One of my stronger areas in Software Systems is building Django applications that organize real data and surface analytical outputs to users. In CIDM 6303, I connected Pandas data manipulation and Django ORM models, views, and templates. In CIDM 6325, [Evolve](work/evolve/README.md) required structuring a multi-feature Django application backed by PostgreSQL/SQLite, management commands, and responsive templates. In GridForecast, I applied those patterns to build a clean separation between ingestion/analytics management commands and read-only HTTP views.

### Version Control, Deployment, and Governed Workflows

I am comfortable using GitHub for branching, staged-diff inspection, and pull requests, and I gained cloud deployment experience in CIDM 6325 using Docker and Google Cloud Run ([Cloud Run Deployment Docs](work/evolve/docs/fueleconomy-cloud-run.md), [Dockerfile](work/evolve/Dockerfile), [cloudbuild.yaml](work/evolve/cloudbuild.yaml)). While the Evolve repository itself did not use pull requests, I later practiced a full feature-branch, staged-diff review, and pull-request workflow across 48 merged pull requests in this GridForecast repository.

## Areas of Weakness

### Independent Programming

Independent programming without AI coding tools remains a relative weakness. I understand Python fundamentals and how GridForecast's Django components (`manage.py`, settings, models, views, selectors, templates, and management commands) work together, and I can read, review, trace, and modify them; however, writing a large Django application from scratch without AI assistance would still require referencing documentation and course examples.

### Software Architecture

Software architecture is another area where I continue to rely on structured review. CIDM 6325 introduced system design principles and Architecture Decision Records, and GridForecast required `59` formal ADRs (`0001`–`0059`). Evaluating architectural tradeoffs independently before drafting an ADR is stronger now than at the start of the term, though still less automatic than SQL or dashboard design.

## Knowledge I Still Need to Develop

Before the capstone, most of my coursework involved small single-purpose applications with pre-defined scope. Planning an end-to-end system—deciding what belongs in an initial vertical slice, balancing query performance against strict verification (`PreparationState`), and maintaining automated test coverage as the codebase grows—is an area where the capstone gave me essential practice that I still want to deepen independently.

## Evidence of My Software Systems Competencies

- [Project 1](work/Project1/) demonstrates early static web development fundamentals using HTML and CSS (`index.html`, `comfort.html`, `power.html`, `style.css`).
- [Project 2 Notebook](work/Project_2_Jake_Burleson.ipynb) demonstrates early Python programming and Pandas data manipulation.
- [Project 3A — Object-Oriented Programming](work/6303-project-3a-oop-classes-jakeb7757/) demonstrates Python classes, attributes, and methods.
- [Project 3B — Django](work/6303-project-3b-django-jakeb7757/) demonstrates building a basic Django web application with models, views, and templates. *(Note: the coursework `db.sqlite3` file was removed from this repository per Evolution 3 feedback because it contained an admin email and password hash.)*
- [Evolve Project Excerpts](work/evolve/) (`README.md`, `evolve/settings/`, `evolve_site/`, `Dockerfile`, `cloudbuild.yaml`, `docs/`) demonstrates multi-app Django architecture, environment-based secret/API-key configuration, and Google Cloud Run / Cloud Build deployment in CIDM 6325.
- **Capstone Prototype & Pull Request History ([GridForecast Prototype](../../prototype/README.md), [Django Guide](../../prototype/docs/DJANGO_GUIDE.md), [ADR Index](../../prototype/docs/decisions/README.md)):** Demonstrates GitHub Pull Request workflows (48 merged PRs on `main`), 59 Architecture Decision Records, 564 automated tests, server-rendered reliability/modeling dashboards (`/` with Matplotlib charts, `/trace/`, `/models/`), and persistent `review_demo` startup (`451.1s` cold / `1.6s` warm).

## Integrating Software Systems with the CISBA Curriculum

Software Systems connects directly to Data Management, Business Analytics, and Networking/Cybersecurity. A concrete cross-area mechanism appears in my CIDM 6303 Django sample ([pyshop/settings.py](work/6303-project-3b-django-jakeb7757/pyshop/settings.py)): instead of hardcoding `SECRET_KEY` in tracked settings, it reads `SECRET_KEY = key.SECURITY_KEY` from a `.gitignore`-excluded `key.py` module—a Systems Development configuration choice that enforces a Cybersecurity credential boundary.

Both [Evolve](work/evolve/evolve/settings/base.py) (`os.environ.get('SECRET_KEY')`, `.env.example`, and `production.py` SSL/CSRF/host hardening) and **GridForecast** ([settings.py](../../prototype/config/settings.py)) build on that same integration pattern:

- **SS ↔ CN:** GridForecast refuses to boot without a non-blank `DJANGO_SECRET_KEY` environment variable, restricts `ALLOWED_HOSTS` and `review_demo --addrport` strictly to `127.0.0.1`/`localhost`, uses `@require_safe` read-only HTTP views, and verifies offline SHA-256 package/database fingerprints before serving.
- **SS ↔ DM & BA:** Management commands drive the 12-stage SQLite pipeline (`SS -> DM -> BA`), while Django selectors and views (`selectors.py`, `views.py`, `charts.py`) present verified reliability and regression results without ever writing or mutating data on HTTP requests.

## Sources Consulted

- Official documentation for Python 3.12, Django 5.x (models, migrations, views, templates, management commands, testing), and Google Cloud Run / Cloud Build.
- Course materials and guided Django tutorial exercises from **CIDM 6303** (Technical Foundations of CIS, including the guided app exercises in [videos/](work/6303-project-3b-django-jakeb7757/videos/)) and **CIDM 6325** (E-Commerce and Web Development). *(Specific textbook titles are omitted here and can be added if needed.)*

## Connection to My Prior Experience

At T-Mobile, I experienced internal applications and dashboards primarily as an end user. My coursework and capstone helped me understand the full engineering stack behind those interfaces—how settings, routing, database schemas, background commands, automated tests, and security controls work together to deliver reliable information to users.

## Where I Stand Now (Capstone Update)

GridForecast directly tested my ability to govern AI-assisted software engineering rather than letting code outpace comprehension. Every substantive change went through a written ADR, small feature-branch diffs, staged-diff inspection, automated tests (`564` tests), and interactive comprehension checks recorded in [AI_LOG.md](../../AI_LOG.md). Optimizing `review_demo` startup (PR #48) and compacting the analyst UI with a dependency-free chart lightbox (PR #47) also reinforced practical Django performance and maintainability skills.

## Courses Represented

- CIDM 6303 — Technical Foundations of CIS
- CIDM 6325 — E-Commerce and Web Development

## AI Use

- **ChatGPT:** Used during Evolution 3 to review alignment with assignment requirements and refine wording and formatting of competency descriptions.
- **Codex (GPT-6) & Antigravity (Gemini 4 Neon):** Assisted with implementing GridForecast's Django prototype, test suite, UI layout, startup optimization, and [DJANGO_GUIDE.md](../../prototype/docs/DJANGO_GUIDE.md) under developer-supervised ADRs and staged-diff review, and revising this appraisal to address Evolution 3 feedback.
