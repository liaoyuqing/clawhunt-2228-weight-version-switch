"""Weight constraint rules shared by create and validation paths."""

import hashlib
import json
from typing import Any

from app.errors import ProblemError

HEALTH_KEYS = ("activity", "contribution", "compliance", "growth", "collaboration")
MATCH_KEYS = ("resource", "demand", "industry", "region", "capability")

HEALTH_TOTAL = 100
HEALTH_MIN = 5
HEALTH_MAX = 50
MATCH_MAX_ITEM = 0.5
MATCH_TOLERANCE = 1e-6

DEFAULT_HEALTH = {
    "activity": 25,
    "contribution": 20,
    "compliance": 20,
    "growth": 20,
    "collaboration": 15,
}

DEFAULT_MATCH = {
    "resource": 0.25,
    "demand": 0.25,
    "industry": 0.20,
    "region": 0.15,
    "capability": 0.15,
}


def _fail(violations: list[dict[str, str]]) -> None:
    raise ProblemError(
        422,
        "weights_invalid",
        "权重不满足约束",
        "health weights must total 100 with each item in 5..50; "
        "match weights must total 1 with each item at most 0.5",
        {"violations": violations},
    )


def validate_health(raw: dict[str, Any] | None) -> dict[str, int]:
    violations: list[dict[str, str]] = []
    data = dict(raw or {})
    missing = [key for key in HEALTH_KEYS if key not in data]
    if missing:
        violations.append({"field": "health", "message": "missing keys: " + ", ".join(missing)})
    extra = [key for key in data if key not in HEALTH_KEYS]
    if extra:
        violations.append({"field": "health", "message": "unknown keys: " + ", ".join(extra)})
    clean: dict[str, int] = {}
    for key in HEALTH_KEYS:
        if key not in data:
            continue
        value = data[key]
        if isinstance(value, bool) or not isinstance(value, int):
            violations.append({"field": "health." + key, "message": "must be an integer"})
            continue
        if value < HEALTH_MIN or value > HEALTH_MAX:
            violations.append({"field": "health." + key, "message": "must be within 5..50"})
        clean[key] = value
    total = sum(clean.values())
    if len(clean) == len(HEALTH_KEYS) and total != HEALTH_TOTAL:
        violations.append({"field": "health", "message": "items must total 100, got " + str(total)})
    if violations:
        _fail(violations)
    return clean


def validate_match(raw: dict[str, Any] | None) -> dict[str, float]:
    violations: list[dict[str, str]] = []
    data = dict(raw or {})
    missing = [key for key in MATCH_KEYS if key not in data]
    if missing:
        violations.append({"field": "match", "message": "missing keys: " + ", ".join(missing)})
    extra = [key for key in data if key not in MATCH_KEYS]
    if extra:
        violations.append({"field": "match", "message": "unknown keys: " + ", ".join(extra)})
    clean: dict[str, float] = {}
    for key in MATCH_KEYS:
        if key not in data:
            continue
        try:
            value = float(data[key])
        except (TypeError, ValueError):
            violations.append({"field": "match." + key, "message": "must be a number"})
            continue
        if value <= 0:
            violations.append({"field": "match." + key, "message": "must be greater than 0"})
        if value > MATCH_MAX_ITEM + MATCH_TOLERANCE:
            violations.append({"field": "match." + key, "message": "must be at most 0.5"})
        clean[key] = round(value, 6)
    total = sum(clean.values())
    if len(clean) == len(MATCH_KEYS) and abs(total - 1.0) > MATCH_TOLERANCE:
        violations.append({"field": "match", "message": "items must total 1, got " + str(round(total, 6))})
    if violations:
        _fail(violations)
    return clean


def weights_digest(health: dict[str, Any], match: dict[str, Any]) -> str:
    """Short stable digest used in audit payloads and comparison reports."""
    canonical = json.dumps({"health": health, "match": match}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]