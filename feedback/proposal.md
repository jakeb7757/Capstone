# Feedback on the capstone proposal

Files read: `proposal/proposal.md` and `proposal/diagram.svg`, as committed on 2026-10-25 (42ee502).

## Decision: conditional greenlight

GridForecast retrieves EIA-930 demand for SPP, stores it, and forecasts peak hours in a Django application. I approve that direction. You asked whether hourly balancing-authority records satisfy transactional variety. They are acceptable in kind, because they carry gaps, revisions, and time-zone problems that DM has to handle. They are too narrow in scope: one balancing authority and one year give BA nothing to compare against.

Three conditions remain. Widen the data to other balancing authorities, and add the covariates that a demand forecast depends on. State what the analyst gets from GridForecast that the published day-ahead forecast does not already give. Name the inputs of the regression. Answer the conditions no later than November 2, 2026.

## What I checked

| Check | Level | Reason |
|---|---|---|
| Problem and purpose | Partly met | The analyst is identified. What the analyst does differently because of your forecast is not stated. |
| Working prototype | Met | 8,760 hourly records, the processing, the Django views, and one path are stated. |
| Prototype synthesis | Met | SS, DM, and BA each have a stated break. |
| Synthesis paper | Met | CN has a role in the full project. |
| Portfolio traceability | Met | The paths resolve, and the weakness is stated. |
| Architecture and feasibility | Partly met | One balancing authority and one year are too narrow. The main risk is general, and the regression inputs are not stated. The milestone is testable. |
| Presentation readiness | Met | The demonstration can follow one record to a displayed prediction. |

## Tool approvals

Django and SQLite: approved. The libraries listed are Python and need no approval. In the diagram, "PostrgreSQL" is misspelled.

## Numbered questions

Answer each question by number in `proposal/consultation-response.md` no later than November 2, 2026. You may add a recording of up to five minutes and link it from that file.

1. Which other balancing authorities will you add, and which covariates? EIA-930 also reports net generation by fuel type and interchange with neighboring areas, and hourly weather observations (temperature above all) drive demand. Add all of these as inputs and as record types for DM to join. State the record counts and the period.
2. SPP already publishes a day-ahead forecast. What does the analyst do differently because of GridForecast? Name the value it adds. For example, does it flag the hours where the published forecast has missed most often, or compare how well forecasts hold up across balancing authorities? If the answer is "a second forecast", explain why the analyst needs one.
3. What are the inputs of the multiple linear regression? If you use the published forecast as an input, you risk leakage. Section 5 says that the forecast's historical issue time is unverified, so a forecast published after the hour it predicts would make your model look better than it is. How will you show that each input was available before the hour it forecasts?
4. Name one specific thing that could stop you, such as an EIA API limit, a gap in the data, or a regression that does no better than the moving average. What will you do if it happens?
5. If Codex writes the whole Django application, you take on a broad burden: you must understand and defend every part of it as your own. I reserve the right to ask probing questions about Django internals and how the application behaves (the request cycle, the ORM and its queries, migrations, settings, and the views and templates). How will you show that you understand and can change the code Codex writes?

## What happens next

Answer the questions no later than November 2, 2026, and before major build work. When your answers settle questions 1, 2, and 3, the decision becomes a greenlight.
