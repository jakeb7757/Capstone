# GridForecast — CISBA Capstone Portfolio & Synthesis Prototype

**Author:** Jake Burleson ([Professional Bio](portfolio/BIO.md)) — **Program:** MS Computer Information Systems & Business Analytics (WTAMU)

## Overview

**GridForecast** is a reproducible Django synthesis prototype demonstrating a complete **SS → DM → BA → SS** workflow on authentic 2025 operational energy and weather archives:

- **Software Systems (SS):** Acquires and verifies offline source packages, orchestrates a 12-stage idempotent pipeline via `python manage.py review_demo`, enforces local-only security boundaries, and serves server-rendered dashboards, Matplotlib charts, and single-hour provenance traces.
- **Data Management (DM):** Validates, normalizes UTC/operating-clock timestamps, enforces natural keys and `CheckConstraint`s in SQLite across `30` Django models, tracks `5`-state explicit record selections, and persists `28,512` `AuthorityHour` intervals (`26,280` 2025 target + `2,232` Dec 2024 warm-up) with zero-duplication joins.
- **Business Analytics (BA):** Evaluates where, when, and under what temperature and operating-clock conditions archived **EIA-930** electricity demand forecasts (`DF`) missed actual demand (`D`) across **SWPP**, **MISO**, and **ERCO**, paired with a separate leakage-controlled August 31 OLS regression vs. 168-hour seasonal-naive baseline (`Retrospective under availability assumptions`).
- **Networking & Cybersecurity (CN):** Enforces `127.0.0.1`/`localhost`-only HTTP binding, required `DJANGO_SECRET_KEY`, input allow-lists, and SHA-256 source/database fingerprint verification in the prototype, with multi-user TLS, authentication, segmented PostgreSQL access, and continuous monitoring documented for the one-year system.

### Scope Evolution From Initial Proposal

The initial [proposal](proposal/proposal.md) outlined a prospective next-day forecasting tool focused on SPP alone. Following instructor consultation ([consultation-response.md](proposal/consultation-response.md)) and approval ([proposal-addendum-2026-11-07.md](feedback/proposal-addendum-2026-11-07.md)), the delivered prototype expanded to a full-year **2025 retrospective reliability study across SPP (SWPP), MISO, and ERCOT (ERCO)**, joining EIA-930 demand, forecasts, generation, fuel mix, and interchange with 13-station NOAA GHCNh temperature proxies and reporting honestly that the 168-hour seasonal-naive baseline outperformed fixed-fit OLS across all three authorities.

## Repository Map

| Component | Path | Purpose |
|---|---|---|
| Professional Bio | [portfolio/BIO.md](portfolio/BIO.md) | Background, technical strengths, career goals, and capstone summary |
| Skills Inventory | [portfolio/inventory/README.md](portfolio/inventory/README.md) | Evolution 0 competency matrix across all 8 CISBA courses with in-repo artifacts |
| Business Analytics | [portfolio/BA/README.md](portfolio/BA/README.md) | Evolution 1 appraisal, notebooks/dashboards, and GridForecast BA outcomes |
| Data Management | [portfolio/DM/README.md](portfolio/DM/README.md) | Evolution 2 appraisal, SQL/EER deliverables, CIDM 6355 R work, and ETL design |
| Software Systems | [portfolio/SS/README.md](portfolio/SS/README.md) | Evolution 3 appraisal, Python/Django projects, Evolve excerpts, and PR/ADR governance |
| Networking & Cybersecurity | [portfolio/CN/README.md](portfolio/CN/README.md) | Evolution 4 appraisal, Nmap/Wireshark/audits, redacted Shields Up & Nessus PDF, and CN controls |
| Approved Proposal | [proposal/proposal.md](proposal/proposal.md) | Original proposal alongside [diagram.svg](proposal/diagram.svg) and [consultation-response.md](proposal/consultation-response.md) |
| Instructor Feedback | [feedback/](feedback/) | Proposal [greenlight](feedback/proposal-addendum-2026-11-07.md) and Evolution 0–4 feedback records |
| Working Prototype | [prototype/README.md](prototype/README.md) | Installation, [requirements.txt](prototype/requirements.txt), offline [data/](prototype/data/), reports, and [Django Guide](prototype/docs/DJANGO_GUIDE.md) |
| AI Activity Log | [AI_LOG.md](AI_LOG.md) | Contemporaneous session-by-session log of AI tools, models, approvals, and verification |
| Final Deliverables | [synthesis-paper.md](deliverables/synthesis-paper.md), [slides.pptx](deliverables/slides.pptx), [video-link.md](deliverables/video-link.md) | Synthesis paper, presentation slides, and narrated demo video (`deliverables/`) |

## Quickstart

See [prototype/README.md](prototype/README.md) for Python 3.12 setup and verification steps. Once dependencies are installed and `DJANGO_SECRET_KEY` is set:

```powershell
Set-Location prototype
.\.venv\Scripts\python.exe manage.py review_demo
```

This runs offline source verification, builds `db.study.sqlite3` on cold start (`~7.5 min` measured on Windows; `~1.6s` warm verification thereafter), and serves the local interface at `http://127.0.0.1:8000/`.

## AI Use

Three AI tools assisted across this repository under student supervision, explicit ADR approval checkpoints, staged-diff inspection, automated testing (`564` tests), and code comprehension checks recorded in [AI_LOG.md](AI_LOG.md):

- **ChatGPT:** Early proposal drafting/review and initial Evolution 0–4 competency appraisal review and wording refinement.
- **Codex (GPT-6):** Phase 0 governance and ADRs (`0001`–`0021`), Phase 1 Django runtime/schema/provenance/selection/slice delivery (`ADRs 0022`–`0037`), and early Phase 2 EIA record-family slices (`ADRs 0038`–`0054`).
- **Antigravity (Gemini 4 Neon & Gemini 4 Carbon):** Phase 2 full-study EIA selection/interchange, 13-station NOAA package/proxies, and ADR-0009 quality audit (`ADRs 0055`–`0056`); Phase 3 three-authority reliability engine, dashboard, Matplotlib charts, and `/trace/` lineage (`ADR-0057`); Phase 4 availability ledger, August 31 OLS vs. 168h seasonal-naive evaluation, and `/models/` (`ADR-0058`); Phase 5 `review_demo` persistent startup (`ADR-0059`); UI layout & chart lightbox (`PR #47`); startup performance optimizations (`PR #48`); portfolio privacy cleanup, appraisal revisions, and documentation updates (`PR #49`); synthesis paper & presentation slides (`PR #50`); and repository-structure, portfolio-source, and presentation alignment (`PRs #51`–`#53`).
