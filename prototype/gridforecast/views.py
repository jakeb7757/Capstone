"""HTTP delivery of prepared results; ingestion and analysis stay in commands."""

from django.conf import settings
from django.http import HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_safe

from gridforecast.charts import render_reliability_chart
from gridforecast.selectors import (
    hour_trace_lookup_page, hour_trace_page, reliability_page, study_chart_data,
    study_dashboard_page, study_models_page,
)


@require_safe
def reliability_results(request):
    if getattr(settings, "GRIDFORECAST_DASHBOARD_MODE", "slice") == "study":
        context = study_dashboard_page(request.GET)
        return render(
            request,
            "gridforecast/study_dashboard.html",
            context,
            status=context["status"],
        )
    context = reliability_page()
    return render(
        request,
        "gridforecast/reliability.html",
        context,
        status=200 if context["available"] else 503,
    )


@require_safe
def reliability_chart(request, chart_name):
    result = study_chart_data(chart_name, request.GET)
    status = result["status"]
    if status != 200:
        return HttpResponse(
            result["message"],
            status=status,
            content_type="text/plain; charset=utf-8",
            headers={"Cache-Control": "no-store"},
        )
    png_bytes = render_reliability_chart(chart_name, result["payload"])
    return HttpResponse(
        png_bytes,
        content_type="image/png",
        headers={"Cache-Control": "no-store"},
    )


@require_safe
def hour_trace_lookup(request):
    context = hour_trace_lookup_page(request.GET)
    return render(
        request,
        "gridforecast/hour_trace.html",
        context,
        status=context["status"],
    )


@require_safe
def hour_trace_detail(request, authority, utc_hour):
    context = hour_trace_page(authority, utc_hour)
    return render(
        request,
        "gridforecast/hour_trace.html",
        context,
        status=context["status"],
    )


@require_safe
def study_models(request):
    context = study_models_page()
    return render(
        request,
        "gridforecast/study_models.html",
        context,
        status=context["status"],
    )
