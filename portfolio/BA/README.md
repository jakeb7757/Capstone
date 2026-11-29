# Assessing My Competency in Data Analytics

## Overall Assessment

Through my coursework in this program, I have found Data Analytics to be my strongest discipline, as well as the career path I am most interested in pursuing as a Data Analyst or Data Scientist. Data Analytics also stands out as the discipline I have worked on most outside of coursework, as I constantly come upon questions I want to answer in my daily life. Of the competencies I have developed, I feel most confident in data preparation, querying, visualization, and communicating findings with others.

## Areas of Strength

### Data Preparation and Querying

In both my coursework and personal projects, I have spent a significant amount of time working with messy datasets, and I have developed real confidence using Pandas for cleaning and preparation. Projects involving weather and Formula 1 data have required extensive data cleaning and preparation to get down to the questions I was interested in answering.

I have also used SQL extensively across my databases for coursework and personal projects, and I have become comfortable with database creation, manipulation, and querying. Because I have used both Pandas and SQL frequently outside of guided assignments, I feel confident applying these skills when I encounter a new dataset or problem.

### Data Visualization and Communication

Being a frequent user of Power BI at T-Mobile helped me understand the function of dashboards and individual charts for end users. Also at T-Mobile, I regularly used Excel and Power BI to communicate performance data to both other leaders and my sales team. Because the data needed by those two groups differed, I learned to adjust presentations to fit the audience.

My coursework in CIDM 6312 helped formalize and strengthen that experience by introducing concepts such as Gestalt principles, visual emphasis, and storytelling with data. I now feel more confident explaining why a particular visual or layout is appropriate for the information being presented.

## Areas for Development

### Statistical and Predictive Modeling

While I learned and used modeling techniques like decision trees and regression in my coursework, I had not used them independently in personal projects the same way I had used Pandas or SQL. Before building the capstone, if a project required decision trees or KNN, I knew I would need to revisit my coursework or documentation to refresh on the mechanics. Even after implementing an OLS regression benchmark in GridForecast, independent model specification, feature engineering, and diagnostic evaluation remain areas I want to continue sharpening.

### Exploratory and Analytical Reasoning

Within most of my coursework, the objective and analytical process were defined by the assignment. With the exception of my two final projects in CIDM 6308 and 6312, I usually had the problem scoped for me and did not have to decide which variables mattered most. I want to continue building experience starting from an unfamiliar dataset and deciding which questions are worth investigating.

## Knowledge I Still Need to Develop

With most of my Data Analytics experience coming from coursework, the "stopping point" was often provided for me by the rubric or assignment prompt. In a business or research setting, deciding when an analysis is complete enough to support a decision—and choosing the right analytical method rather than following a prescribed one—is a judgment skill I am continuing to develop.

## Evidence of My Data Analytics Competencies

- [SQL Notebook](work/SQLNotebook.ipynb) demonstrates SQL querying, median filtering, and campaign aggregation in DuckDB.
- [Attrition Report Notebook](work/AttritionReportNotebook.ipynb) and [Attrition Report](work/AttritionReport.pdf) demonstrate exploratory analysis in Python and communicating analytical findings in a finished report.
- [Red River Data](work/Red_River_Data.xlsx) and [Red River Dashboard](work/RedRiverDashboard.pdf) provide evidence of spreadsheet preparation, dashboard design, and visual communication in Power BI.
- [KNN Practice Notebook](work/KNNPracticeNotebook.ipynb) is retained transparently as an incomplete guided classroom template (it loads the Iris dataset with `scikit-learn` and leaves the Step 2 modeling TODOs and Step 3 reflection unfilled, rather than representing a completed model).
- **Capstone Predictive Modeling & Reliability Analysis ([GridForecast Model Evaluation](../../prototype/reports/model_evaluation.md), [Modeling Engine](../../prototype/gridforecast/modeling.py), [Reliability Engine](../../prototype/gridforecast/study_reliability.py)):** Built after the initial Evolution 1 appraisal, these artifacts demonstrate completed end-to-end analytical evaluation across 26,280 hourly observations in SWPP, MISO, and ERCO—comparing available vs. UTC common-hour forecast reliability and fitting a leakage-controlled August 31 OLS regression benchmark against a 168-hour seasonal-naive baseline.

## Integrating Data Analytics with the CISBA Curriculum

Data Analytics does not operate independently from the rest of the CISBA curriculum. A concrete example already appears in my own [SQL Notebook](work/SQLNotebook.ipynb): before computing marketing spend summaries or drawing campaign insights, I first inspected the table schema (`DESCRIBE marketing;`), validated row counts, and wrote DuckDB `WITH`/`GROUP BY` aggregations—combining Data Management's schema awareness with Business Analytics' interpretation in one workflow.

At system scale in **GridForecast**, the same dependency chain (`SS -> DM -> BA -> SS`) becomes essential:

- **Data Management** supplies validated, timestamp-aligned, deduplicated demand, forecast, interchange, and NOAA weather-proxy observations without silent interpolation.
- **Software Systems** delivers repeatable analytical views, server-rendered Matplotlib charts, and single-hour lineage inspection through Django.
- **Networking and Cybersecurity** protects the integrity and confidentiality of source packages, configuration credentials, and served results.

## Sources Consulted

- **CIDM 6308 — Seminar in Data Analytics:** Foster Provost & Tom Fawcett, *Data Science for Business: What You Need to Know about Data Mining and Data-Analytic Thinking* (O'Reilly Media, <https://www.oreilly.com/library/view/data-science-for/9781449374273/>); DataCamp courses: *Introduction to SQL*, *Intermediate SQL*, and *Cluster Analysis in Python* (DataCamp, <https://www.datacamp.com/>).
- **CIDM 6312 — Seminar in Information Visualization:** Jeffrey D. Camm, James J. Cochran, Michael J. Fry, & Jeffrey W. Ohlmann, *Data Visualization: Exploring and Explaining with Data* (Cengage Learning, <https://www.cengage.com/>); DataCamp course: *Data Analysis in Excel* (DataCamp, <https://www.datacamp.com/>).
- **Official Documentation:** The pandas Development Team, *pandas Documentation* (<https://pandas.pydata.org/docs/>); DuckDB Foundation, *DuckDB Documentation* (<https://duckdb.org/docs/>); Microsoft Corporation, *Power BI Documentation* (<https://learn.microsoft.com/en-us/power-bi/>); The Matplotlib Development Team, *Matplotlib Documentation* (<https://matplotlib.org/stable/>); and scikit-learn Developers, *scikit-learn User Guide (`StandardScaler`, `LinearRegression`)* (<https://scikit-learn.org/stable/user_guide.html>).

## Connection to My Prior Experience

My previous work at T-Mobile gave me experience using data to communicate and support decisions before I had formal training in this program. I regularly used Excel and Power BI to review performance metrics and tailor reporting for both sales teams and leadership. My coursework and capstone have connected that business communication background to deeper technical skills in Python, SQL, and statistical evaluation.

## Where I Stand Now (Capstone Update)

GridForecast directly pushed me past the gaps identified in Evolution 1. Instead of stopping at a classroom prompt, I had to scope the analytical question myself—*where, when, and under what conditions archived EIA-930 electricity demand forecasts have been least reliable*—and make defensible methodological calls:

- Separating **available paired hours** (`8,736` SWPP / `8,737` MISO / `8,688` ERCO) from the **matched UTC common-hour intersection** (`8,641` paired / `8,619` weather-matched) so missing-data regimes in one authority do not distort cross-authority comparisons.
- Preserving `16` failed [ADR-0009](../../prototype/docs/decisions/pr-phase0-design/0009-quality-gates.md) data-quality gates (including `ERCO` Dec 2025 at `93.55%` and `KMAF` Oct 2025 at `83.47%`) honestly rather than interpolating or dropping inconvenient hours.
- Reporting honestly in [Model Evaluation](../../prototype/reports/model_evaluation.md) that the 168-hour seasonal-naive baseline achieved lower MAE than the single-fit August 31 OLS model across all three authorities in both validation (`Sep–Oct`) and holdout (`Nov–Dec`), rather than tuning on holdout data to force a win.

## Courses Represented

- CIDM 6308 — Seminar in Data Analytics
- CIDM 6312 — Seminar in Information Visualization

## AI Use

- **ChatGPT:** Used during Evolution 1 to review alignment with assignment requirements and refine wording and formatting of competency descriptions.
- **Codex (GPT-6) & Antigravity (Gemini 4 Neon & Gemini 4 Carbon):** Assisted with implementing and testing GridForecast's Phase 3–4 analytical engines (`study_reliability.py`, `modeling.py`) under developer-approved ADRs (`0057`, `0058`) and revising this portfolio appraisal to address instructor Evolution 1 feedback and link verified in-repo artifacts.
