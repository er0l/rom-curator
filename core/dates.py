"""Normalize provider release dates and validate gamelist year values."""

from datetime import datetime, timezone
import math
import re


def valid_year(value: object) -> int | None:
    """Accept plausible release years, including announced upcoming games."""
    try:
        number = float(value)
        year = int(number)
        return year if number == year and 1970 <= year <= datetime.now(timezone.utc).year + 5 else None
    except (TypeError, ValueError, OverflowError):
        return None


def release_year(value: object) -> int | None:
    """Accept years, ISO/compact dates, and Unix timestamps in seconds or milliseconds."""
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    if re.fullmatch(r'\d{4}', text):
        return valid_year(text)
    if re.match(r'^\d{4}-\d{2}-\d{2}(?:T| |$)', text):
        try:
            return valid_year(datetime.fromisoformat(text.replace('Z', '+00:00')).year)
        except ValueError:
            return None
    if re.fullmatch(r'\d{8}(?:T\d{6})?', text):
        try:
            return valid_year(datetime.strptime(text, '%Y%m%dT%H%M%S' if 'T' in text else '%Y%m%d').year)
        except ValueError:
            return None
    try:
        stamp = float(text)
        if not math.isfinite(stamp):
            return None
        if abs(stamp) >= 100_000_000_000:
            stamp /= 1000
        return valid_year(datetime.fromtimestamp(stamp, timezone.utc).year)
    except (ValueError, OverflowError, OSError):
        return None


def gamelist_year(value: object) -> str | None:
    year = valid_year(value)
    return f'{year:04d}0101T000000' if year is not None else None
