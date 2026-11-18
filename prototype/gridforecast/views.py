"""HTTP delivery of prepared results; ingestion and analysis stay in commands."""

from django.shortcuts import render
from django.views.decorators.http import require_safe

from gridforecast.selectors import reliability_page


@require_safe
def reliability_results(request):
    context = reliability_page()
    return render(request, "gridforecast/reliability.html", context,
                  status=200 if context["available"] else 503)
