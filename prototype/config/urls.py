"""Local read-only reliability, chart, and single-hour trace routes."""

from django.urls import path

from gridforecast.views import (
    hour_trace_detail, hour_trace_lookup, reliability_chart, reliability_results, study_models,
)


urlpatterns = [
    path("", reliability_results, name="reliability-results"),
    path("charts/<slug:chart_name>.png", reliability_chart, name="reliability-chart"),
    path("trace/", hour_trace_lookup, name="hour-trace-lookup"),
    path("trace/<str:authority>/<str:utc_hour>/", hour_trace_detail, name="hour-trace-detail"),
    path("models/", study_models, name="study-models"),
]
