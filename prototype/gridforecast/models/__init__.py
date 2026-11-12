"""Expose GridForecast models to Django's application registry."""

from .authorities import Authority, AuthorityHour

__all__ = ["Authority", "AuthorityHour"]
