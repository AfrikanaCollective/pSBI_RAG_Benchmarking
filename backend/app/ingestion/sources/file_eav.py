"""FileEavSource: long CSV + `field_mapping.yaml` (ARCH-005).

Ported from Hospital_RAG_Platform `app/ingestion/sources/file_eav.py`.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from app.ingestion.eav import MappingSpec, build_records
from app.schemas.record import MappedRecord


@dataclass(frozen=True)
class SourceDescription:
    dataset_id: str
    provenance: str
    origin: str


class FileEavSource:
    def __init__(self, csv_path: str | Path, mapping_path: str | Path) -> None:
        self.csv_path = Path(csv_path)
        self.spec = MappingSpec.from_yaml(mapping_path)

    def describe(self) -> SourceDescription:
        return SourceDescription(
            dataset_id=self.spec.dataset_id,
            provenance=self.spec.provenance,
            origin=str(self.csv_path),
        )

    def iter_records(self, *, limit: int | None = None) -> Iterator[MappedRecord]:
        yield from build_records(self.csv_path, self.spec, limit=limit)
