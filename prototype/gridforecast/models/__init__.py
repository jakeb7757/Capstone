"""Expose GridForecast models to Django's application registry."""

from .authorities import Authority, AuthorityHour
from .provenance import ImportRun, SourceArtifact, SourceRecord, SourceRetrieval
from .electricity import (
    AggregateGenerationObservation, BilateralInterchangeObservation, DemandObservation, FuelGenerationObservation,
    PublishedForecastObservation, SeriesDefinition, TotalInterchangeObservation,
)
from .revisions import QualityIssue, SelectionDecision
from .weather import WeatherObservation, WeatherStation
from .weather_review import WeatherSelectionDecision
from .weather_proxies import (
    AuthorityWeatherHour, StationHour, WeatherContributor, WeatherProxyDefinition,
    WeatherProxyMembership, WeatherProxyRun,
)
from .analysis import AnalysisHour, AnalysisRun
from .modeling import AvailabilityCheck, ModelRun, Prediction
from .preparation import PreparationState

__all__ = [
    "Authority", "AuthorityHour", "SourceArtifact", "SourceRetrieval", "ImportRun",
    "SourceRecord", "SeriesDefinition", "DemandObservation", "PublishedForecastObservation",
    "AggregateGenerationObservation", "FuelGenerationObservation", "TotalInterchangeObservation",
    "BilateralInterchangeObservation",
    "QualityIssue", "SelectionDecision", "WeatherStation", "WeatherObservation", "WeatherSelectionDecision",
    "WeatherProxyDefinition", "WeatherProxyMembership", "WeatherProxyRun", "StationHour",
    "AuthorityWeatherHour", "WeatherContributor", "AnalysisRun", "AnalysisHour",
    "ModelRun", "AvailabilityCheck", "Prediction", "PreparationState",
]
