"""Small snapshot helpers shared by V2 modules."""

from __future__ import annotations

from decimal import Decimal
from typing import Any


def get(source: Any, key: str, default: Any = None) -> Any:
    if source is None:
        return default
    if isinstance(source, dict):
        return source.get(key, default)
    return getattr(source, key, default)


def nested(source: Any, *keys: str, default: Any = None) -> Any:
    current = source
    for key in keys:
        current = get(current, key, None)
        if current is None:
            return default
    return current


def optional_bool(value: Any) -> bool | None:
    if value is None:
        return None
    return bool(value)


def optional_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def optional_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def optional_decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        return value if isinstance(value, Decimal) else Decimal(str(value))
    except Exception:
        return None


def cfg_get(cfg: Any, *path: str, default: Any = None) -> Any:
    current = cfg
    for key in path:
        if current is None:
            return default
        if isinstance(current, dict):
            current = current.get(key, default if key == path[-1] else None)
        else:
            current = getattr(current, key, default if key == path[-1] else None)
    return default if current is None else current
