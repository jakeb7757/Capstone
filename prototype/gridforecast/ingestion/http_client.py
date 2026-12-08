"""Shared strict HTTPS client with host allow-listing, bounded retries, and secret redaction (ADR-0063)."""

from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
import re
import time
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import requests


EIA_ALLOWED_HOSTS = frozenset({"api.eia.gov"})
NOAA_ALLOWED_HOSTS = frozenset({"www.ncei.noaa.gov", "ncei.noaa.gov"})
DEFAULT_TIMEOUT = (10, 60)
DEFAULT_MAX_RETRIES = 4
DEFAULT_MAX_RETRY_AFTER_SECONDS = 30.0
DEFAULT_MAX_RESPONSE_BYTES = 100 * 1024 * 1024
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
REDIRECT_STATUS_CODES = frozenset({301, 302, 303, 307, 308})
PUBLIC_RESPONSE_HEADERS = ("Content-Type", "Content-Length", "Last-Modified", "ETag", "Date", "Retry-After")
_CHUNK_BYTES = 65536
_SECRET_QUERY_RE = re.compile(r"([?&]api_key=)[^&\s\"'<>]+", re.IGNORECASE)


class HTTPClientError(ValueError):
    """Fail-closed HTTPS acquisition error with redacted public diagnostics."""

    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


@dataclass(frozen=True)
class FetchResponse:
    source_url: str
    final_url: str
    requested_at_utc: datetime
    completed_at_utc: datetime
    http_status: int
    http_headers: dict[str, str]
    body: bytes
    sha256: str
    byte_size: int


def redact_text(text, *, secret_values=()):
    """Remove api_key query parameters and literal secret tokens from diagnostic text."""
    if not isinstance(text, str):
        return ""
    cleaned = _SECRET_QUERY_RE.sub(r"\1[REDACTED]", text)
    for secret in secret_values:
        if isinstance(secret, str) and secret:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    return cleaned


def redact_url(url, *, secret_params=("api_key",), secret_values=()):
    """Strip secret query parameters and any literal secret values from a URL."""
    if not isinstance(url, str):
        return ""
    hidden = {name.lower() for name in secret_params}
    try:
        parsed = urlsplit(url)
        query_items = [
            (key, value)
            for key, value in parse_qsl(parsed.query, keep_blank_values=True)
            if key.lower() not in hidden
        ]
        rebuilt = urlunsplit((
            parsed.scheme,
            parsed.netloc,
            parsed.path,
            urlencode(query_items, doseq=True),
            "",
        ))
    except ValueError:
        rebuilt = url
    return redact_text(rebuilt, secret_values=secret_values)


def _format_public_url(base_url, params, *, secret_params=("api_key",), secret_values=()):
    hidden = {name.lower() for name in secret_params}
    parsed = urlsplit(base_url)
    existing = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if key.lower() not in hidden
    ]
    if isinstance(params, dict):
        param_pairs = list(params.items())
    elif params:
        param_pairs = list(params)
    else:
        param_pairs = []
    for key, value in param_pairs:
        if str(key).lower() in hidden:
            continue
        if isinstance(value, (list, tuple)):
            for item in value:
                existing.append((str(key), str(item)))
        else:
            existing.append((str(key), str(value)))
    rebuilt = urlunsplit((
        parsed.scheme,
        parsed.netloc,
        parsed.path,
        urlencode(existing, doseq=True),
        "",
    ))
    return redact_text(rebuilt, secret_values=secret_values)


def validate_https_url(url, *, allowed_hosts):
    """Require an official public HTTPS URL without userinfo or non-443 ports."""
    if not isinstance(url, str) or not url.strip():
        raise HTTPClientError("disallowed_url", "URL must be a nonblank HTTPS address.")
    try:
        parsed = urlsplit(url)
    except ValueError as error:
        raise HTTPClientError("disallowed_url", "URL cannot be parsed.") from error
    hostname = (parsed.hostname or "").lower()
    if (
        parsed.scheme.lower() != "https"
        or hostname not in {host.lower() for host in allowed_hosts}
        or parsed.username
        or parsed.password
        or parsed.port not in (None, 443)
    ):
        raise HTTPClientError(
            "disallowed_url",
            f"Refusing non-allowlisted or non-HTTPS URL host {hostname or '<empty>'!r}.",
        )
    return parsed


def _retry_delay(response, attempt):
    if response is not None:
        raw_retry = response.headers.get("Retry-After")
        if raw_retry is not None:
            try:
                parsed = float(str(raw_retry).strip())
            except ValueError:
                parsed = None
            if parsed is not None and parsed >= 0:
                return min(parsed, DEFAULT_MAX_RETRY_AFTER_SECONDS)
    return float(min(2 ** attempt, 16))


def _public_headers(raw_headers):
    lookup = {str(key).lower(): str(value) for key, value in dict(raw_headers).items()}
    result = {}
    for canonical in PUBLIC_RESPONSE_HEADERS:
        val = lookup.get(canonical.lower())
        if val is not None:
            result[canonical] = val
    return result


def _read_bounded_body(response, max_bytes):
    chunks = []
    total = 0
    for chunk in response.iter_content(chunk_size=_CHUNK_BYTES):
        if not chunk:
            continue
        total += len(chunk)
        if total > max_bytes:
            raise HTTPClientError(
                "response_too_large",
                f"HTTPS response exceeded maximum allowed {max_bytes} bytes.",
            )
        chunks.append(chunk)
    return b"".join(chunks)


def fetch_https(
    url,
    *,
    allowed_hosts,
    params=None,
    allow_redirects=False,
    max_redirects=3,
    timeout=DEFAULT_TIMEOUT,
    max_retries=DEFAULT_MAX_RETRIES,
    max_bytes=DEFAULT_MAX_RESPONSE_BYTES,
    secret_values=(),
    session=None,
    sleep_fn=time.sleep,
):
    """Execute one bounded, TLS-verified HTTPS GET with retry/redirect/redaction guardrails."""
    validate_https_url(url, allowed_hosts=allowed_hosts)
    source_url = _format_public_url(url, params, secret_values=secret_values)
    own_session = session is None
    active_session = requests.Session() if own_session else session

    try:
        for attempt in range(max_retries + 1):
            requested_at = datetime.now(UTC)
            current_url = url
            current_params = params
            redirects_followed = 0

            try:
                while True:
                    response = active_session.get(
                        current_url,
                        params=current_params,
                        timeout=timeout,
                        verify=True,
                        allow_redirects=False,
                        stream=True,
                    )
                    try:
                        status_code = int(response.status_code)
                        if status_code in REDIRECT_STATUS_CODES:
                            if not allow_redirects:
                                raise HTTPClientError(
                                    "redirect_blocked",
                                    f"Blocked HTTP {status_code} redirect from {redact_url(current_url, secret_values=secret_values)}.",
                                )
                            if redirects_followed >= max_redirects:
                                raise HTTPClientError(
                                    "too_many_redirects",
                                    f"Exceeded maximum {max_redirects} redirects for {source_url}.",
                                )
                            location = response.headers.get("Location")
                            if not location:
                                raise HTTPClientError(
                                    "redirect_blocked",
                                    f"Redirect HTTP {status_code} missing Location header for {source_url}.",
                                )
                            next_url = urljoin(current_url, str(location))
                            validate_https_url(next_url, allowed_hosts=allowed_hosts)
                            current_url = next_url
                            current_params = None
                            redirects_followed += 1
                            continue

                        if status_code in RETRYABLE_STATUS_CODES:
                            if attempt < max_retries:
                                delay = _retry_delay(response, attempt)
                                sleep_fn(delay)
                                break
                            raise HTTPClientError(
                                "http_status_error",
                                f"HTTP {status_code} persisted after {max_retries + 1} attempts for {source_url}.",
                            )

                        if status_code != 200:
                            raise HTTPClientError(
                                "http_status_error",
                                f"HTTP {status_code} returned for {source_url}.",
                            )

                        body = _read_bounded_body(response, max_bytes)
                        completed_at = datetime.now(UTC)
                        final_url = redact_url(
                            getattr(response, "url", None) or current_url,
                            secret_values=secret_values,
                        )
                        return FetchResponse(
                            source_url=source_url,
                            final_url=final_url,
                            requested_at_utc=requested_at,
                            completed_at_utc=completed_at,
                            http_status=status_code,
                            http_headers=_public_headers(response.headers),
                            body=body,
                            sha256=hashlib.sha256(body).hexdigest(),
                            byte_size=len(body),
                        )
                    finally:
                        response.close()
            except HTTPClientError:
                raise
            except requests.RequestException as error:
                if attempt < max_retries:
                    sleep_fn(_retry_delay(None, attempt))
                    continue
                detail = redact_text(str(error), secret_values=secret_values)
                raise HTTPClientError(
                    "network_error",
                    f"HTTPS request failed for {source_url}: {detail}",
                ) from error
    finally:
        if own_session:
            active_session.close()
