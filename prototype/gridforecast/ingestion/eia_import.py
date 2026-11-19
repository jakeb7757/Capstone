"""Bounded EIA imports with independent run identities (ADRs 0027/0039/0042/0045/0048)."""

from collections import Counter
from datetime import datetime, timedelta
from functools import partial
from io import BytesIO
from pathlib import Path

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from gridforecast.ingestion.eia_csv import (
    COUNTERPARTY_COLUMN, CSV_CONTRACT, END, INTERCHANGE_CONTRACT, INTERCHANGE_COUNTERPARTIES,
    LOCATOR, NUMERIC_CONTRACT, SCOPE, START, TIME_CONTRACT, EIAInputError, csv_records, json_bytes,
    package_rows, read_package,
)
from gridforecast.ingestion.electricity import CONFLICT_MESSAGE, MWValueError, parse_whole_mw, register_candidate
from gridforecast.ingestion.identity import configuration_identity
from gridforecast.models import (
    AggregateGenerationObservation, Authority, AuthorityHour, BilateralInterchangeObservation, DemandObservation,
    FuelGenerationObservation, ImportRun, PublishedForecastObservation, QualityIssue, SeriesDefinition, SourceArtifact,
    SourceRecord, SourceRetrieval, TotalInterchangeObservation, WeatherObservation,
)
from gridforecast.models.electricity import BILATERAL_INTERCHANGE_FIELD, FUEL_GENERATION_SOURCE_FIELDS


PARSER_NAME = "eia930-balance-slice"
PARSER_VERSION = "1"
GENERATION_PARSER_NAME = "eia930-balance-ng-slice"
GENERATION_PARSER_VERSION = "1"
GENERATION_FIELD = "Net Generation (MW)"
GENERATION_NUMERIC_CONTRACT = "whole-mw-adr0038-v1"
FUEL_PARSER_NAME = "eia930-balance-fuel-slice"
FUEL_PARSER_VERSION = "1"
FUEL_NUMERIC_CONTRACT = "whole-mw-adr0041-v1"
TOTAL_INTERCHANGE_PARSER_NAME = "eia930-balance-ti-slice"
TOTAL_INTERCHANGE_PARSER_VERSION = "1"
TOTAL_INTERCHANGE_FIELD = "Total Interchange (MW)"
TOTAL_INTERCHANGE_NUMERIC_CONTRACT = "whole-mw-adr0044-v1"
BILATERAL_INTERCHANGE_PARSER_NAME = "eia930-interchange-bi-slice"
BILATERAL_INTERCHANGE_PARSER_VERSION = "1"
SERIES = (
    ("demand", "D", "Demand (MW)", DemandObservation,
     "EIA Form 930 reported demand (D), MW.", "demand_candidates"),
    ("published_forecast", "DF", "Demand Forecast (MW)", PublishedForecastObservation,
     "EIA Form 930 archived published demand forecast (DF), MW; issue time unknown.", "forecast_candidates"),
)
GENERATION_SERIES = (
    ("aggregate_generation", "NG", GENERATION_FIELD, AggregateGenerationObservation,
     "EIA Form 930 reported aggregate net generation (NG), MW.", "aggregate_generation_candidates"),
)
FUEL_SERIES = tuple(
    (SeriesDefinition.Family.FUEL_GENERATION, product, balance_field, FuelGenerationObservation,
     f"EIA Form 930 reported {balance_field}, MW.", "fuel_generation_candidates")
    for product, (balance_field, _) in FUEL_GENERATION_SOURCE_FIELDS.items()
)
TOTAL_INTERCHANGE_SERIES = (
    (SeriesDefinition.Family.TOTAL_INTERCHANGE, "TI", TOTAL_INTERCHANGE_FIELD, TotalInterchangeObservation,
     "EIA Form 930 reported total interchange (TI), MW.", "total_interchange_candidates"),
)


def _save(instance):
    instance.full_clean()
    instance.save()
    return instance


def _artifact(identity, storage_path=""):
    artifact = SourceArtifact.objects.filter(sha256=identity["sha256"]).first()
    if artifact is None:
        return _save(SourceArtifact(**identity, storage_path=storage_path))
    if artifact.byte_size != identity["byte_size"]:
        raise EIAInputError("provenance_conflict", "Retained artifact size disagrees with its source identity.")
    artifact.full_clean()
    return artifact


def _provenance(package, base_dir):
    parent = _artifact(package.manifest["parent"])
    try:
        storage_path = package.source_path.resolve().relative_to(Path(base_dir).resolve()).as_posix()
    except ValueError:
        storage_path = ""
    extract = _artifact({key: package.manifest["extract"][key] for key in ("sha256", "byte_size")}, storage_path)
    metadata = package.retrieval
    key = dict(artifact=parent, source_url=metadata["source_url"],
               retrieved_at=datetime.fromisoformat(metadata["retrieved_at_utc"]))
    evidence = {
        "retrieval_sidecar_sha256": package.retrieval_sha256,
        "saved_metadata_sha256": metadata["saved_metadata_sha256"],
        "http_status": metadata["http_status"], "http_headers": metadata["http_headers"],
    }
    retrieval = SourceRetrieval.objects.filter(**key).first()
    if retrieval is None:
        _save(SourceRetrieval(**key, product=metadata["product"],
                              timestamp_convention=metadata["timestamp_convention"], evidence=evidence))
    elif (retrieval.product != metadata["product"] or retrieval.timestamp_convention != metadata["timestamp_convention"]
          or json_bytes(retrieval.evidence) != json_bytes(evidence)):
        raise EIAInputError("provenance_conflict", "Retained acquisition evidence disagrees; nothing replaced.")
    else:
        retrieval.full_clean()
    return parent, extract


def _authority(create):
    authority = Authority.objects.filter(code="SWPP").first()
    if authority is None:
        if not create:
            raise EIAInputError("reuse_corrupt", "Retained authority is absent.")
        authority = _save(Authority(code="SWPP", name="Southwest Power Pool", operating_clock="America/Chicago"))
    authority.full_clean()
    return authority


def _series(authority, family, product, description, create, *, counterparty=""):
    key = dict(authority=authority, family=family, product=product, counterparty_code=counterparty)
    series = SeriesDefinition.objects.filter(**key).first()
    if series is None:
        if not create:
            raise EIAInputError("reuse_corrupt", "Retained series definition is absent.")
        return _save(SeriesDefinition(**key, units="MW", description=description))
    if series.units != "MW" or series.description != description:
        raise EIAInputError("definition_conflict", "Existing series definition is incompatible; nothing rewritten.")
    series.full_clean()
    return series


def _hours(authority, create):
    hours = {hour.interval_start_utc: hour for hour in AuthorityHour.objects.filter(
        authority=authority, interval_start_utc__gte=START, interval_start_utc__lt=END,
    )}
    expected = {START + timedelta(hours=index) for index in range(168)}
    if set(hours) - expected:
        raise EIAInputError("definition_conflict", "Existing target spine contains an invalid off-hour key.")
    for instant in sorted(expected):
        if instant not in hours:
            if not create:
                raise EIAInputError("reuse_corrupt", "Retained expected-hour spine is incomplete.")
            hours[instant] = _save(AuthorityHour(authority=authority, interval_start_utc=instant))
        hours[instant].full_clean()
    return hours


def _base_summary(run, parent, extract):
    return {
        "dataset": "development-slice", "status": "succeeded", "reused": False, "run_id": run.pk,
        "parent_artifact_id": parent.pk, "parent_sha256": parent.sha256,
        "extract_artifact_id": extract.pk, "extract_sha256": extract.sha256,
        "expected_hours": 168, "selection_policy": "no automatic selection",
    }


def _source_record(run, payload, locator, original_locator, create):
    if create:
        return _save(SourceRecord(import_run=run, locator=locator, raw_payload=payload, original_locator=original_locator))
    record = SourceRecord.objects.filter(import_run=run, locator=locator).first()
    if (record is None or json_bytes(record.raw_payload) != json_bytes(payload)
            or json_bytes(record.original_locator) != json_bytes(original_locator)):
        raise EIAInputError("reuse_corrupt", "Retained raw record or locator disagrees with the package.", locator)
    record.full_clean()
    return record


def _candidate(model, series, hour, record, field, create):
    key = dict(series=series, authority_hour=hour, source_record=record)
    if create:
        register_candidate(**key, source_value_field=field)
    candidate = model.objects.filter(**key).first()
    try:
        value = parse_whole_mw(record.raw_payload[field])
    except MWValueError as error:
        if candidate is not None or not QualityIssue.objects.filter(
            **key, code=error.code, message=f"{field}: {error}",
        ).exists():
            raise EIAInputError("reuse_corrupt", "Expected numeric-rejection evidence is absent or contradictory.", record.locator)
        return None, error.code
    if candidate is None or candidate.source_value_field != field or candidate.value_mw != value:
        raise EIAInputError("reuse_corrupt", "Retained numeric candidate disagrees with its source.", record.locator)
    candidate.full_clean()
    return candidate, None


def _utc_stamps(instants):
    return [instant.isoformat().replace("+00:00", "Z") for instant in sorted(instants)]


def _verify_summary(run, summary):
    if run.record_count != summary["source_record_count"] or json_bytes(run.validation_summary) != json_bytes(summary):
        raise EIAInputError("reuse_corrupt", "Retained original summary disagrees with the declared load.")
    return dict(run.validation_summary, reused=True)


def _load_or_verify(package, run, parent, extract, *, series_specs, create):
    authority = _authority(create)
    definitions = {
        product: _series(authority, family, product, description, create)
        for family, product, _, _, description, _ in series_specs
    }
    hours = _hours(authority, create)
    represented, source_ids = set(), set()
    candidate_ids = {model: set() for _, _, _, model, _, _ in series_specs}
    candidate_counts = dict.fromkeys(definitions, 0)
    blank_counts = dict.fromkeys(definitions, 0)
    invalid = Counter()
    conflicts = set()
    for instant, payload, locator, original_locator in package_rows(package):
        record = _source_record(run, payload, locator, original_locator, create)
        source_ids.add(record.pk)
        represented.add(instant)
        hour = hours[instant]
        for _, product, field, model, _, _ in series_specs:
            series = definitions[product]
            candidate, issue_code = _candidate(model, series, hour, record, field, create)
            if issue_code:
                invalid[issue_code] += 1
                if issue_code == QualityIssue.Code.MISSING:
                    blank_counts[product] += 1
            else:
                candidate_ids[model].add(candidate.pk)
                candidate_counts[product] += 1
                if create and model.objects.filter(series=series, authority_hour=hour).exclude(value_mw=candidate.value_mw).exists():
                    conflicts.add((series.pk, hour.pk))
    if set(SourceRecord.objects.filter(import_run=run).values_list("pk", flat=True)) != source_ids:
        raise EIAInputError("reuse_corrupt", "Logical import has extra or missing source records.")
    for model, expected_ids in candidate_ids.items():
        if set(model.objects.filter(source_record__import_run=run).values_list("pk", flat=True)) != expected_ids:
            raise EIAInputError("reuse_corrupt", "Logical import has extra or missing typed candidates.")
    if "NG" in definitions and (
        DemandObservation.objects.filter(source_record__import_run=run).exists()
        or PublishedForecastObservation.objects.filter(source_record__import_run=run).exists()
    ):
        raise EIAInputError("reuse_corrupt", "Generation import contains demand or forecast candidates.")
    if FuelGenerationObservation in candidate_ids and any(
        model.objects.filter(source_record__import_run=run).exists()
        for model in (DemandObservation, PublishedForecastObservation, AggregateGenerationObservation)
    ):
        raise EIAInputError("reuse_corrupt", "Fuel import contains candidates from another observation family.")
    if TotalInterchangeObservation in candidate_ids and any(
        model.objects.filter(source_record__import_run=run).exists()
        for model in (DemandObservation, PublishedForecastObservation, AggregateGenerationObservation,
                      FuelGenerationObservation)
    ):
        raise EIAInputError("reuse_corrupt", "Total interchange import contains candidates from another observation family.")
    summary = _base_summary(run, parent, extract)
    summary.update(
        source_record_count=len(source_ids), represented_hours=len(represented),
        absent_utc_hours=_utc_stamps(set(hours) - represented),
        numeric_issue_counts=dict(sorted(invalid.items())),
    )
    counts_by_key = Counter()
    for _, product, _, _, _, count_key in series_specs:
        counts_by_key[count_key] += candidate_counts[product]
    summary.update(counts_by_key)
    if FuelGenerationObservation in candidate_ids:
        summary.update(fuel_candidates_by_product=candidate_counts, fuel_blank_counts_by_product=blank_counts)
    if create:
        summary["conflicting_key_count"] = len(conflicts)
        return summary
    stored = run.validation_summary
    # Conflict count describes the original load, not later legitimate evidence.
    conflict_count = stored.get("conflicting_key_count") if isinstance(stored, dict) else None
    if type(conflict_count) is not int or not 0 <= conflict_count <= len(hours) * len(definitions):
        raise EIAInputError("reuse_corrupt", "Retained original summary is invalid.")
    summary["conflicting_key_count"] = conflict_count
    return _verify_summary(run, summary)


def _load_or_verify_bilateral(package, run, parent, extract, *, create):
    authority = _authority(create)
    hours = _hours(authority, create)
    series = {
        code: _series(authority, SeriesDefinition.Family.BILATERAL_INTERCHANGE, "BI",
                      "Reported bilateral interchange", create, counterparty=code)
        for code in INTERCHANGE_COUNTERPARTIES
    }
    represented = {code: set() for code in series}
    row_counts = dict.fromkeys(series, 0)
    candidate_counts = dict.fromkeys(series, 0)
    issues = {code: Counter() for code in series}
    source_ids, candidate_ids = set(), set()
    for instant, payload, locator, original_locator in package_rows(package):
        counterparty = payload[COUNTERPARTY_COLUMN]
        record = _source_record(run, payload, locator, original_locator, create)
        source_ids.add(record.pk)
        represented[counterparty].add(instant)
        row_counts[counterparty] += 1
        candidate, issue_code = _candidate(
            BilateralInterchangeObservation, series[counterparty], hours[instant], record,
            BILATERAL_INTERCHANGE_FIELD, create,
        )
        if issue_code:
            issues[counterparty][issue_code] += 1
        else:
            candidate_ids.add(candidate.pk)
            candidate_counts[counterparty] += 1

    if set(SourceRecord.objects.filter(import_run=run).values_list("pk", flat=True)) != source_ids:
        raise EIAInputError("reuse_corrupt", "Logical import has extra or missing source records.")
    run_candidates = BilateralInterchangeObservation.objects.filter(source_record__import_run=run)
    if set(run_candidates.values_list("pk", flat=True)) != candidate_ids:
        raise EIAInputError("reuse_corrupt", "Logical import has extra or missing bilateral candidates.")
    if any(model.objects.filter(source_record__import_run=run).exists() for model in (
        DemandObservation, PublishedForecastObservation, AggregateGenerationObservation, FuelGenerationObservation,
        TotalInterchangeObservation, WeatherObservation,
    )):
        raise EIAInputError("reuse_corrupt", "Bilateral import contains candidates from another observation family.")

    # A conflict issue belongs to the row that introduced the disagreement. Later runs have their own rows.
    conflict_issues = QualityIssue.objects.filter(
        source_record__import_run=run, code=QualityIssue.Code.CONFLICT, message=CONFLICT_MESSAGE,
    )
    conflict_keys = set(conflict_issues.values_list("series_id", "authority_hour_id"))
    all_represented = set().union(*represented.values())
    summary = _base_summary(run, parent, extract)
    summary.update(
        source_record_count=len(source_ids),
        represented_hours=len(all_represented),
        absent_utc_hours=_utc_stamps(set(hours) - all_represented),
        expected_counterparty_hours=len(hours) * len(series),
        represented_counterparty_hours=sum(map(len, represented.values())),
        bilateral_interchange_candidates=len(candidate_ids),
        numeric_issue_counts=dict(sorted(sum(issues.values(), Counter()).items())),
        conflicting_key_count=len(conflict_keys),
        counterparties={
            code: {
                "source_record_count": row_counts[code],
                "represented_hours": len(represented[code]),
                "absent_utc_hours": _utc_stamps(set(hours) - represented[code]),
                "bilateral_interchange_candidates": candidate_counts[code],
                "numeric_issue_counts": dict(sorted(issues[code].items())),
            }
            for code in series
        },
    )
    return summary if create else _verify_summary(run, summary)


def import_slice(source, manifest, retrieval, *, base_dir):
    """Import the original demand and archived forecast slice."""
    return _import_slice(source, manifest, retrieval, base_dir=base_dir)


def import_generation_slice(source, manifest, retrieval, *, base_dir):
    """Import reported aggregate generation under its own logical identity."""
    return _import_slice(source, manifest, retrieval, base_dir=base_dir, family=SeriesDefinition.Family.AGGREGATE_GENERATION)


def import_fuel_generation_slice(source, manifest, retrieval, *, base_dir):
    """Import reported generation by fuel under its own logical identity."""
    return _import_slice(source, manifest, retrieval, base_dir=base_dir, family=SeriesDefinition.Family.FUEL_GENERATION)


def import_total_interchange_slice(source, manifest, retrieval, *, base_dir):
    """Import reported total interchange under its own logical identity."""
    return _import_slice(source, manifest, retrieval, base_dir=base_dir, family=SeriesDefinition.Family.TOTAL_INTERCHANGE)


def import_bilateral_interchange_slice(source, manifest, retrieval, *, base_dir):
    """Import reported SWPP neighbor flows from the bounded INTERCHANGE package."""
    _require_top_level_import()
    package = read_package(source, manifest, retrieval, contract=INTERCHANGE_CONTRACT)
    _verify_extract_header(package)
    configuration = {
        "scope": package.manifest["scope"],
        "record_manifest_sha256": package.manifest_sha256,
        "parent_sha256": package.manifest["parent"]["sha256"],
        "csv_contract": CSV_CONTRACT,
        "locator_contract": INTERCHANGE_CONTRACT.locator,
        "time_contract": TIME_CONTRACT,
        "numeric_contract": INTERCHANGE_CONTRACT.numeric_contract,
        "product": "BI",
        "source_value_field": BILATERAL_INTERCHANGE_FIELD,
    }
    return _execute_import(
        package, base_dir, BILATERAL_INTERCHANGE_PARSER_NAME, BILATERAL_INTERCHANGE_PARSER_VERSION,
        configuration, _load_or_verify_bilateral,
    )


def _verify_extract_header(package):
    first_record = next(csv_records(BytesIO(package.csv_bytes)), None)
    if first_record is None or first_record[1] != package.manifest["csv"]["header"]:
        raise EIAInputError("csv_header", "Extract header disagrees with the record manifest.")


def _require_top_level_import():
    if transaction.get_connection().in_atomic_block:
        raise EIAInputError("outer_transaction", "Run the import executor outside an enclosing transaction.")


def _import_slice(source, manifest, retrieval, *, base_dir, family=None):
    _require_top_level_import()
    package = read_package(source, manifest, retrieval)
    configuration = {
        "scope": dict(SCOPE), "record_manifest_sha256": package.manifest_sha256,
        "parent_sha256": package.manifest["parent"]["sha256"], "csv_contract": CSV_CONTRACT,
        "locator_contract": LOCATOR, "time_contract": TIME_CONTRACT, "numeric_contract": NUMERIC_CONTRACT,
    }
    if family == SeriesDefinition.Family.FUEL_GENERATION:
        source_fields = {product: field for _, product, field, _, _, _ in FUEL_SERIES}
        header = package.manifest["csv"]["header"]
        missing = [field for field in source_fields.values() if field not in header]
        if missing:
            raise EIAInputError("csv_header", f"CSV requires reported fuel columns: {', '.join(missing)}.")
        _verify_extract_header(package)
        configuration.update(source_value_fields=source_fields, numeric_contract=FUEL_NUMERIC_CONTRACT)
        parser_name, parser_version, series_specs = FUEL_PARSER_NAME, FUEL_PARSER_VERSION, FUEL_SERIES
    elif family == SeriesDefinition.Family.TOTAL_INTERCHANGE:
        if TOTAL_INTERCHANGE_FIELD not in package.manifest["csv"]["header"]:
            raise EIAInputError("csv_header", f"CSV requires the reported {TOTAL_INTERCHANGE_FIELD} column.")
        _verify_extract_header(package)
        configuration.update(product="TI", source_value_field=TOTAL_INTERCHANGE_FIELD,
                             numeric_contract=TOTAL_INTERCHANGE_NUMERIC_CONTRACT)
        parser_name = TOTAL_INTERCHANGE_PARSER_NAME
        parser_version = TOTAL_INTERCHANGE_PARSER_VERSION
        series_specs = TOTAL_INTERCHANGE_SERIES
    elif family == SeriesDefinition.Family.AGGREGATE_GENERATION:
        if GENERATION_FIELD not in package.manifest["csv"]["header"]:
            raise EIAInputError("csv_header", f"CSV requires the reported {GENERATION_FIELD} column.")
        configuration.update(product="NG", source_value_field=GENERATION_FIELD,
                             numeric_contract=GENERATION_NUMERIC_CONTRACT)
        parser_name, parser_version, series_specs = GENERATION_PARSER_NAME, GENERATION_PARSER_VERSION, GENERATION_SERIES
    else:
        parser_name, parser_version, series_specs = PARSER_NAME, PARSER_VERSION, SERIES
    return _execute_import(
        package, base_dir, parser_name, parser_version, configuration,
        partial(_load_or_verify, series_specs=series_specs),
    )


def _execute_import(package, base_dir, parser_name, parser_version, configuration, load_or_verify):
    """Keep the pending record durable across failures in the atomic load."""
    _, digest = configuration_identity(configuration)
    with transaction.atomic():
        parent, extract = _provenance(package, base_dir)
        identity = dict(artifact=extract, parser_name=parser_name, parser_version=parser_version,
                        configuration_sha256=digest)
        run = ImportRun.objects.filter(**identity).first()
        if run is not None:
            if json_bytes(run.configuration) != json_bytes(configuration):
                raise EIAInputError("provenance_conflict", "Retained configuration contradicts its digest.")
            run.full_clean()
            if run.status != ImportRun.Status.SUCCEEDED:
                raise EIAInputError("import_not_reusable", f"Logical run {run.pk} is {run.status}; inspect it; no automatic retry.")
            return load_or_verify(package, run, parent, extract, create=False)
        run = _save(ImportRun(**identity, configuration=configuration, status=ImportRun.Status.PENDING,
                              started_at=timezone.now()))
    try:
        with transaction.atomic():
            summary = load_or_verify(package, run, parent, extract, create=True)
            run.status = ImportRun.Status.SUCCEEDED
            run.finished_at = timezone.now()
            run.record_count = summary["source_record_count"]
            run.validation_summary = summary
            _save(run)
            return summary
    except Exception as error:
        code = error.code if isinstance(error, EIAInputError) else (
            "validation_error" if isinstance(error, ValidationError) else "load_error"
        )
        locator = error.locator if isinstance(error, EIAInputError) else ""
        try:
            with transaction.atomic():
                run.refresh_from_db()
                run.status = ImportRun.Status.FAILED
                run.finished_at = timezone.now()
                run.record_count = 0
                run.validation_summary = {"status": "failed", "error_code": code, "error_locator": locator,
                                          "source_records_committed": 0}
                _save(run)
        except Exception as recording_error:
            raise EIAInputError("failure_recording_unavailable", "Load rolled back; retained run may remain pending.") from recording_error
        raise EIAInputError(code, f"Logical run {run.pk} failed; new load data rolled back; inspect before recovery.", locator) from error
