"""Attested gold passages per query area (ARCH-008; PRD-032;
`data/area_reference_sets.yaml`).

Ported from Hospital_RAG_Platform `app/eval/area_reference.py` (loader and
resolver; the rescoring of old runs is dropped). Each area has one
operator-attested passage set, the same for every record: the metric asks
whether retrieval, given the patient-specific query, surfaces the passages
that answer the area's question.

Passages are identified by the sha256 of their chunk text, so the file
survives a re-ingest that reproduces the text. `resolve_reference_sets`
maps each hash to the current chunk id(s) and fails if any included passage
is not retrievable. The loader fails closed (`AreaReferenceNotAttested`).
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from app.eval.ablation.areas import AREA_ORDER

_PLACEHOLDER = "TODO_CONFIRM"


class AreaReferenceNotAttested(ValueError):
    pass


class AreaReferenceUnresolved(ValueError):
    pass


@dataclass(frozen=True)
class AreaReferenceSets:
    attested_by: str
    attested_role: str
    attested_date: str
    # area -> sha256 of every included passage's chunk text
    passages: dict[str, frozenset[str]]
    sha256: str


def chunk_text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _text(value: Any, what: str) -> str:
    if not isinstance(value, str) or not value.strip() or _PLACEHOLDER in value:
        raise AreaReferenceNotAttested(f"{what} is missing or still a placeholder")
    return value.strip()


def load_area_reference_sets(path: str | Path) -> AreaReferenceSets:
    """Load and validate the attested reference sets; fails closed."""
    p = Path(path)
    if not p.exists():
        raise AreaReferenceNotAttested(f"{p} not found")
    raw_bytes = p.read_bytes()
    data = yaml.safe_load(raw_bytes) or {}
    attested_by = _text(data.get("attested_by"), "attested_by")
    attested_role = _text(data.get("attested_role"), "attested_role")
    attested_date = _text(str(data.get("attested_date") or ""), "attested_date")
    raw_areas = data.get("areas") or {}
    if set(raw_areas) != set(AREA_ORDER):
        raise AreaReferenceNotAttested(f"areas must be exactly {list(AREA_ORDER)}")
    passages: dict[str, frozenset[str]] = {}
    for name in AREA_ORDER:
        entries = (raw_areas[name] or {}).get("passages") or []
        included = set()
        for i, entry in enumerate(entries):
            include = entry.get("include")
            if not isinstance(include, bool):
                raise AreaReferenceNotAttested(
                    f"area {name!r} passage {i}: include must be true or false"
                )
            if include:
                included.add(_text(entry.get("text_sha256"), f"area {name!r} passage {i} hash"))
        if not included:
            raise AreaReferenceNotAttested(f"area {name!r} has no included passage")
        passages[name] = frozenset(included)
    return AreaReferenceSets(
        attested_by=attested_by,
        attested_role=attested_role,
        attested_date=attested_date,
        passages=passages,
        sha256=hashlib.sha256(raw_bytes).hexdigest(),
    )


def resolve_reference_sets(
    sets: AreaReferenceSets, chunk_ids_by_text_sha256: Mapping[str, Iterable[str]]
) -> dict[str, frozenset[str]]:
    """area -> current chunk ids. `chunk_ids_by_text_sha256` covers the
    active corpus. Fails if any included passage has no current chunk."""
    resolved: dict[str, frozenset[str]] = {}
    missing: list[str] = []
    for area, hashes in sets.passages.items():
        ids: set[str] = set()
        for h in hashes:
            found = {str(c) for c in chunk_ids_by_text_sha256.get(h, ())}
            if not found:
                missing.append(f"{area}:{h[:12]}")
            ids |= found
        resolved[area] = frozenset(ids)
    if missing:
        raise AreaReferenceUnresolved(
            f"{len(missing)} included passage(s) not in the active corpus: {missing}"
        )
    return resolved
