# Final Capstone Feedback

Jake,

I reviewed your repository at commit `d6eeb5f` of November 29, your last commit. I read the paper, the slides, the portfolio, and the AI log, and I watched the video. I also ran the prototype from a new clone by the macOS steps in `prototype/README.md`. The cold `review_demo` built the study database in about six minutes on my machine. The warm start verified it in under a second and left its hash unchanged, and all 564 tests passed.

The dashboard reproduced every figure that you report. The Southwest Power Pool (SWPP) shows a mean absolute error (MAE) of 2,633.40 MW and a weighted absolute percentage error (WAPE) of 7.71%. The Electric Reliability Council of Texas (ERCO) shows a WAPE of 4.16% in its 160 freezing hours. In the SWPP holdout, the ordinary least squares (OLS) model had an MAE of 6,801.24 MW and the seasonal naive 2,822.93 MW.

## Reviewed artifacts

- Portfolio: `README.md`, `portfolio/BIO.md`, `portfolio/inventory/README.md`, and `portfolio/BA`, `DM`, `SS`, and `CN`, each with its `README.md` and the work it cites.
- Prototype: `prototype/`, with `gridforecast/`, the frozen packages in `data/study/`, `reports/ingestion_summary.md`, `reports/model_evaluation.md`, and the architecture decision records (ADRs) in `docs/decisions/`.
- Paper: `deliverables/synthesis-paper.md`.
- Slides: `deliverables/slides.pptx`.
- Video: the link in `deliverables/video-link.md`, which opened without a login.
- AI use: `AI_LOG.md`, the AI Use sections of both READMEs, and the AI Use section of each appraisal.

Every required file is at its required path.

## Strengths

The prototype answers the question that your consultation response set. A planning analyst can see where, when, and under what temperature conditions the forecasts archived in the Energy Information Administration (EIA) Form 930 data missed, for SWPP, the Midcontinent Independent System Operator (MISO), and ERCO. The analyst can compare the hours that each authority reported or only the hours that all three share. From any hour, `/trace/` leads back to the EIA and National Oceanic and Atmospheric Administration (NOAA) source records and to the station temperatures. The data move from the frozen packages to SQLite, to the reliability tables, and to the Django views. If you remove data management, analytics, or systems development, that path breaks.

The build is reproducible. You committed the official extracts with their hashes. The cold build is repeatable, the warm start checks the database before it serves, and an invalid state stops with an error instead of a silent fallback.

You reported the regression result as it came out. The seasonal-naive baseline beat your OLS model in every authority and in both partitions, and the paper, the slides, and the video all say so. The 16 failed quality gates stay beside the results that they affect.

`AI_LOG.md` records each session with the tool, the model, your request, your approval, and the checks that were run. The log also states what was not done, such as the second comprehension check.

You made each fix that the evolution feedback asked for. The client firm's address is gone from the Shields Up report, and the 6303 database file and the Excel lock file are gone. The k-nearest neighbors (KNN), enhanced entity-relationship (EER), Project 1, and pull-request claims now match their samples. Each appraisal now builds its integration statement on a mechanism from your own work, such as the MySQL port that your Nmap scan found. Your AI log asks what to do about the earlier report and database file in the history of this repository. The repository is private to the course, so you can leave the history as it is.

## What needs attention

- SWPP reported demand repeats one value for long runs. I found 18 runs of six or more identical hourly values (694 hours, the longest 155 hours). MISO and ERCO have none. Twenty-four of the 25 largest errors in the top-25 table fall in two of these runs. The 33,630 MW hour that you trace in the video is one of them. The remaining hour has a reported demand of 1,505 MW. In these runs the forecast follows its daily curve while the reported value stays fixed, so the errors come from the reporting, not from the forecast. Your quality checks include a stale-run check for weather proxies but none for demand. The annual SWPP figures change little without these hours, but the table that the analyst starts from does.
- The OLS bias is almost equal to its MAE in every partition, so the model overpredicts systematically. The two demand-lag coefficients nearly cancel, which leaves the level of demand to the intercept and the annual seasonal terms. Those terms were fit on January to August only, that is, on two-thirds of the annual cycle, so they carry the summer level into the autumn and winter hours. The four hypotheses in §5.1 of the paper do not include this cause.
- The AI log records that Antigravity drafted the paper from your outline and then revised it. The paper therefore reads in the agent's register more than in yours. In later writing, state such claims in your own words, because you are the one who defends them.
- Antigravity wrote the Sources Consulted sections of the four appraisals on November 29. Some entries do not fit the course that they sit under, for example a Coursera networking course listed for CIDM 6303. If you reuse the appraisals, check each entry against what you used.
- The build is large for one analyst on one machine: about 20,000 lines of application code, 30 models, and 59 ADRs. The AI log credits the coding agents with most of that code, and the greenlight said that you would explain and change it at the debrief.

## Synthesis

The prototype integrates systems development, data management, and data analytics. Networking and cybersecurity adds the loopback binding, the required secret key, the input allow-list, and the hash checks. The paper treats all four areas, states which ones the prototype integrates, and places production security in the one-year plan with its risks. The slides and the video connect your bio and each portfolio area to the prototype, and the video closes on the portfolio, the prototype, and the paper together.

## Our conversation

On December 2 we discussed the scale of the build and the frozen packages, the Django code, the data quality behind the error tables, the authorship of the paper and the appraisals, and your one-year plan. The greenlight asked you to explain the Django code that the coding agents wrote. You followed a request through `gridforecast/views.py` and `selectors.py`, from the filter check to the rendered page, and you explained how an EIA hour-ending timestamp becomes a MISO hour. Antigravity drafted the paper from your outline, and you defended its argument in your own terms.

## Most important next step

If you continue this work, add a repeated-value and outlier check for reported demand first. Flag or exclude the affected hours and report the count, as you already do for the weather proxies. Until then, the analyst's top-25 table shows reporting failures as forecast misses.

This advice is for your work after the course. I have finished evaluating your capstone, and I will not review a revision.

Dr. Babb
