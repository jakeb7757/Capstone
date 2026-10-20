# Feedback on Evolution 2: Data Mining and Management

File read: `DM/evolution.md`, as committed on 2026-09-20.

## Rubric outcome

| Dimension | Level | Reason |
|---|---|---|
| Completeness and quality | Developing | The third tier (ETL and data warehousing) goes past your weaknesses. The appraisal does not list any source you consulted, which the prompt asks for. |
| Evidence and artifacts | Strong | Homework 4, Homework 5, and Project Deliverable 3 are in `DM/work/`, and each shows the SQL or design work you cite it for. |
| Self-assessment accuracy | Proficient | Your weaknesses in normalization and ER modeling are specific. The appraisal does not say how you produced the EER diagram in Project Deliverable 3. |
| Integration thinking | Developing | The closing statement repeats the first paragraph of that section and the dependency you stated in Evolution 1. |
| Professional presentation | Strong | The appraisal renders cleanly, reads in your own voice, and stays within the 2 to 3 pages the prompt sets. |

## What is working

Your evidence paragraph matches each file to a claim a reader can check. Homework 4 shows single-table filters and aggregates. Homework 5 shows joins across three and four tables, a LEFT JOIN, and GROUP BY. Project Deliverable 3 runs from a business problem to an EER diagram, the table definitions, and queries.

Your third tier starts from your own experience. You write that your database work "has started after the data was already available," and you connect warehousing and star schemas to the Power BI work you already do.

## What needs attention

Add your AI-use line to `DM/evolution.md`. The line is now in `DM/README.md` only, and the appraisal file is what moves. At the final commit, this appraisal moves to `portfolio/DM/README.md`.

Say how you produced the EER diagram in Project Deliverable 3. Your weakness section says that you have "less confidence creating ER and EER diagrams from scratch." Your strongest design sample is an EER diagram with two disjoint employee subtypes. Say whether you drew it without help, because the weakness and the sample point in opposite directions.

List the sources you learned from. The prompt asks for "samples and sources of knowledge you had to consult" in your courses. The appraisal identifies no text or course material.

## Integration readiness

Not yet ready. Your closing statement says that Data Management is "a foundation" for the other areas, which is the claim your Evolution 1 appraisal already made from the other side. Project Deliverable 3 contains a more specific point. It says that with the database, "calibration compliance can be enforced automatically." That sentence gives the database a rule that an application would otherwise check. The integration section does not use this example.

## Question to carry forward

Your preparedness section says the prototype could draw on external data sources. Which step will check that data before it reaches your tables, the database or the code that loads it?
