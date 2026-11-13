"""Pure, versioned configuration identity under approved ADR-0023."""

import hashlib
import json


def _validate_configuration_value(value):
    if isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, str):
                raise ValueError("Configuration object keys must be strings.")
            _validate_configuration_value(child)
    elif isinstance(value, list):
        for child in value:
            _validate_configuration_value(child)
    elif value is not None and not isinstance(value, (str, bool, int)):
        raise ValueError(
            "Configuration values must be objects, arrays, strings, booleans, "
            "null or integers; use decimal strings for fractional settings."
        )


def configuration_identity(configuration):
    """Return (canonical JSON, SHA-256); reject unsupported input, never coerce.

    Object order is immaterial; array order, value types and Unicode code points
    are material. This function does not discover missing parser inputs.
    """
    if not isinstance(configuration, dict):
        raise ValueError("Configuration must be a top-level object.")
    try:
        _validate_configuration_value(configuration)
        canonical = json.dumps(
            configuration, sort_keys=True, separators=(",", ":"),
            ensure_ascii=True, allow_nan=False,
        )
    except RecursionError as error:
        raise ValueError("Configuration must be a finite JSON tree.") from error
    digest = hashlib.sha256(
        b"gridforecast-config-v1\n" + canonical.encode("ascii")
    ).hexdigest()
    return canonical, digest
