"""Run directory, configuration snapshot and per-query rows (ARCH-008; PRD-034).

    backend/results/ablation/<run_id>/
        configuration.json        reproducibility snapshot (written at start)
        per_query_results.jsonl   one row per query x L1 x L2 x bm25_weight
        statistical_summary.json  `app.eval.ablation.summary`
        *.png                     `scripts.plot_ablation`

Rows are appended one record's block at a time and flushed, so a run
interrupted at any point resumes with `--resume RUN_ID`: a trailing partial
line is dropped and every patient whose block is complete is skipped.
Ported in spirit from Hospital_RAG_Platform `app/eval/unified_ablation/per_query.py`.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Iterator
from pathlib import Path

CONFIG = "configuration.json"
ROWS = "per_query_results.jsonl"
SUMMARY = "statistical_summary.json"


def file_sha256(path: str | Path) -> str | None:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


def write_json(path: Path, data: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
    tmp.replace(path)


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def iter_rows(run_dir: Path) -> Iterator[dict]:
    path = run_dir / ROWS
    if not path.exists():
        return
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            if line.endswith("\n") and line.strip():
                yield json.loads(line)


def prepare_resume(run_dir: Path, rows_per_patient: int) -> set[str]:
    """Patient ids whose block is complete. Drops a trailing partial line and
    any incomplete last block, so appending starts on a clean boundary."""
    path = run_dir / ROWS
    if not path.exists():
        return set()
    raw = path.read_bytes()
    keep = raw[: raw.rfind(b"\n") + 1] if not raw.endswith(b"\n") else raw
    lines = keep.splitlines(keepends=True)
    counts: dict[str, int] = {}
    order: list[str] = []
    for line in lines:
        pid = json.loads(line)["patient_id"]
        if pid not in counts:
            order.append(pid)
        counts[pid] = counts.get(pid, 0) + 1
    if order and counts[order[-1]] != rows_per_patient:
        bad = order.pop()
        lines = [ln for ln in lines if json.loads(ln)["patient_id"] != bad]
        counts.pop(bad)
    path.write_bytes(b"".join(lines))
    return {p for p, n in counts.items() if n == rows_per_patient}


def append_rows(run_dir: Path, rows: Iterable[dict]) -> None:
    with (run_dir / ROWS).open("a", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, separators=(",", ":")) + "\n")
        fh.flush()
