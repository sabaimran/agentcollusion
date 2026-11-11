"""Dedupe and type coercion applied to each table before it's written."""

from datetime import datetime, timezone

_FLOATS = {"value"}
_TIMESTAMPS = {"start", "end", "effective", "last_updated"}


def _dedupe(rows):
    """One row per id, keeping the most recently updated. Epic re-sends edited resources."""
    latest = {}
    for row in rows:
        current = latest.get(row["id"])
        if current is None or (row.get("last_updated") or "") >= (current.get("last_updated") or ""):
            latest[row["id"]] = row
    return list(latest.values())


def _utc(value):
    if "T" not in value:
        return value
    return datetime.fromisoformat(value).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _coerce(rows):
    """Blank strings become NULL, lab values become floats, timestamps become UTC."""
    out = []
    for row in rows:
        clean = {}
        for key, value in row.items():
            if isinstance(value, str):
                value = value.strip() or None
            if value is not None and key in _FLOATS:
                value = float(value)
            elif value is not None and key in _TIMESTAMPS:
                value = _utc(value)
            clean[key] = value
        out.append(clean)
    return out
