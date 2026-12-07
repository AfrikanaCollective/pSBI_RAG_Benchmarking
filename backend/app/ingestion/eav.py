"""EAV / long-format record mapping (PRD-004; ARCH-005).

Source files are long (`key, field_name, field_value, context`). This module:

1. pivots long -> wide, one row per patient `key`, and refuses a file whose
   keys are not contiguous or whose `(key, field_name)` pairs repeat;
2. applies the declarative `field_mapping.yaml` (source field -> record path
   + transform; boolean families -> typed lists);
3. extracts **study labels** (`study_labels:` section) outside the payload:
   `triage_category` becomes `triage_stratum`, and the literal `"None"` marks
   a negative case (PRD-003, DEVIATIONS.md #6). It is never null-mapped.
4. yields validated `MappedRecord`s.

Tri-state preserved: `TRUE` -> item present/active True; `FALSE` -> item
present/active False (assessed negative); `NA` / empty / missing row -> no
item (not assessed).

Ported from Hospital_RAG_Platform `app/ingestion/eav.py`. New here: the
`study_labels` section, the contiguity / uniqueness checks, `MappedRecord`.
"""

from __future__ import annotations

import csv
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

from app.schemas.record import SCHEMA_VERSION, MappedRecord, PatientRecord, StudyLabels

# ── transforms ──────────────────────────────────────────────────────────────
_TRUE = {"true", "1", "yes", "y", "t"}
_FALSE = {"false", "0", "no", "n", "f"}
_NULL_LITERALS = {"", "none", "null", "na", "n/a", "nan"}
# For study labels only "not assessed" markers are null; "None" is a value.
_LABEL_NULL_LITERALS = {"", "na", "n/a", "nan", "null"}


class EavFormatError(ValueError):
    """The source file breaks an assumption the pivot relies on."""


def _identity(v: str) -> Any:
    return v


def _to_int(v: str) -> int | None:
    v = v.strip()
    return None if v.lower() in _NULL_LITERALS else int(float(v))


def _to_float(v: str) -> float | None:
    v = v.strip()
    return None if v.lower() in _NULL_LITERALS else float(v)


def _kg_to_g(v: str) -> float | None:
    f = _to_float(v)
    return None if f is None else round(f * 1000.0, 1)


def _sex_norm(v: str) -> str | None:
    s = v.strip().lower()
    if s in _NULL_LITERALS:
        return None
    return {"m": "male", "male": "male", "f": "female", "female": "female"}.get(s, s)


def _bool_truthy(v: str) -> bool | None:
    s = v.strip().lower()
    if s in _TRUE:
        return True
    if s in _FALSE:
        return False
    if s in _NULL_LITERALS:
        return None
    raise ValueError(f"not a boolean: {v!r}")


def _parse_datetime(v: str) -> datetime | None:
    s = v.strip()
    if s.lower() in _NULL_LITERALS:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    parsed = datetime.fromisoformat(s)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _none_literal_to_null(v: str) -> str | None:
    return None if v.strip().lower() in _NULL_LITERALS else v.strip()


TRANSFORMS: dict[str, Callable[[str], Any]] = {
    "identity": _identity,
    "to_int": _to_int,
    "to_float": _to_float,
    "kg_to_g": _kg_to_g,
    "sex_norm": _sex_norm,
    "bool_truthy": _bool_truthy,
    "parse_datetime": _parse_datetime,
    "none_literal_to_null": _none_literal_to_null,
}


# ── mapping spec ────────────────────────────────────────────────────────────
@dataclass
class LabelRule:
    source: str
    allowed: frozenset[str]
    negative_values: frozenset[str]


@dataclass
class MappingSpec:
    dataset_id: str
    provenance: str
    schema_version: str
    identity: dict[str, str]
    fields: dict[str, dict[str, str]]
    list_targets: dict[str, dict[str, Any]]
    defaults: dict[str, Any] = field(default_factory=dict)
    vitals_recorded_at_from: str | None = None
    derived: dict[str, dict[str, Any]] = field(default_factory=dict)
    triage_label: LabelRule | None = None

    @classmethod
    def from_yaml(cls, path: str | Path) -> MappingSpec:
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        triage = (raw.get("study_labels") or {}).get("triage_stratum")
        triage_rule = (
            LabelRule(
                source=triage["source"],
                allowed=frozenset(str(x) for x in triage["allowed"]),
                negative_values=frozenset(str(x) for x in triage["negative_values"]),
            )
            if triage
            else None
        )
        fields = raw.get("fields", {}) or {}
        if triage_rule and triage_rule.source in fields:
            raise ValueError(
                f"{triage_rule.source!r} is a study label and must not also be mapped into "
                "the payload (PRD-005)"
            )
        return cls(
            dataset_id=raw["dataset_id"],
            provenance=raw["provenance"],
            schema_version=raw.get("schema_version", SCHEMA_VERSION),
            identity=raw["identity"],
            fields=fields,
            list_targets=raw.get("list_targets", {}) or {},
            defaults=raw.get("defaults", {}) or {},
            vitals_recorded_at_from=raw.get("vitals_recorded_at_from"),
            derived=raw.get("derived", {}) or {},
            triage_label=triage_rule,
        )


# ── pivot ──────────────────────────────────────────────────────────────────
def load_wide(csv_path: str | Path) -> Iterator[tuple[str, dict[str, str]]]:
    """Yield (key, {field_name: field_value}), one wide row per patient key.

    Raises `EavFormatError` if a key's rows are not contiguous or a
    `(key, field_name)` pair repeats: either would silently merge or split
    patients.
    """
    current_key: str | None = None
    row: dict[str, str] = {}
    finished: set[str] = set()
    with Path(csv_path).open(newline="", encoding="utf-8") as fh:
        for line_no, rec in enumerate(csv.DictReader(fh), start=2):
            k = rec["key"].strip()
            if k != current_key:
                if current_key is not None:
                    finished.add(current_key)
                    yield current_key, row
                if k in finished:
                    raise EavFormatError(f"line {line_no}: rows for key {k!r} are not contiguous")
                current_key, row = k, {}
            name = rec["field_name"]
            if name in row:
                raise EavFormatError(f"line {line_no}: duplicate field {name!r} for key {k!r}")
            row[name] = rec["field_value"]
    if current_key is not None:
        yield current_key, row


def read_keys(csv_path: str | Path) -> set[str]:
    """All patient keys in a long file (for cross-file isolation checks)."""
    with Path(csv_path).open(newline="", encoding="utf-8") as fh:
        return {rec["key"].strip() for rec in csv.DictReader(fh)}


# ── apply ──────────────────────────────────────────────────────────────────
def _set_path(target: dict[str, Any], dotted: str, value: Any) -> None:
    """Set `value` at a dotted path; `vitals.0.key` indexes into a list."""
    parts = dotted.split(".")
    cur: Any = target
    for i, part in enumerate(parts[:-1]):
        if part.isdigit():
            continue
        if parts[i + 1].isdigit():
            lst = cur.setdefault(part, [])
            idx = int(parts[i + 1])
            while len(lst) <= idx:
                lst.append({})
            cur = lst[idx]
        else:
            cur = cur.setdefault(part, {})
    if not parts[-1].isdigit():
        cur[parts[-1]] = value


def _apply_single_value_fields(
    out: dict[str, Any], wide: dict[str, str], spec: MappingSpec
) -> None:
    for src, rule in spec.fields.items():
        if src not in wide:
            continue
        fn = TRANSFORMS[rule.get("transform", "identity")]
        try:
            val = fn(wide[src])
        except (ValueError, TypeError):
            continue  # malformed source value -> treated as not recorded
        if val is not None:
            _set_path(out, rule["target"], val)


def _apply_vitals_timestamps(out: dict[str, Any], wide: dict[str, str], spec: MappingSpec) -> None:
    if spec.vitals_recorded_at_from and spec.vitals_recorded_at_from in wide:
        ts = _parse_datetime(wide[spec.vitals_recorded_at_from])
        for v in out.get("vitals", []):
            v.setdefault("recorded_at", ts.isoformat() if ts else None)
    # drop a vitals entry that holds only a timestamp
    out["vitals"] = [
        v
        for v in out.get("vitals", [])
        if any(k != "recorded_at" and val is not None for k, val in v.items())
    ]


def _build_list_item(
    member: str, wide: dict[str, str], grp: dict[str, Any], ts: datetime | None
) -> dict[str, Any] | None:
    if member not in wide:
        return None
    try:
        flag = _bool_truthy(wide[member])
    except ValueError:
        return None
    if flag is None:
        return None  # not assessed
    item: dict[str, Any] = {"name": member}
    if "present_key" in grp:
        item[grp["present_key"]] = flag
    if "active_key" in grp:
        item[grp["active_key"]] = flag
    if ts is not None and "ts_key" in grp:
        item[grp["ts_key"]] = ts.isoformat()
    return item


def _apply_list_targets(out: dict[str, Any], wide: dict[str, str], spec: MappingSpec) -> None:
    for grp in spec.list_targets.values():
        ts_src = grp.get("recorded_at_from") or grp.get("started_at_from")
        ts = _parse_datetime(wide[ts_src]) if ts_src and ts_src in wide else None
        items = [
            item
            for member in grp["members"]
            if (item := _build_list_item(member, wide, grp, ts)) is not None
        ]
        if items:
            out[grp["target"]] = items


def _apply_derived_fields(out: dict[str, Any], spec: MappingSpec) -> None:
    for name, rule in spec.derived.items():
        if rule.get("rule") != "admitted_minus_days":
            continue
        adm = out.get("encounter", {}).get("admitted_at")
        dol = out.get("encounter", {}).get("day_of_life")
        if adm and dol is not None:
            d: datetime | None = _parse_datetime(adm) if isinstance(adm, str) else adm
            if d is not None:
                out[name] = (d - timedelta(days=int(dol))).date().isoformat()


def _apply_defaults(out: dict[str, Any], spec: MappingSpec) -> None:
    for path, value in spec.defaults.items():
        if "." in path:
            _set_path(out, path, value)
        else:
            out.setdefault(path, value)


def apply_mapping(key: str, wide: dict[str, str], spec: MappingSpec) -> dict[str, Any]:
    """Map one wide row onto the `PatientRecord` dict shape (payload only)."""
    out: dict[str, Any] = {
        "schema_version": spec.schema_version,
        "dataset_provenance": spec.provenance,
        "record_id": spec.identity["record_id"].format(key=key),
        "mrn": spec.identity["mrn"].format(key=key),
    }
    _apply_single_value_fields(out, wide, spec)
    _apply_vitals_timestamps(out, wide, spec)
    _apply_list_targets(out, wide, spec)
    _apply_derived_fields(out, spec)
    _apply_defaults(out, spec)
    return out


def extract_labels(key: str, wide: dict[str, str], spec: MappingSpec) -> StudyLabels:
    """Study labels from the wide row. Unknown triage values are an error,
    never silently mapped (PRD-003)."""
    rule = spec.triage_label
    if rule is None or rule.source not in wide:
        return StudyLabels()
    raw = wide[rule.source].strip()
    if raw.lower() in _LABEL_NULL_LITERALS:
        return StudyLabels()
    if raw not in rule.allowed:
        raise EavFormatError(f"key {key!r}: unexpected {rule.source} value {raw!r}")
    return StudyLabels(triage_stratum=raw, is_negative=raw in rule.negative_values)


def build_records(
    csv_path: str | Path, spec: MappingSpec, *, limit: int | None = None
) -> Iterator[MappedRecord]:
    for i, (key, wide) in enumerate(load_wide(csv_path)):
        if limit is not None and i >= limit:
            break
        yield MappedRecord(
            source_key=key,
            record=PatientRecord(**apply_mapping(key, wide, spec)),
            labels=extract_labels(key, wide, spec),
        )
