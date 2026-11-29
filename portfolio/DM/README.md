# Assessing My Competency in Data Management

## Overall Assessment

Through my coursework in this program, I have become much more comfortable working with relational databases, SQL, and structured data pipelines. I am most confident once the structure of the data is clear and I can implement tables, constraints, and queries, while formal upfront normalization and designing complex ER/EER diagrams from scratch remain areas where I still rely on structured guidance and careful review.

## Areas of Strength

### Relational Database Creation and SQL

SQL is the area of Data Management where I feel most confident. I have used SQL across coursework and personal projects—creating tables, defining primary and foreign keys, inserting and updating records, and writing multi-table queries. In CIDM 6350, I translated schema definitions into working MySQL DDL and DML scripts, and in GridForecast I extended that foundation to a 30-model SQLite database backed by Django ORM migrations and database-level `CheckConstraint`s.

### Relational Schemas and Data Relationships

I feel comfortable tracing how entities relate through primary and foreign keys and ensuring that analytical joins preserve cardinality. Working with relational databases trained me to think about how separate record families relate instead of treating every CSV or table as an isolated file.

## Areas of Weakness

### Normalization

Normalization remains an area where I have less confidence. I understand the purpose of normal forms and eliminating update anomalies, but without regular practice I still need to review formal normalization rules before restructuring a complex, unnormalized dataset from scratch.

### ER and EER Modeling

Creating ER and EER diagrams independently from scratch is also a weaker area. In [Project Deliverable 3](work/Project%20Deliverable%203.pdf), the EER diagram featuring disjoint `QUALITY_INSPECTOR` and `MACHINE_OPERATOR` subtypes under `EMPLOYEE` was produced with **class guidance** rather than drawn unassisted from a blank page. Once a diagram or relational contract is established, I am much more confident implementing the tables, constraints, and queries.

## Knowledge I Still Need to Develop

Before the capstone, most of my database coursework started after a clean dataset or schema was already prepared, leaving me less experienced with end-to-end ETL pipelines and operational data quality checks. In **CIDM 6355 (Data Mining Methods)**, I also gained guided exposure to data preparation, normalization, decision trees (`rpart`), logistic regression (`glm`), Naive Bayes (`e1071`), correlation analysis, k-means and hierarchical clustering, association rule mining (`arules`), and text mining (`tm`) in R and RapidMiner AI Studio ([CIDM 6355 R Coursework](work/cidm6355/)). Independently designing large-scale data pipelines and selecting data-mining techniques without lab templates remain skills I continue to build.

## Evidence of My Data Management Competencies

- [Homework 4](work/Homework%204.pdf) demonstrates single-table SQL filtering, aggregation, and retrieval.
- [Homework 5](work/Homework%205.pdf) demonstrates querying across three and four related tables using joins, `LEFT JOIN`, and `GROUP BY`.
- [Project Deliverable 3](work/Project%20Deliverable%203.pdf) demonstrates moving from a manufacturing quality business problem through a class-guided EER diagram and relational schema to MySQL `CREATE TABLE` DDL, `INSERT` DML, and multi-table audit queries.
- [CIDM 6355 R Coursework](work/cidm6355/) demonstrates guided data preparation, scaling/normalization (`Exam2.R`, `Lab9.R`), and data-mining workflows in R across labs and exams.
- **Capstone Data Layer ([GridForecast Models](../../prototype/gridforecast/models/__init__.py), [EIA Study Importer](../../prototype/gridforecast/ingestion/eia_study_demand.py), [NOAA Study Importer](../../prototype/gridforecast/ingestion/noaa_study_import.py), [Ingestion Summary](../../prototype/reports/ingestion_summary.md)):** Demonstrates full-year ingestion, timestamp normalization, 5-state explicit selection ledgers, zero-duplication joins, and cryptographic provenance tracking.

## Integrating Data Management with the CISBA Curriculum

Data Management provides the structural foundation that the other three areas depend on. In [Project Deliverable 3](work/Project%20Deliverable%203.pdf) (Section 1), I noted that with a centralized relational database, *"calibration compliance can be enforced automatically"*—meaning the database itself enforces business and integrity rules that application code would otherwise have to check inconsistently.

In **GridForecast**, that principle connects Data Management directly to Systems Development, Business Analytics, and Cybersecurity:

- **Database & Ingestion Enforcement (DM → BA):** Raw EIA-930 and NOAA GHCNh files are checked for byte hashes, natural keys, UTC interval alignment, and join multiplicity before reaching analytical tables. Separate `SelectionDecision` and `WeatherSelectionDecision` ledgers, `CheckConstraint`s (such as migration `0017` ERCO 4-primary/minimum-3 rules), and immutable `PreparationState` records prevent silent interpolation or duplicate demand rows from corrupting Business Analytics metrics.
- **Application Separation (DM ↔ SS):** Django ORM models and migrations manage persistent SQLite storage (`db.study.sqlite3`) while keeping ingestion and validation inside management commands rather than HTTP views.
- **Integrity Protection (DM ↔ CN):** Source-byte SHA-256 digests and read-only verification ensure tampered or incomplete source states stop cleanly rather than silently overwriting database lineage.

## Sources Consulted

- **CIDM 6350 — Database System Design:** Instructor-assigned database system readings, ER/EER modeling guides, and SQL lab materials (West Texas A&M University, <https://www.wtamu.edu/>).
- **CIDM 6355 — Data Mining Methods:** Matthew A. North, *Data Mining for the Masses* (Global Text Project / Open Textbook Library, <https://open.umn.edu/opentextbooks/textbooks/data-mining-for-the-masses>); Gordon S. Linoff & Michael J. A. Berry, *Data Mining Techniques: For Marketing, Sales, and Customer Relationship Management* (Wiley, <https://www.wiley.com/>); DataCamp courses: *Supervised Learning in R: Classification*, *Support Vector Machines in R*, *Responsible AI Practices*, and *Explainable AI Concepts* (DataCamp, <https://www.datacamp.com/>).
- **Official Documentation:** Oracle Corporation, *MySQL Reference Manual* (<https://dev.mysql.com/doc/>); D. Richard Hipp & SQLite Consortium, *SQLite Documentation* (<https://www.sqlite.org/docs.html>); Django Software Foundation, *Django Models, Migrations, and Constraints Documentation* (<https://docs.djangoproject.com/en/5.2/topics/db/>); Comprehensive R Archive Network (CRAN) package authors, *R Package Documentation (`rpart`, `e1071`, `dplyr`, `clusterSim`, `arules`, `tm`)* (<https://cran.r-project.org/web/packages/>); and Altair Engineering, *RapidMiner AI Studio Documentation* (<https://docs.rapidminer.com/>).

## Connection to My Prior Experience

At T-Mobile, I regularly used reports and Power BI dashboards built on business data without visibility into the database engineering underneath. My coursework and capstone showed me everything required before data reaches a screen: schema design, key constraints, timestamp conventions, and quality auditing.

## Where I Stand Now (Capstone Update)

Building GridForecast closed much of the ETL gap I identified in Evolution 2. Managing the full 2025 study (`28,512` `AuthorityHour` rows, `543,685` EIA selections, `184,807` NOAA temperature rows across `13` stations, and `26,280` target `AnalysisHour` rows) taught me how to enforce provenance (`SourceArtifact`, `SourceRetrieval`, `SourceRecord`), handle structural absences without fabricating zeros, and verify idempotent database state via `PreparationState` fingerprints (`451.1s` cold build, `1.6s` warm verification).

## Courses Represented

- CIDM 6350 — Database System Design
- CIDM 6355 — Data Mining Methods

## AI Use

- **ChatGPT:** Used during Evolution 2 to review alignment with assignment requirements and refine wording and formatting of competency descriptions.
- **Codex (GPT-6) & Antigravity (Gemini 4 Neon & Gemini 4 Carbon):** Assisted with implementing GridForecast's 30-model Django schema, migrations, EIA/NOAA importers, selection verifiers, and ADR-0009 quality audit under developer-approved ADRs (`0002`, `0005`–`0009`, `0050`–`0056`), and revising this appraisal to address Evolution 2 feedback and link verified in-repo work.
