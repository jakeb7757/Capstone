"""Import and verify annual EIA BALANCE and workbook evidence."""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import partial
from itertools import batched
from pathlib import Path

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from gridforecast.models import Authority, AuthorityHour, ImportRun, QualityIssue, SourceArtifact, SourceRecord, SourceRetrieval
from gridforecast.models.electricity import FUEL_GENERATION_SOURCE_FIELDS
from gridforecast.models.provenance import _raw_tree_valid
from gridforecast.models.revisions import CANDIDATE_FIELDS

from .eia_csv import BALANCE_CONTRACT, NUMERIC_CONTRACT, TIMESTAMP_CONVENTION, EIAInputError, json_bytes
from .eia_import import (
    FUEL_PARSER_NAME as DEVELOPMENT_FUEL_PARSER,
    FUEL_NUMERIC_CONTRACT, FUEL_SERIES,
    GENERATION_PARSER_NAME as DEVELOPMENT_GENERATION_PARSER,
    GENERATION_NUMERIC_CONTRACT, GENERATION_SERIES, PARSER_NAME as DEVELOPMENT_PARSER, SERIES,
    _require_top_level_import, _save, _series, _verify_summary,
)
from .eia_study import (
    AUTHORITIES, DEMAND_FIELDS, GENERATION_FIELDS, TARGET_END, TARGET_START, WARMUP_START, _scope,
    read_eia_study_demand, read_eia_study_generation, read_eia_study_sources,
)
from .electricity import CONFLICT_MESSAGE, MWValueError, parse_whole_mw
from .identity import configuration_identity


PARSER_NAME = "eia930-study-demand-forecast"
PARSER_VERSION = "1"
PRODUCTS = {product: (family, model, description) for family, product, _, model, description, _ in SERIES}
GENERATION_PRODUCTS = {
    product: (family, model, description) for family, product, _, model, description, _ in GENERATION_SERIES
}
FUEL_PRODUCTS = {product: (family, model, description) for family, product, _, model, description, _ in FUEL_SERIES}
STUDY_PRODUCTS = PRODUCTS | GENERATION_PRODUCTS | FUEL_PRODUCTS
PERIODS = {"target": (TARGET_START, TARGET_END), "warmup": (WARMUP_START, TARGET_START)}
ONE_HOUR = timedelta(hours=1)
EVIDENCE_BATCH_SIZE = 2000
IMPORT_ISSUE_CODES = (QualityIssue.Code.MISSING, QualityIssue.Code.INVALID_NUMERIC,
                      QualityIssue.Code.UNSUPPORTED_PRECISION, QualityIssue.Code.CONFLICT)


@dataclass(frozen=True)
class StudyImport:
    parser_name: str
    parser_version: str
    dataset: str
    pending_label: str
    required_import: str
    numeric_contract: str
    products: dict
    source_fields: dict
    development_parsers: tuple[str, ...]


GENERATION_IMPORT = StudyImport(
    parser_name="eia930-study-aggregate-generation",
    parser_version="1",
    dataset="eia-study-aggregate-generation",
    pending_label="study aggregate generation",
    required_import="full-study aggregate generation package",
    numeric_contract=GENERATION_NUMERIC_CONTRACT,
    products=GENERATION_PRODUCTS,
    source_fields=GENERATION_FIELDS,
    development_parsers=(DEVELOPMENT_PARSER, DEVELOPMENT_GENERATION_PARSER),
)

FUEL_IMPORT = StudyImport(
    parser_name="eia930-study-fuel-generation",
    parser_version="1",
    dataset="eia-study-fuel-generation",
    pending_label="study fuel generation",
    required_import="full-study fuel generation package",
    numeric_contract=FUEL_NUMERIC_CONTRACT,
    products=FUEL_PRODUCTS,
    source_fields={
        "BALANCE": {product: balance for product, (balance, _) in FUEL_GENERATION_SOURCE_FIELDS.items()},
        "WORKBOOK": {product: workbook for product, (_, workbook) in FUEL_GENERATION_SOURCE_FIELDS.items()},
    },
    development_parsers=(*GENERATION_IMPORT.development_parsers, DEVELOPMENT_FUEL_PARSER),
)


def _demand_import():
    return StudyImport(
        parser_name=PARSER_NAME,
        parser_version=PARSER_VERSION,
        dataset="eia-study-demand-forecast",
        pending_label="study demand",
        required_import="full-study demand and forecast package",
        numeric_contract=NUMERIC_CONTRACT,
        products=PRODUCTS,
        source_fields=DEMAND_FIELDS,
        development_parsers=(DEVELOPMENT_PARSER,),
    )


@dataclass
class Coverage:
    source_rows: int = 0
    hours: set = field(default_factory=set)
    candidates: Counter = field(default_factory=Counter)
    numeric_issues: Counter = field(default_factory=Counter)
    conflicts: set = field(default_factory=set)

    def add(self, other):
        self.source_rows += other.source_rows
        self.hours.update(other.hours)
        self.candidates.update(other.candidates)
        self.numeric_issues.update(other.numeric_issues)
        self.conflicts.update(other.conflicts)

    def counts(self, products):
        return {
            "source_rows": self.source_rows, "represented_hours": len(self.hours),
            "candidates": {product: self.candidates[product] for product in products},
            "numeric_issues": {
                product: {code: count for (key, code), count in self.numeric_issues.items() if product == key}
                for product in products
            },
            "conflicting_keys": len(self.conflicts),
        }


def _configuration(source, study):
    parent, entry = source.parent, source.entry
    return {
        "scope": _scope(),
        "parent_file": parent.name,
        "parent_sha256": entry["acquisition"]["parent_sha256"],
        "source_family": parent.family,
        "source_format": entry["format"],
        "source_fields": study.source_fields[parent.family],
        "numeric_contract": study.numeric_contract,
        "locator_sha256": None if parent.authority else entry["artifacts"][parent.locator_name]["sha256"],
    }


def _source_artifact(identity, path, base_dir, *, create):
    artifact = SourceArtifact.objects.filter(sha256=identity["sha256"]).first()
    if artifact is None:
        if not create:
            raise EIAInputError("reuse_corrupt", "Retained source artifact is absent.")
        resolved = path.resolve() if path else None
        relative = resolved.relative_to(base_dir).as_posix() if resolved and resolved.is_relative_to(base_dir) else ""
        return _save(SourceArtifact(sha256=identity["sha256"], byte_size=identity["byte_size"], storage_path=relative))
    if artifact.byte_size != identity["byte_size"]:
        raise EIAInputError("provenance_conflict", "Retained artifact size disagrees with the source identity.")
    artifact.full_clean()
    return artifact


def _retain_provenance(source, directory, base_dir, *, create):
    parent, entry = source.parent, source.entry
    acquisition = entry["acquisition"]
    identity = {"sha256": acquisition["parent_sha256"], "byte_size": acquisition["parent_byte_size"]}
    original = _source_artifact(identity, None, base_dir, create=create)
    artifacts = {
        name: _source_artifact(metadata, directory / name, base_dir, create=create)
        for name, metadata in entry["artifacts"].items()
    }
    key = {
        "artifact": original, "source_url": acquisition["source_url"],
        "retrieved_at": datetime.fromisoformat(acquisition["retrieved_at_utc"]),
    }
    metadata = {
        "product": "Form EIA-930 balancing authority workbook" if parent.authority else BALANCE_CONTRACT.product,
        "timestamp_convention": "Excel UTC hour ending; interval start = ending - 1 hour"
        if parent.authority else TIMESTAMP_CONVENTION,
        "evidence": {name: acquisition[name] for name in ("saved_metadata_sha256", "http_status", "http_headers")},
    }
    retrieval = SourceRetrieval.objects.filter(**key).first()
    if retrieval is None:
        if not create:
            raise EIAInputError("reuse_corrupt", "Retained acquisition evidence is absent.", parent.name)
        _save(SourceRetrieval(**key, **metadata))
    else:
        retrieval.full_clean()
        if any(getattr(retrieval, name) != value for name, value in metadata.items()):
            raise EIAInputError("provenance_conflict", "Retained acquisition evidence disagrees.", parent.name)
    return artifacts[parent.extract_name]


def _reject_development_database(study):
    if ImportRun.objects.filter(parser_name__in=study.development_parsers).exists():
        raise EIAInputError("development_database", "Use the separate study database with --settings=config.study_settings.")


def _spine_and_series(products, *, create):
    hours, definitions = {}, {}
    for code in AUTHORITIES:
        clock = Authority.OperatingClock.FIXED_EST if code == Authority.Code.MISO else Authority.OperatingClock.CENTRAL
        authority = Authority.objects.filter(code=code).first()
        if authority is None:
            if not create:
                raise EIAInputError("reuse_corrupt", "Retained authority is absent.", code)
            authority = _save(Authority(code=code, name=Authority.Code(code).label, operating_clock=clock))
        authority.full_clean()
        for product, (family, _, description) in products.items():
            definitions[code, product] = _series(authority, family, product, description, create).pk

        hour_keys = AuthorityHour.objects.filter(
            authority=authority, interval_start_utc__gte=WARMUP_START, interval_start_utc__lt=TARGET_END,
        ).values_list("interval_start_utc", "pk")
        retained = dict(hour_keys.iterator())
        # The only new keys come from a UTC clock, independently of source rows.
        expected = {WARMUP_START + index * ONE_HOUR for index in range((TARGET_END - WARMUP_START) // ONE_HOUR)}
        missing = expected - retained.keys()
        if retained.keys() - expected or (missing and not create):
            raise EIAInputError("spine_mismatch", "Retained authority-hour keys disagree with the study spine.", code)
        if missing:
            AuthorityHour.objects.bulk_create([
                AuthorityHour(authority=authority, interval_start_utc=instant) for instant in sorted(missing)
            ])
            retained = dict(hour_keys.iterator())
        hours[code] = retained
    return hours, definitions


def _records(source, run, *, create):
    retained_records = SourceRecord.objects.filter(import_run=run)
    if create:
        records = []
        for row in source.rows:
            if not _raw_tree_valid(row.payload) or not _raw_tree_valid(row.original_locator):
                raise EIAInputError("validation_error", "Raw evidence must have string or null leaves.", row.locator)
            records.append(SourceRecord(import_run=run, locator=row.locator, raw_payload=row.payload,
                                        original_locator=row.original_locator))
        SourceRecord.objects.bulk_create(records)
        return dict(retained_records.values_list("locator", "pk").iterator())

    retained = {
        locator: (pk, payload, original)
        for pk, locator, payload, original in retained_records.values_list(
            "pk", "locator", "raw_payload", "original_locator",
        ).iterator()
    }
    if len(retained) != len(source.rows):
        raise EIAInputError("reuse_corrupt", "Retained raw record counts disagree.", source.parent.name)
    for row in source.rows:
        record = retained.get(row.locator)
        if record is None or record[1:] != (row.payload, row.original_locator):
            raise EIAInputError("reuse_corrupt", "Retained raw evidence or original locator disagrees.", row.locator)
    return {locator: entry[0] for locator, entry in retained.items()}


def _earlier_values(runs, products):
    # Later imports may add evidence. Replay the conflict checks using the evidence
    # that precedes this cohort and then process this cohort in package order.
    earlier = defaultdict(set)
    first_run_id = min(run.pk for run in runs)
    for product, (_, model, _) in products.items():
        values = model.objects.filter(
            series__product=product,
            source_record__import_run_id__lt=first_run_id,
            source_record__import_run__status=ImportRun.Status.SUCCEEDED,
            authority_hour__interval_start_utc__gte=WARMUP_START,
            authority_hour__interval_start_utc__lt=TARGET_END,
        ).values_list("series_id", "authority_hour_id", "value_mw")
        for series, hour, value in values.iterator():
            earlier[product, series, hour].add(value)
    return earlier


def _expected_evidence(source, record_ids, hours, definitions, previous, fields):
    candidates = {product: [] for product in fields}
    issues = []
    coverage = defaultdict(Coverage)
    for row in source.rows:
        period = "target" if row.hour >= TARGET_START else "warmup"
        stats = coverage[period, row.authority]
        stats.source_rows += 1
        stats.hours.add(row.hour)
        hour_id = hours[row.authority][row.hour]
        for product, name in fields.items():
            series_id = definitions[row.authority, product]
            key = (series_id, hour_id, record_ids[row.locator])
            try:
                value = parse_whole_mw(row.payload[name])
            except MWValueError as error:
                issues.append((*key, error.code, f"{name}: {error}"))
                stats.numeric_issues[product, error.code] += 1
                continue
            candidates[product].append((*key, name, value))
            stats.candidates[product] += 1
            earlier = previous[product, series_id, hour_id]
            if earlier - {value}:
                issues.append((*key, QualityIssue.Code.CONFLICT, CONFLICT_MESSAGE))
                stats.conflicts.add((product, row.hour))
            earlier.add(value)
    return candidates, issues, coverage


KEY_FIELDS = ("series_id", "authority_hour_id", "source_record_id")
CANDIDATE_FIELDS_FOR_LOAD = (*KEY_FIELDS, "source_value_field", "value_mw")
ISSUE_FIELDS = (*KEY_FIELDS, "code", "message")


def _bulk_create_evidence(model, fields, rows, **shared_fields):
    for batch in batched(rows, EVIDENCE_BATCH_SIZE):
        model.objects.bulk_create([
            model(**dict(zip(fields, row, strict=True)), **shared_fields) for row in batch
        ])


def _persist_or_verify(run, candidates, issues, *, create):
    related = {"source_record__import_run": run}
    by_model = defaultdict(dict)
    for product, rows in candidates.items():
        _, model, _ = STUDY_PRODUCTS[product]
        by_model[model][product] = rows
    for model, products in by_model.items():
        if create:
            for rows in products.values():
                _bulk_create_evidence(model, CANDIDATE_FIELDS_FOR_LOAD, rows)
            continue
        # All products sharing a candidate table must match together, including empty series.
        missing = {row for rows in products.values() for row in rows}
        actual = model.objects.filter(**related).values_list(*CANDIDATE_FIELDS_FOR_LOAD)
        for row in actual.iterator():
            if row not in missing:
                break
            missing.remove(row)
        else:
            if not missing:
                continue
        locator = f"run:{run.pk}:{','.join(products)}"
        raise EIAInputError("reuse_corrupt", "Retained candidate evidence disagrees.", locator)
    if create:
        _bulk_create_evidence(QualityIssue, ISSUE_FIELDS, issues, created_at=timezone.now())
        return
    actual = QualityIssue.objects.filter(**related, code__in=IMPORT_ISSUE_CODES).values_list(*ISSUE_FIELDS)
    if Counter(actual.iterator()) != Counter(issues):
        raise EIAInputError("reuse_corrupt", "Retained numeric or conflict diagnostics disagree.", f"run:{run.pk}")
    other_models = {model for _, model in CANDIDATE_FIELDS.values()} - by_model.keys()
    if any(model.objects.filter(**related).exists() for model in other_models):
        raise EIAInputError("reuse_corrupt", "Import contains candidates from another family.", f"run:{run.pk}")


def _load_or_verify(sources, runs, study, *, create):
    hours, definitions = _spine_and_series(study.products, create=create)
    previous = _earlier_values(runs, study.products)
    total = defaultdict(Coverage)
    for source, run in zip(sources, runs, strict=True):
        record_ids = _records(source, run, create=create)
        fields = study.source_fields[source.parent.family]
        candidates, issues, coverage = _expected_evidence(source, record_ids, hours, definitions, previous, fields)
        _persist_or_verify(run, candidates, issues, create=create)
        summary = {
            "source_record_count": len(record_ids),
            "by_period": {
                period: {code: coverage[period, code].counts(study.products) for code in AUTHORITIES} for period in PERIODS
            },
        }
        if create:
            run.status = ImportRun.Status.SUCCEEDED
            run.finished_at = timezone.now()
            run.record_count = summary["source_record_count"]
            run.validation_summary = summary
            _save(run)
        else:
            _verify_summary(run, summary)
        for key, stats in coverage.items():
            total[key].add(stats)

    report = {}
    for period, (start, end) in PERIODS.items():
        expected_hours = (end - start) // ONE_HOUR
        report[period] = {}
        for code in AUTHORITIES:
            counts = total[period, code].counts(study.products)
            report[period][code] = {**counts, "expected_hours": expected_hours,
                                    "absent_hours": expected_hours - counts["represented_hours"]}
    return report, hours, definitions


def _find_runs(sources, study):
    planned = []
    for source in sources:
        configuration = _configuration(source, study)
        _, digest = configuration_identity(configuration)
        identity = {"parser_name": study.parser_name, "parser_version": study.parser_version, "configuration_sha256": digest}
        extract_hash = source.entry["artifacts"][source.parent.extract_name]["sha256"]
        run = ImportRun.objects.filter(artifact__sha256=extract_hash, **identity).first()
        if run is not None:
            if json_bytes(run.configuration) != json_bytes(configuration):
                raise EIAInputError("provenance_conflict", "Run configuration disagrees with its digest.", source.parent.name)
            run.full_clean()
            if run.status != ImportRun.Status.SUCCEEDED:
                raise EIAInputError("import_not_reusable", f"Run {run.pk} is {run.status}; inspect before recovery.")
        planned.append((identity, configuration, run))
    return planned


def _verify_replay(sources, runs, study, *, directory, base_dir):
    for source in sources:
        _retain_provenance(source, directory, base_dir, create=False)
    return _load_or_verify(sources, runs, study, create=False)


def verify_study_demand_import(sources, *, directory, base_dir):
    """Verify an already loaded cohort from parsed package sources without writing.

    The caller keeps verification and subsequent evidence reads in one transaction.
    """
    return _verify_study_import(sources, _demand_import(), directory=directory, base_dir=base_dir)


def verify_study_generation_import(sources, *, directory, base_dir):
    """Verify the previously loaded NG cohort without writing."""
    return _verify_study_import(sources, GENERATION_IMPORT, directory=directory, base_dir=base_dir)


def _verify_study_import(sources, study, *, directory, base_dir):
    _reject_development_database(study)
    runs = [run for _, _, run in _find_runs(sources, study)]
    if not runs or any(run is None for run in runs):
        raise EIAInputError("study_import_required", f"Import the {study.required_import} first.")
    _, hours, definitions = _verify_replay(
        sources, runs, study, directory=Path(directory), base_dir=Path(base_dir).resolve(),
    )
    return runs, hours, definitions


def _failure(runs, error):
    code = error.code if isinstance(error, EIAInputError) else (
        "validation_error" if isinstance(error, ValidationError) else "load_error"
    )
    locator = error.locator if isinstance(error, EIAInputError) else ""
    try:
        with transaction.atomic():
            for run in runs:
                run.refresh_from_db()
                run.status = ImportRun.Status.FAILED
                run.finished_at = timezone.now()
                run.validation_summary = {"status": "failed", "error_code": code, "error_locator": locator,
                                          "source_records_committed": 0}
                _save(run)
    except Exception as recording_error:
        raise EIAInputError("failure_recording_unavailable", "Load rolled back; retained runs may remain pending.") from recording_error
    raise EIAInputError(code, "Study load rolled back; inspect the failed runs before recovery.", locator) from error


def import_study_demand(directory, *, base_dir):
    return _import_study(directory, base_dir=base_dir, study=_demand_import(), read_sources=read_eia_study_demand)


def import_study_generation(directory, *, base_dir):
    return _import_study(
        directory, base_dir=base_dir, study=GENERATION_IMPORT, read_sources=read_eia_study_generation,
    )


def import_study_fuel_generation(directory, *, base_dir):
    return _import_study(
        directory, base_dir=base_dir, study=FUEL_IMPORT,
        read_sources=partial(read_eia_study_sources, fields=FUEL_IMPORT.source_fields),
    )


def _import_study(directory, *, base_dir, study, read_sources):
    _require_top_level_import()
    directory = Path(directory)
    base_dir = Path(base_dir).resolve()
    package, sources = read_sources(directory)
    with transaction.atomic():
        _reject_development_database(study)
        planned = _find_runs(sources, study)
        existing = sum(run is not None for _, _, run in planned)
        if 0 < existing < len(sources):
            raise EIAInputError("incomplete_cohort", "Only some study import identities are present; inspect before recovery.")
        create = existing == 0
        if create and ImportRun.objects.filter(parser_name=study.parser_name, status=ImportRun.Status.PENDING).exists():
            raise EIAInputError("import_not_reusable", f"A {study.pending_label} import is pending; inspect it before starting another.")
        if create:
            runs = []
            for source, (identity, configuration, _) in zip(sources, planned, strict=True):
                artifact = _retain_provenance(source, directory, base_dir, create=True)
                runs.append(_save(ImportRun(artifact=artifact, **identity, configuration=configuration,
                                            started_at=timezone.now())))
        else:
            runs = [run for _, _, run in planned]
            coverage, _, _ = _verify_replay(sources, runs, study, directory=directory, base_dir=base_dir)
    if create:
        try:
            with transaction.atomic():
                _reject_development_database(study)
                coverage, _, _ = _load_or_verify(sources, runs, study, create=True)
        except Exception as error:
            _failure(runs, error)
    return {
        "dataset": study.dataset, "status": "succeeded", "reused": not create,
        "manifest_sha256": package["manifest_sha256"], "expected_authority_hours": package["expected_authority_hours"],
        "runs": {source.parent.name: run.pk for source, run in zip(sources, runs, strict=True)},
        "by_period": coverage,
    }
