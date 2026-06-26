from __future__ import annotations

from typing import Any


WARNING_CODE_DEFAULTS: dict[str, tuple[str, int]] = {
    "metadata_conflict": ("high", 100),
    "identifier_lookup_failed": ("high", 100),
    "non_record_platform_page": ("high", 100),
    "supplied_metadata_field_fill": ("low", 10),
    "unsupported_source_type": ("low", 10),
}

WARNING_SEVERITY_PRIORITIES: dict[str, int] = {
    "high": 100,
    "medium": 50,
    "low": 10,
}

DEFAULT_WARNING_SEVERITY = "medium"
DEFAULT_WARNING_PRIORITY = WARNING_SEVERITY_PRIORITIES[DEFAULT_WARNING_SEVERITY]


def warning_severity_and_priority(code: str) -> tuple[str, int]:
    return WARNING_CODE_DEFAULTS.get(code, (DEFAULT_WARNING_SEVERITY, DEFAULT_WARNING_PRIORITY))


def warning_detail(
    code: str,
    message: str,
    suggested_actions: list[str],
    *,
    url: str | None = None,
) -> dict[str, Any]:
    severity, priority = warning_severity_and_priority(code)
    detail: dict[str, Any] = {
        "code": code,
        "severity": severity,
        "priority": priority,
        "message": message,
        "suggested_actions": suggested_actions,
    }
    if url:
        detail["url"] = url
    return detail


def warning_detail_with_priority(detail: object) -> object:
    if not isinstance(detail, dict):
        return detail
    enriched = dict(detail)
    severity, _priority = warning_severity_and_priority(str(enriched.get("code") or "warning"))
    enriched.setdefault("severity", severity)
    enriched.setdefault("priority", warning_priority(enriched))
    return enriched


def sorted_warning_details(details: list) -> list:
    enriched = [warning_detail_with_priority(detail) for detail in details]
    return sorted(enriched, key=lambda detail: -warning_priority(detail))


def warning_priority(detail: object) -> int:
    if not isinstance(detail, dict):
        return 0
    explicit_priority = _numeric_priority(detail.get("priority"))
    if explicit_priority is not None:
        return explicit_priority
    severity = str(detail.get("severity") or "").strip().lower()
    if severity in WARNING_SEVERITY_PRIORITIES:
        return WARNING_SEVERITY_PRIORITIES[severity]
    return warning_severity_and_priority(str(detail.get("code") or "warning"))[1]


def _numeric_priority(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.isdigit() or (stripped.startswith("-") and stripped[1:].isdigit()):
            return int(stripped)
    return None
