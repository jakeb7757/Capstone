"""Local, read-only first-slice results."""

from django.urls import path

from gridforecast.views import reliability_results


urlpatterns = [path("", reliability_results, name="reliability-results")]
