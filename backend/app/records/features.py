"""Flat "latest" feature paths from a `PatientRecord` (ARCH-008 Level 2).

Ported from Hospital_RAG_Platform `app/records/access.py:extract_features`
(and its helpers) without the policy-gated database access, which comes
with the patient-record agent in Phase 5. Repeating groups collapse to their
most recent entry; identity fields are excluded. Tri-state is preserved: an
assessed finding maps to True/False, a never-assessed one is absent.
"""

from __future__ import annotations

from typing import Any

from app.schemas.record import PatientRecord

_NAME_VALUE_FEATURE_FIELDS = (
    ("medications", "active"),
    ("interventions", "active"),
    ("examination_findings", "present"),
    ("maternal_risk_factors", "present"),
)


def _latest_by_time(items: list[dict], time_key: str) -> dict | None:
    timed = [i for i in items if i.get(time_key)]
    if timed:
        return max(timed, key=lambda i: i[time_key])
    return items[-1] if items else None


def _encounter(dumped: dict) -> dict[str, Any]:
    return {
        f"encounter.{k}": v for k, v in (dumped.get("encounter") or {}).items() if v is not None
    }


def _vitals(dumped: dict) -> dict[str, Any]:
    latest = _latest_by_time(dumped.get("vitals") or [], "recorded_at")
    if not latest:
        return {}
    return {f"vitals.{k}": v for k, v in latest.items() if k != "recorded_at" and v is not None}


def _labs(dumped: dict) -> dict[str, Any]:
    by_analyte: dict[str, dict] = {}
    for lab in dumped.get("labs") or []:
        analyte = lab.get("analyte")
        if not analyte:
            continue
        existing = by_analyte.get(analyte)
        if existing is None or (lab.get("collected_at") or "") > (
            existing.get("collected_at") or ""
        ):
            by_analyte[analyte] = lab
    return {
        f"labs.{a}": lab["value"] for a, lab in by_analyte.items() if lab.get("value") is not None
    }


def _lists(dumped: dict) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in ("problems", "allergies"):
        if dumped.get(key):
            out[key] = dumped[key]
    for key in ("medications", "interventions"):
        active = [m["name"] for m in dumped.get(key) or [] if m.get("active")]
        if active:
            out[f"{key}.active"] = active
    for prefix, value_key in _NAME_VALUE_FEATURE_FIELDS:
        for item in dumped.get(prefix) or []:
            if name := item.get("name"):
                out[f"{prefix}.{name}"] = item.get(value_key)
    for key in ("date_of_birth", "sex"):
        if dumped.get(key):
            out[key] = dumped[key]
    return out


def extract_features(record: PatientRecord) -> dict[str, Any]:
    dumped = record.model_dump(mode="json")
    return {**_encounter(dumped), **_vitals(dumped), **_labs(dumped), **_lists(dumped)}
