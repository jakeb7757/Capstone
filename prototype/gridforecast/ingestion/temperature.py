"""Exact source-temperature encoding, separate from weather QC (ADR-0032)."""

import re


def parse_temperature_tenths(token):
    """Return (integer tenths Celsius or None, diagnostic), without rounding.

    Only original decimal text is interpreted. None is helper-level missingness;
    a raw PSV record must still contain every required column as a string.
    """
    if token is None:
        return None, "missing"
    if not isinstance(token, str):
        return None, "invalid_numeric"
    text = token.strip(" \t\n\r\v\f")
    if not text:
        return None, "missing"
    match = re.fullmatch(r"([+-]?)([0-9]+)(?:\.([0-9]+))?", text)
    if match is None:
        return None, "invalid_numeric"
    sign, whole, fraction = match.groups()
    fraction = fraction or "0"
    if any(digit != "0" for digit in fraction[1:]):
        return None, "unsupported_precision"

    # Bound the significant digits before int(), even for enormous source tokens.
    magnitude = (whole.lstrip("0") + fraction[0]).lstrip("0") or "0"
    limit = "9223372036854775808" if sign == "-" else "9223372036854775807"
    if len(magnitude) > len(limit) or len(magnitude) == len(limit) and magnitude > limit:
        return None, "out_of_range"
    value = int(magnitude)
    return (-value if sign == "-" else value), "valid"
