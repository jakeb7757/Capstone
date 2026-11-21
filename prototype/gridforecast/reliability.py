"""Explicit, exact retrospective paired-error preparation (approved ADR-0037).

Reads verify frozen evidence, not aggregate metrics. Only explicit preparation
calculates/recalculates results. No function imports or approves source records.
"""

from collections import Counter, defaultdict
from datetime import UTC, timedelta

from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.db import connection, transaction
from django.utils import timezone
from django.utils.timezone import is_naive

from gridforecast.ingestion.eia_csv import END, SCOPE, START
from gridforecast.ingestion.electricity import parse_whole_mw
from gridforecast.ingestion.identity import configuration_identity
from gridforecast.models import (
    AnalysisRun, Authority, AuthorityHour, AuthorityWeatherHour, DemandObservation,
    ImportRun, PublishedForecastObservation, QualityIssue, SelectionDecision,
    SeriesDefinition, SourceArtifact, SourceRecord,
)
from gridforecast.models.revisions import _valid_evidence_snapshot
from gridforecast.models.provenance import _raw_tree_valid
from gridforecast.weather_proxies import current_weather_proxy_run


ALGORITHM = "archived-paired-errors-v1"
INPUT_SCHEMA = "gridforecast-reliability-input-v1"
RESULT_SCHEMA = "gridforecast-reliability-result-v1"
PRODUCTS = (("D", "demand", DemandObservation),
            ("DF", "published_forecast", PublishedForecastObservation))


class AnalysisError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def _require(condition, message, code="invalid_evidence"):
    if not condition:
        raise AnalysisError(code, message)


def _same(left, right):
    return configuration_identity({"value": left})[0] == configuration_identity({"value": right})[0]


def _keys(value, names):
    _require(isinstance(value, dict) and set(value) == set(names), "Unexpected evidence object schema.")


def _integer(value, *, minimum=None):
    _require(type(value) is int and (minimum is None or value >= minimum), "Expected a plain integer in its allowed range.")


def _ids(value):
    _require(isinstance(value, list), "Expected an ordered ID list.")
    for pk in value:
        _integer(pk, minimum=1)
    _require(value == sorted(set(value)), "IDs must be sorted and unique.")
    return value


def _instant(value):
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def analysis_configuration():
    return {"schema_version": "gridforecast-reliability-config-v1", "scope": dict(SCOPE),
            "operating_clock": "America/Chicago", "algorithm_version": ALGORITHM,
            "input_schema": INPUT_SCHEMA, "result_schema": RESULT_SCHEMA,
            "error_sign": "forecast_minus_actual", "metric_units": {"mae": "MW", "bias": "MW", "wape": "percent"},
            "quality_policy": "reviewed-conflict-selected-source-or-key-issues-v1",
            "sample_policy": "paired-and-weather-matched-v1", "wape_denominator": "sum_absolute_actual"}


def paired_error(actual, forecast):
    """An hourly comparison of selected integer MW, with no rounding."""
    _integer(actual)
    _integer(forecast)
    error = forecast - actual
    return error, abs(error)


def _fraction(numerator, denominator):
    return {"numerator": numerator, "denominator": denominator}


def summarize_pairs(pairs):
    """Retain exact sufficient statistics; an empty sample is not a zero error."""
    pairs = list(pairs)
    errors = [paired_error(actual, forecast)[0] for actual, forecast in pairs]
    n = len(pairs)
    signed = sum(errors)
    absolute = sum(abs(error) for error in errors)
    denominator = sum(abs(actual) for actual, _ in pairs)
    return {"count": n, "error_sum_mw": signed, "absolute_error_sum_mw": absolute,
            "absolute_actual_sum_mw": denominator,
            "mae_mw": _fraction(absolute, n) if n else None,
            "bias_mw": _fraction(signed, n) if n else None,
            "wape_percent": _fraction(100 * absolute, denominator) if n and denominator else None,
            "metric_reason": "" if n else "no_eligible_pairs",
            "wape_reason": "no_eligible_pairs" if not n else "" if denominator else "zero_actual_denominator"}


def _candidate(candidate):
    return {"id": candidate.pk, "series_id": candidate.series_id,
            "authority_hour_id": candidate.authority_hour_id, "source_record_id": candidate.source_record_id,
            "source_value_field": candidate.source_value_field, "value_mw": candidate.value_mw}


def _issue(issue):
    return {"id": issue.pk, "series_id": issue.series_id, "authority_hour_id": issue.authority_hour_id,
            "source_record_id": issue.source_record_id, "code": issue.code,
            "message": issue.message, "created_at": _instant(issue.created_at)}


def _decision(decision):
    if decision is None:
        return None
    return {"id": decision.pk, "series_id": decision.series_id, "authority_hour_id": decision.authority_hour_id,
            "sequence": decision.sequence, "outcome": decision.outcome,
            "demand_candidate_id": decision.demand_candidate_id, "forecast_candidate_id": decision.forecast_candidate_id,
            "reviewed_evidence": decision.reviewed_evidence, "reviewer": decision.reviewer,
            "reason": decision.reason, "decided_at": _instant(decision.decided_at)}


def _family(series, candidates, issues, decisions, statuses):
    """Serialize a complete current OR historical evidence set; never select it."""
    decision = decisions[-1] if decisions else None
    evidence = {"candidate_ids": [c.pk for c in candidates], "quality_issue_ids": [q.pk for q in issues]}
    chosen = None
    if decision is None:
        reason = "no_decision"
    elif decision.outcome != "selected":
        reason = decision.outcome
    elif not _same(decision.reviewed_evidence, evidence):
        reason = "stale_evidence"
    else:
        chosen_id = decision.demand_candidate_id if series.product == "D" else decision.forecast_candidate_id
        chosen = next((c for c in candidates if c.pk == chosen_id), None)
        _require(chosen is not None, "Selected candidate is absent from complete evidence.")
        reason = "selected" if statuses[chosen.source_record.import_run_id] == "succeeded" else "import_not_succeeded"
        if reason != "selected":
            chosen = None
    reasons = [] if reason == "selected" else [reason]
    if chosen is not None:
        reasons += sorted({"quality_" + q.code for q in issues if q.code != "conflict"
                           and q.source_record_id in (None, chosen.source_record_id)})
    return {"series_id": series.pk, "evidence": evidence,
            "candidates": [_candidate(c) for c in candidates], "quality_issues": [_issue(q) for q in issues],
            "decision_count": len(decisions), "latest_decision": _decision(decision),
            "selected_candidate_id": chosen.pk if chosen else None, "selection_reason": reason,
            "exclusion_reasons": reasons}


def _electricity_evidence(series, hours):
    """Load each family once, including unselected and historical evidence."""
    scope = {"series_id__in": [s.pk for s in series.values()],
             "authority_hour_id__in": hours}
    candidates, issues, decisions = defaultdict(list), defaultdict(list), defaultdict(list)
    for product, _, model in PRODUCTS:
        for candidate in model.objects.filter(series_id=series[product].pk,
                authority_hour_id__in=hours).select_related("source_record").order_by("pk"):
            candidates[(candidate.series_id, candidate.authority_hour_id)].append(candidate)
    for issue in QualityIssue.objects.filter(**scope).order_by("pk"):
        issues[(issue.series_id, issue.authority_hour_id)].append(issue)
    for decision in SelectionDecision.objects.filter(**scope).order_by("sequence"):
        decisions[(decision.series_id, decision.authority_hour_id)].append(decision)
    return candidates, issues, decisions


def _verify_electricity_rows(candidates, issues):
    for candidate in candidates:
        raw = candidate.source_record.raw_payload
        field = candidate.source_value_field
        _require(isinstance(raw, dict) and field and len(field) <= 128 and field == field.strip()
                 and field in raw and candidate.value_mw == parse_whole_mw(raw[field]),
                 "Electricity candidate disagrees with its raw source.")
    for issue in issues:
        _require(issue.code in QualityIssue.Code.values and issue.message.strip()
                 and not is_naive(issue.created_at), "Malformed electricity quality issue.")


def _verify_decisions(series, candidates, decisions):
    candidate_ids = {c.pk for c in candidates}
    for decision in decisions:
        chosen, other = (decision.demand_candidate_id, decision.forecast_candidate_id)
        if series.product == "DF":
            chosen, other = other, chosen
        evidence = decision.reviewed_evidence
        _require(decision.sequence > 0 and decision.reason.strip() and decision.reviewer.strip()
                 and len(decision.reviewer) <= 120 and not is_naive(decision.decided_at)
                 and _valid_evidence_snapshot(evidence), "Malformed electricity review decision.")
        if decision.outcome == SelectionDecision.Outcome.SELECTED:
            _require(other is None and chosen in candidate_ids and chosen in evidence["candidate_ids"],
                     "Electricity decision references a foreign or unreviewed candidate.")
        else:
            _require(decision.outcome in ("excluded", "unresolved") and chosen is None and other is None,
                     "Excluded or unresolved electricity decision cannot select a candidate.")


def _provenance(record_ids, historical_statuses=None):
    records = list(SourceRecord.objects.filter(pk__in=record_ids).order_by("pk"))
    _require({r.pk for r in records} == record_ids, "Source record reference is missing.")
    runs = list(ImportRun.objects.filter(pk__in={r.import_run_id for r in records}).order_by("pk"))
    _require({r.pk for r in runs} == {r.import_run_id for r in records}, "Missing source import.")
    artifact_ids = {r.artifact_id for r in runs}
    parent_hashes = {r.configuration.get("parent_sha256") for r in runs if isinstance(r.configuration, dict)} - {None}
    parents = list(SourceArtifact.objects.filter(sha256__in=parent_hashes))
    _require({a.sha256 for a in parents} == parent_hashes, "Original parent artifact is missing.")
    artifacts = list(SourceArtifact.objects.filter(pk__in=artifact_ids | {a.pk for a in parents}).order_by("pk"))
    _require({a.pk for a in artifacts} >= artifact_ids, "Missing imported artifact.")
    for record in records:
        _require(bool(record.locator) and len(record.locator) <= 512 and record.locator == record.locator.strip()
                 and isinstance(record.raw_payload, (dict, list)) and isinstance(record.original_locator, dict)
                 and _raw_tree_valid(record.raw_payload) and _raw_tree_valid(record.original_locator),
                 "Malformed electricity source record.")
    for value in [*runs, *artifacts]:
        value.full_clean()
    return {
        "source_records": [{"id": r.pk, "import_run_id": r.import_run_id, "locator": r.locator,
                            "original_locator": r.original_locator, "raw_payload": r.raw_payload,
                            "raw_payload_sha256": configuration_identity({"raw_payload": r.raw_payload})[1]} for r in records],
        "imports": [{"id": r.pk, "artifact_id": r.artifact_id, "parser_name": r.parser_name,
                     "parser_version": r.parser_version, "configuration": r.configuration,
                     "configuration_sha256": r.configuration_sha256,
                     "status": historical_statuses[r.pk] if historical_statuses is not None else r.status} for r in runs],
        "artifacts": [{"id": a.pk, "sha256": a.sha256, "byte_size": a.byte_size} for a in artifacts],
    }


def _weather(row):
    return {"id": row.pk, "authority_hour_id": row.authority_hour_id,
            "temperature_numerator": row.temperature_numerator, "temperature_denominator": row.temperature_denominator,
            "contributor_count": row.contributor_count, "exclusion_reason": row.exclusion_reason}


def _weather_identity(run):
    return {"run_id": run.pk, "definition_id": run.definition_id,
            "input_sha256": run.input_sha256, "definition_sha256": run.definition.configuration_sha256}


def _authority(value):
    return {"id": value.pk, "code": value.code, "name": value.name, "operating_clock": value.operating_clock}


def _series(value):
    return {"id": value.pk, "family": value.family, "product": value.product,
            "units": value.units, "description": value.description}


def gather_inputs(*, weather_package_dir=None, verify_weather_sources=True):
    """Read current selected inputs; absence of a prerequisite never writes it."""
    authority = Authority.objects.filter(code="SWPP").first()
    _require(authority is not None, "Import the bounded SWPP electricity slice first.", "missing_authority")
    authority.full_clean()
    series = {}
    for product, family, _ in PRODUCTS:
        value = SeriesDefinition.objects.filter(authority=authority, product=product, family=family, units="MW").first()
        _require(value is not None, f"Missing {product} series; import the electricity slice first.", "missing_series")
        value.full_clean()
        series[product] = value
    hours = list(AuthorityHour.objects.filter(authority=authority, interval_start_utc__gte=START,
                                             interval_start_utc__lt=END).order_by("interval_start_utc"))
    _require([h.interval_start_utc for h in hours] == [START + timedelta(hours=i) for i in range(168)],
             "Require the complete existing 168-hour spine.", "incomplete_spine")
    weather_run, reason = current_weather_proxy_run(
        directory=weather_package_dir, verify_source_rows=verify_weather_sources)
    _require(weather_run is not None, f"Prepare/verify weather separately: {reason}.", "weather_" + reason)
    definition = weather_run.definition
    _require(definition.authority_id == authority.pk and definition.start_utc == START and definition.end_utc == END,
             "Weather run must match the SWPP development scope.")
    weather_rows = list(AuthorityWeatherHour.objects.filter(run=weather_run).order_by("authority_hour_id"))
    weather = {r.authority_hour_id: r for r in weather_rows}
    _require(len(weather_rows) == len(hours) and set(weather) == {h.pk for h in hours}, "Weather join is not one-to-one.")
    candidates, issues, decisions = _electricity_evidence(series, [h.pk for h in hours])
    record_ids = {row.source_record_id for group in (candidates, issues)
                  for rows in group.values() for row in rows if row.source_record_id is not None}
    provenance = _provenance(record_ids)
    statuses = {r["id"]: r["status"] for r in provenance["imports"]}
    entries = []
    for hour in hours:
        entry = {"authority_hour_id": hour.pk, "interval_start_utc": _instant(hour.interval_start_utc)}
        for product, _, _ in PRODUCTS:
            key = (series[product].pk, hour.pk)
            _verify_electricity_rows(candidates[key], issues[key])
            _verify_decisions(series[product], candidates[key], decisions[key])
            entry[product] = _family(series[product], candidates[key], issues[key], decisions[key], statuses)
        entry["weather"] = _weather(weather[hour.pk])
        entries.append(entry)
    inputs = {"schema_version": INPUT_SCHEMA, "scope": dict(SCOPE), "authority": _authority(authority),
              "series": [_series(series[p]) for p, _, _ in PRODUCTS], "weather": _weather_identity(weather_run),
              "entries": entries, **provenance}
    return authority, weather_run, inputs


def _hour_result(entry):
    values = {}
    reasons = []
    for product in ("D", "DF"):
        family = entry[product]
        candidate = next((c for c in family["candidates"] if c["id"] == family["selected_candidate_id"]), None)
        values[product] = candidate["value_mw"] if candidate is not None and not family["exclusion_reasons"] else None
        reasons += [product + ":" + r for r in family["exclusion_reasons"]]
    paired = not reasons
    weather = entry["weather"]
    return {"authority_hour_id": entry["authority_hour_id"], "interval_start_utc": entry["interval_start_utc"],
            "actual_mw": values["D"], "forecast_mw": values["DF"], "paired": paired,
            "exclusion_reasons": reasons, "weather": weather,
            "weather_matched": paired and weather["temperature_numerator"] is not None}


def calculate_results(inputs):
    """Only explicit preparation invokes this analytical projection."""
    rows = []
    for entry in inputs["entries"]:
        row = _hour_result(entry)
        error, absolute = paired_error(row["actual_mw"], row["forecast_mw"]) if row["paired"] else (None, None)
        rows.append({**row, "error_mw": error, "absolute_error_mw": absolute})
    paired = [r for r in rows if r["paired"]]
    matched = [r for r in paired if r["weather_matched"]]
    return {"schema_version": RESULT_SCHEMA, "rows": rows,
            "summary": {"expected_hours": len(rows), "paired_hours": len(paired),
                        "excluded_pair_hours": len(rows) - len(paired), "weather_matched_hours": len(matched),
                        "paired_hours_without_weather": len(paired) - len(matched),
                        "exclusion_reason_counts": dict(sorted(Counter(reason for r in rows for reason in r["exclusion_reasons"]).items())),
                        "reason_counts_are_non_additive": True, "annual_monthly_gates_not_evaluated": True,
                        "quality_issue_counts": dict(sorted(Counter(q["code"] for e in inputs["entries"]
                                                       for p in ("D", "DF") for q in e[p]["quality_issues"]).items()))},
            "samples": {"paired": summarize_pairs((r["actual_mw"], r["forecast_mw"]) for r in paired),
                        "weather_matched": summarize_pairs((r["actual_mw"], r["forecast_mw"]) for r in matched)},
            "caveats": ["Retrospective comparison of currently archived forecasts; issue times and vintages are unverified.",
                        "Observed station combinations are regional temperature proxies, not BA-wide exposure.",
                        "One development week does not evaluate annual/monthly coverage or prospective performance."]}


def _validate_sample(sample, count):
    _keys(sample, ("count", "error_sum_mw", "absolute_error_sum_mw", "absolute_actual_sum_mw",
                   "mae_mw", "bias_mw", "wape_percent", "metric_reason", "wape_reason"))
    for field in ("count", "error_sum_mw", "absolute_error_sum_mw", "absolute_actual_sum_mw"):
        _integer(sample[field], minimum=None if field == "error_sum_mw" else 0)
    _require(sample["count"] == count and abs(sample["error_sum_mw"]) <= sample["absolute_error_sum_mw"],
             "Sample count/statistic shape disagrees.")
    n, absolute, denominator = sample["count"], sample["absolute_error_sum_mw"], sample["absolute_actual_sum_mw"]
    expected = {"mae_mw": _fraction(absolute, n) if n else None,
                "bias_mw": _fraction(sample["error_sum_mw"], n) if n else None,
                "wape_percent": _fraction(100 * absolute, denominator) if n and denominator else None,
                "metric_reason": "" if n else "no_eligible_pairs",
                "wape_reason": "no_eligible_pairs" if not n else "" if denominator else "zero_actual_denominator"}
    _require(all(_same(sample[k], v) for k, v in expected.items()), "Metric fractions/reasons disagree with retained statistics.")
    _require(n > 0 or sample["error_sum_mw"] == absolute == denominator == 0, "Empty sample has nonempty statistics.")


def validate_analysis_evidence(run):
    """Validate frozen references and shapes, allowing later review additions.

    Aggregate sufficient statistics are recalculated only by explicit build/reuse.
    A digest is an integrity check, not a signature against arbitrary SQL changes.
    """
    if run.algorithm_version == "study-2025-paired-errors-v1":
        from gridforecast.study_reliability import validate_study_analysis_evidence

        validate_study_analysis_evidence(run)
        return
    try:
        _require(run.start_utc == START and run.end_utc == END and run.algorithm_version == ALGORITHM
                 and _same(run.configuration, analysis_configuration()), "Unsupported analysis configuration/scope.")
        inputs = run.input_evidence
        _keys(inputs, ("schema_version", "scope", "authority", "series", "weather", "entries", "source_records", "imports", "artifacts"))
        _require(inputs["schema_version"] == INPUT_SCHEMA and _same(inputs["scope"], SCOPE), "Unsupported input schema/scope.")
        _require(_same(inputs["authority"], _authority(run.authority)) and run.authority.code == "SWPP", "Authority reference differs.")
        weather_run = run.weather_proxy_run
        _require(weather_run.definition.authority_id == run.authority_id
                 and weather_run.definition.start_utc == START and weather_run.definition.end_utc == END
                 and _same(inputs["weather"], _weather_identity(weather_run)), "Weather run reference differs.")
        _require(isinstance(inputs["series"], list) and len(inputs["series"]) == 2, "Require D/DF series references.")
        series = {}
        for stored, (product, family, _) in zip(inputs["series"], PRODUCTS, strict=True):
            _integer(stored["id"], minimum=1)
            value = SeriesDefinition.objects.get(pk=stored["id"])
            _require(value.authority_id == run.authority_id and value.product == product and value.family == family
                     and _same(stored, _series(value)), "Series reference differs.")
            series[product] = value
        _require(isinstance(inputs["imports"], list), "Expected retained imports.")
        statuses = {}
        for item in inputs["imports"]:
            _integer(item["id"], minimum=1)
            _require(item["status"] in ImportRun.Status.values and item["id"] not in statuses, "Invalid retained import status/identity.")
            statuses[item["id"]] = item["status"]
        entries = inputs["entries"]
        _require(isinstance(entries, list) and len(entries) == 168, "Require exactly 168 ordered input entries.")
        record_ids, hour_ids = set(), set()
        for entry in entries:
            _keys(entry, ("authority_hour_id", "interval_start_utc", "D", "DF", "weather"))
            _integer(entry["authority_hour_id"], minimum=1)
        hours = AuthorityHour.objects.in_bulk([entry["authority_hour_id"] for entry in entries])
        candidate_groups, issue_groups, history = _electricity_evidence(series, hours)
        weather_rows = {r.pk: r for r in AuthorityWeatherHour.objects.filter(run=weather_run)}
        for index, entry in enumerate(entries):
            hour = hours.get(entry["authority_hour_id"])
            _require(hour is not None and hour.authority_id == run.authority_id
                     and hour.interval_start_utc == START + timedelta(hours=index)
                     and entry["interval_start_utc"] == _instant(hour.interval_start_utc)
                     and hour.pk not in hour_ids, "Hour reference/order differs.")
            hour_ids.add(hour.pk)
            for product, _, _ in PRODUCTS:
                stored = entry[product]
                _keys(stored, ("series_id", "evidence", "candidates", "quality_issues", "decision_count", "latest_decision",
                               "selected_candidate_id", "selection_reason", "exclusion_reasons"))
                _keys(stored["evidence"], ("candidate_ids", "quality_issue_ids"))
                candidate_ids = _ids(stored["evidence"]["candidate_ids"])
                issue_ids = _ids(stored["evidence"]["quality_issue_ids"])
                key = (series[product].pk, hour.pk)
                candidate_id_set, issue_id_set = set(candidate_ids), set(issue_ids)
                candidates = [c for c in candidate_groups[key] if c.pk in candidate_id_set]
                issues = [q for q in issue_groups[key] if q.pk in issue_id_set]
                _require([c.pk for c in candidates] == candidate_ids and [q.pk for q in issues] == issue_ids,
                         "Frozen candidate/quality reference is missing.")
                _verify_electricity_rows(candidates, issues)
                for item in [*candidates, *issues]:
                    if item.source_record_id is not None:
                        record_ids.add(item.source_record_id)
                latest = stored["latest_decision"]
                decisions = []
                if latest is not None:
                    _integer(latest["id"], minimum=1)
                    decision = next((d for d in history[key] if d.pk == latest["id"]), None)
                    _require(decision is not None, "Foreign or missing review reference.")
                    decisions = [d for d in history[key] if d.sequence <= decision.sequence]
                    _verify_decisions(series[product], candidate_groups[key], decisions)
                _require(_same(stored, _family(series[product], candidates, issues, decisions, statuses)),
                         "Frozen family evidence disagrees with its references.")
            _integer(entry["weather"]["id"], minimum=1)
            weather = weather_rows.get(entry["weather"]["id"])
            _require(weather is not None and weather.authority_hour_id == hour.pk
                     and _same(entry["weather"], _weather(weather)), "Frozen weather-hour reference differs.")
        _require(_same({k: inputs[k] for k in ("source_records", "imports", "artifacts")},
                       _provenance(record_ids, statuses)), "Frozen provenance differs.")
        results = run.results
        _keys(results, ("schema_version", "rows", "summary", "samples", "caveats"))
        _require(results["schema_version"] == RESULT_SCHEMA and isinstance(results["rows"], list)
                 and len(results["rows"]) == 168, "Unexpected result rows/schema.")
        # Check retained row relationships, not aggregate metrics from source data.
        for row, entry in zip(results["rows"], entries, strict=True):
            base = _hour_result(entry)
            _keys(row, (*base, "error_mw", "absolute_error_mw"))
            _require(_same({k: row[k] for k in base}, base), "Result eligibility/value/reference differs.")
            if row["paired"]:
                _integer(row["error_mw"])
                _integer(row["absolute_error_mw"], minimum=0)
                _require(row["actual_mw"] + row["error_mw"] == row["forecast_mw"]
                         and row["absolute_error_mw"] == abs(row["error_mw"]), "Retained hourly error is inconsistent.")
            else:
                _require(row["error_mw"] is None and row["absolute_error_mw"] is None, "Excluded row has an error value.")
        paired = sum(r["paired"] for r in results["rows"])
        matched = sum(r["weather_matched"] for r in results["rows"])
        summary = {"expected_hours": 168, "paired_hours": paired, "excluded_pair_hours": 168 - paired,
                   "weather_matched_hours": matched, "paired_hours_without_weather": paired - matched,
                   "exclusion_reason_counts": dict(sorted(Counter(reason for r in results["rows"] for reason in r["exclusion_reasons"]).items())),
                   "reason_counts_are_non_additive": True, "annual_monthly_gates_not_evaluated": True,
                   "quality_issue_counts": dict(sorted(Counter(q["code"] for e in entries for p in ("D", "DF") for q in e[p]["quality_issues"]).items()))}
        _require(_same(results["summary"], summary), "Result counts/diagnostics disagree with membership.")
        _keys(results["samples"], ("paired", "weather_matched"))
        _validate_sample(results["samples"]["paired"], paired)
        _validate_sample(results["samples"]["weather_matched"], matched)
        _require(isinstance(results["caveats"], list) and len(results["caveats"]) == 3
                 and all(isinstance(v, str) and v.strip() for v in results["caveats"]), "Retain the three analytical caveats.")
    except (KeyError, TypeError, ValueError, ObjectDoesNotExist, ValidationError) as error:
        if isinstance(error, AnalysisError):
            raise
        raise AnalysisError("invalid_evidence", str(error)) from error


def _matching_run(authority, inputs):
    # This model currently supports only the fixed SWPP week. Validate every
    # retained row: a corrupt scope/FK must not hide outside a lookup filter.
    config_sha256 = configuration_identity(analysis_configuration())[1]
    input_sha256 = configuration_identity(inputs)[1]
    matched = None
    for retained in AnalysisRun.objects.all():
        retained.full_clean()
        if (retained.authority_id == authority.pk and retained.configuration_sha256 == config_sha256
                and retained.input_sha256 == input_sha256):
            # The historical validator can allow later additions. The current
            # match also requires equality with the complete live snapshot.
            _require(_same(retained.input_evidence, inputs), "Retained analysis input differs.", "corrupt_run")
            matched = retained
    return matched


def build_reliability_slice(*, weather_package_dir=None):
    _require(not connection.in_atomic_block, "Run analysis preparation outside an enclosing transaction.", "outer_transaction")
    try:
        with transaction.atomic():
            authority, weather_run, inputs = gather_inputs(weather_package_dir=weather_package_dir)
            config, results = analysis_configuration(), calculate_results(inputs)
            run = _matching_run(authority, inputs)
            reused = run is not None
            if run is None:
                run = AnalysisRun(authority=authority, weather_proxy_run=weather_run, start_utc=START, end_utc=END,
                                  algorithm_version=ALGORITHM, configuration=config, configuration_sha256=configuration_identity(config)[1],
                                  input_evidence=inputs, input_sha256=configuration_identity(inputs)[1],
                                  results=results, result_sha256=configuration_identity(results)[1], created_at=timezone.now())
                run.full_clean()
                run.save()
            _require(_same(run.input_evidence, inputs) and _same(run.results, results),
                     "Retained run differs from independently prepared results; no repair performed.", "corrupt_run")
            _, _, final_inputs = gather_inputs(weather_package_dir=weather_package_dir)
            _require(_same(inputs, final_inputs), "Inputs changed during preparation; transaction rolled back.", "changed_during_build")
        return {"run_id": run.pk, "configuration_sha256": run.configuration_sha256,
                "input_sha256": run.input_sha256, "result_sha256": run.result_sha256, "reused": reused,
                "summary": run.results["summary"], "samples": run.results["samples"]}
    except (ValidationError, ObjectDoesNotExist, ValueError) as error:
        if isinstance(error, AnalysisError):
            raise
        raise AnalysisError("corrupt_run", str(error)) from error


def current_reliability_run(*, weather_package_dir=None):
    """Return a verified current (run, reason); no metric calculation or writes."""
    try:
        with transaction.atomic():
            authority, _, inputs = gather_inputs(weather_package_dir=weather_package_dir, verify_weather_sources=False)
            run = _matching_run(authority, inputs)
            if run is None:
                return None, "stale_run" if AnalysisRun.objects.filter(authority=authority).exists() else "not_built"
            return run, "current"
    except AnalysisError as error:
        return None, error.code
    except (ValidationError, ObjectDoesNotExist, ValueError):
        return None, "corrupt_run"
