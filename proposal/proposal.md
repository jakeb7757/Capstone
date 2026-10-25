# GridForecast: Regional Electricity Demand Decision Support

## 1. Pretext

A regional utility planning analyst needs to identify which upcoming hours merit additional peak-demand review. GridForecast will present a next-day demand estimate, expected peak hour, historical context, and prior forecast to support the analyst's decision.

## 2. Process Flow

![GridForecast synthesis prototype and full project](diagram.svg)

The prototype follows **SS** -> **DM** -> **BA** -> **SS**


**SS** utilizes Python to retrieve actual electricity demand and related operational records from the EIA-930 API. **DM** validates, deduplicates, and stores the records in a relational SQLite database. **BA** analyzes historical demand using moving averages and multiple linear regression to generate and evaluate forecasts. **SS** presents forecasts, historical demand, and model evaluation results through a Django interactive dashboard.
Removing any area breaks the prototype: without SS the system cannot acquire new data and the user cannot interact with the analytical system or view its results; without DM the system lacks reliable historical observations for analysis; without BA the system cannot identify expected demand patterns or provide predictive information.


The full project extends this workflow with CN through secure communication, authenticated access, and network availability monitoring.

## 3. The Synthesis Prototype

The prototype will be a Django web application using approximately 8,760 hourly electricity demand records from the Southwest Power Pool (SPP) for 2025, along with corresponding reported day-ahead forecasts from EIA-930. Python will retrieve the records from the EIA API (SS), validate and store them in SQLite (DM), and apply moving averages and multiple linear regression to analyze demand and generate forecasts (BA). Django (SS) will display historical demand, predicted demand, forecast errors, and periods of expected peak demand. The complete path runs from an EIA record, through database storage and forecasting, to a demand prediction displayed in the application.

## 4. The Full Project

A further year would expand GridForecast into a multi-user forecasting platform with PostgreSQL, incremental source snapshots, historical weather-forecast inputs, and forecast uncertainty analysis with prediction intervals. **CN** would support multi-user operation through authentication, TLS, secured connections, backups and recovery. Without CN, the system could not reliably or securely serve users across a network.

## 5. Data

| Source | Who Answers For It | What One Record Represents | How Obtained | Terms |
| ----- | ----- | ----- | ----- | ----- |
| EIA Form 930, SPP actual demand | U.S. Energy Information Administration; originating balancing-authority reports | One reported regional demand value (MW) for an hourly interval | EIA API v2; attributed committed snapshot and retrieval script | Public federal data; follow API conditions and cite EIA |
| EIA Form 930, SPP day-ahead forecast | EIA; originating balancing-authority reports | One reported forecast value for a target hourly interval | Same API; kept in a separate record type | Same source attribution; historical issue time unverified |

**Relevance:** Actual demand supports peak review; published forecasts provide a second operational record type. **Accountability:** EIA identifies the source and definitions; the README will log retrieval, terms and transformations.
**Availability:** A committed snapshot and retrieval script support reproduction.
**Quality:** Thousands of observations across two metrics include gaps, possible revisions/duplicates, time-zone issues, and flatlines. These are aggregate operational records, not customer transactions; I seek approval that they satisfy transactional variety.

## 6. Tools and Platform

Python 3.12, Django, SQLite, Pandas, NumPy, Requests, scikit-learn, Matplotlib, and pytest. The local app runs on Windows, macOS, and Linux; `prototype/requirements.txt` pins dependencies and `prototype/README.md` documents reproduction. I request approval for Django, SQLite, and the listed libraries.

## 7. Risks and The First Milestone

The greatest risk is integrating data acquisition, database management, and Django within the limited development period. If development takes longer than expected, I will simplify the interface while preserving the SS, DM, and BA workflow.

**First milestone:** Implement the EIA-930 ingestion pipeline and SQLite database. Completion will be demonstrated by a working Python command that retrieves, validates, and stores demand records, with results documented in `prototype/reports/ingestion_summary.md`.

## 8. Evidence

- [**CIDM 6308 Red River Analysis**](../BA/work/Red_River_Data.xlsx), [**CIDM 6312 Attrition Report**](../BA/work/AttritionReportNotebook.ipynb), and [**Business Analytics evolution**](../BA/evolution.md): Pandas, moving averages, seasonal decomposition, multiple regression, and visualization.
- [**CIDM 6350 Final Project**](../DM/work/Project%20Deliverable%203.pdf) and [**Data Management evolution**](../DM/evolution.md): SQL/Schema design.
- [**CIDM 6325 Project (Evolve)**](https://github.com/jakeb7757/evolve) and [**Software Systems evolution**](../SS/evolution.md): AI-assisted Django development.

This project will address my identified weakness in independently selecting and applying statistical modeling techniques to a real-world problem.

## 9. AI Use

I will use ChatGPT to assist with project planning, design review, and debugging, and Codex to implement the Django application. I will review generated code, verify analytical results, and document AI contributions through GitHub commits and project documentation.