"""Explicit local revision review and history-derived selection (ADRs 0024 and 0040)."""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from gridforecast.models import (
    AuthorityHour, ImportRun, QualityIssue, SelectionDecision, SeriesDefinition,
)
from gridforecast.models.revisions import CANDIDATE_FIELDS, _valid_evidence_snapshot


def candidate_model(series):
    try:
        return CANDIDATE_FIELDS[series.family][1]
    except KeyError as error:
        raise ValidationError("Unsupported series family.") from error


def evidence_snapshot(*, series, authority_hour):
    """Return IDs for inspection; taking a snapshot does not approve anything."""
    return {
        "candidate_ids": list(candidate_model(series).objects.filter(
            series=series, authority_hour=authority_hour,
        ).order_by("pk").values_list("pk", flat=True)),
        "quality_issue_ids": list(QualityIssue.objects.filter(
            series=series, authority_hour=authority_hour,
        ).order_by("pk").values_list("pk", flat=True)),
    }


@transaction.atomic
def record_decision(*, series, authority_hour, outcome, reviewed_evidence, reason, reviewer, candidate=None):
    """Append one explicitly requested review; never retry/overwrite on conflict."""
    series = SeriesDefinition.objects.get(pk=series.pk)
    authority_hour = AuthorityHour.objects.get(pk=authority_hour.pk)
    series.full_clean()
    authority_hour.full_clean()
    if not _valid_evidence_snapshot(reviewed_evidence) or reviewed_evidence != evidence_snapshot(
        series=series, authority_hour=authority_hour,
    ):
        raise ValidationError({"reviewed_evidence": "Evidence is incomplete, foreign or stale; inspect it again."})
    pointers = {}
    if candidate is not None:
        model = candidate_model(series)
        if not isinstance(candidate, model) or candidate.pk is None:
            raise ValidationError({"candidate": "Supply a retained candidate from this series family."})
        candidate = model.objects.get(pk=candidate.pk)
        candidate.full_clean()
        if candidate.source_record.import_run.status != ImportRun.Status.SUCCEEDED:
            raise ValidationError({"candidate": "Only succeeded logical imports may be selected."})
        field, _ = CANDIDATE_FIELDS[series.family]
        pointers[field] = candidate
    previous = SelectionDecision.objects.filter(series=series, authority_hour=authority_hour).order_by("-sequence").first()
    decision = SelectionDecision(
        series=series, authority_hour=authority_hour,
        sequence=previous.sequence + 1 if previous is not None else 1,
        outcome=outcome, reviewed_evidence=reviewed_evidence,
        reason=reason, reviewer=reviewer, decided_at=timezone.now(), **pointers,
    )
    decision.full_clean()
    decision.save()
    return decision


def current_selection(*, series, authority_hour):
    """Return (candidate_or_none, reason), using only the latest reviewed event.

    Supported evidence is immutable and writes are serialized locally. This is
    not a concurrent/multi-user snapshot API or protection against arbitrary SQL.
    """
    series = SeriesDefinition.objects.get(pk=series.pk)
    authority_hour = AuthorityHour.objects.get(pk=authority_hour.pk)
    if series.authority_id != authority_hour.authority_id:
        raise ValidationError("The hour and series must have the same authority.")
    decision = SelectionDecision.objects.filter(series=series, authority_hour=authority_hour).order_by("-sequence").first()
    if decision is None:
        return None, "no_decision"
    if decision.outcome != SelectionDecision.Outcome.SELECTED:
        return None, decision.outcome
    if decision.reviewed_evidence != evidence_snapshot(series=series, authority_hour=authority_hour):
        return None, "stale_evidence"
    field, _ = CANDIDATE_FIELDS[series.family]
    candidate = getattr(decision, field)
    if candidate is None or candidate.series_id != series.pk or candidate.authority_hour_id != authority_hour.pk:
        return None, "invalid_candidate"
    if candidate.source_record.import_run.status != ImportRun.Status.SUCCEEDED:
        return None, "import_not_succeeded"
    return candidate, "selected"
