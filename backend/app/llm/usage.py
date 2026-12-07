"""Per-call compute recording (PRD-NFR-1, PRD-NFR-4; DEVIATIONS.md #326).

`record_compute()` opens a scope; inside it, every LLM gateway attempt
(`app.llm.gateway.LLMGateway.chat`) and every local embedding / rerank call
is appended to the scope's `ComputeRecorder` with its timing and, for the
gateway, the token counts, latency and failover backend the gateway reports
on each reply. Outside a scope nothing is recorded, so the live `/query`
path is unchanged.

Labels come from two context variables: `pipeline_run` (e.g.
`single_stage` / `multi_stage`, set by the caller that runs the pipeline)
and `compute_stage` (e.g. `synthesis` / `entailment`, set at the call site).
Context variables are copied into LangGraph's worker threads, and the
recorder's list is shared by reference, so calls made inside graph nodes
land in the same scope.

Only numbers and labels are recorded, never prompt or reply text (PHI).
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field
from threading import Lock


@dataclass
class ComputeCall:
    kind: str  # "gateway" | "local" | "pipeline"
    stage: str
    pipeline: str
    wall_ms: float
    status: str = "ok"  # ok | error
    # Gateway calls only.
    model: str | None = None
    backend_used: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    gateway_latency_ms: float | None = None
    finish_reason: str | None = None
    attempt: int | None = None
    used_fallback: bool | None = None
    # Local calls only: how many texts / passages were processed.
    items: int | None = None


@dataclass
class ComputeRecorder:
    calls: list[ComputeCall] = field(default_factory=list)
    _lock: Lock = field(default_factory=Lock, repr=False)

    def add(self, call: ComputeCall) -> None:
        with self._lock:
            self.calls.append(call)

    def as_dict(self) -> dict:
        """JSON-ready form, as stored on `eval.result.compute`."""
        return {"version": 1, "calls": [asdict(c) for c in self.calls]}


_recorder: ContextVar[ComputeRecorder | None] = ContextVar("compute_recorder", default=None)
_pipeline: ContextVar[str] = ContextVar("compute_pipeline", default="unlabelled")
_stage: ContextVar[str] = ContextVar("compute_stage", default="unlabelled")


@contextmanager
def record_compute() -> Iterator[ComputeRecorder]:
    with resume_compute(ComputeRecorder()) as recorder:
        yield recorder


@contextmanager
def resume_compute(recorder: ComputeRecorder) -> Iterator[ComputeRecorder]:
    """Records into an existing `recorder` again, e.g. a second pipeline run
    for the same item."""
    token = _recorder.set(recorder)
    try:
        yield recorder
    finally:
        _recorder.reset(token)


@contextmanager
def pipeline_run(name: str) -> Iterator[None]:
    """Labels the calls made inside with `name` and records the run's own
    end-to-end wall time (`kind="pipeline"`), which also covers the parts
    no model call accounts for (vector search, orchestration). The run is
    recorded with `status="error"` if it raises."""
    token = _pipeline.set(name)
    start = time.perf_counter()
    status = "error"
    try:
        yield
        status = "ok"
    finally:
        _pipeline.reset(token)
        recorder = _recorder.get()
        if recorder is not None:
            recorder.add(
                ComputeCall(
                    kind="pipeline",
                    stage="total",
                    pipeline=name,
                    wall_ms=(time.perf_counter() - start) * 1000,
                    status=status,
                )
            )


@contextmanager
def compute_stage(name: str) -> Iterator[None]:
    token = _stage.set(name)
    try:
        yield
    finally:
        _stage.reset(token)


def recording() -> bool:
    return _recorder.get() is not None


def note_gateway_call(
    *,
    wall_ms: float,
    model: str,
    attempt: int,
    used_fallback: bool,
    data: dict | None,
) -> None:
    """Called by `LLMGateway` once per attempt, with the parsed reply (`data`)
    or `None` when the attempt failed; a no-op outside a scope."""
    recorder = _recorder.get()
    if recorder is None:
        return
    reply = data or {}
    usage = reply.get("usage") or {}
    recorder.add(
        ComputeCall(
            kind="gateway",
            stage=_stage.get(),
            pipeline=_pipeline.get(),
            wall_ms=wall_ms,
            status="ok" if data is not None else "error",
            model=str(reply.get("model") or model),
            backend_used=reply.get("backend_used"),
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
            gateway_latency_ms=reply.get("latency_ms"),
            finish_reason=reply.get("finish_reason"),
            attempt=attempt,
            used_fallback=used_fallback,
        )
    )


@contextmanager
def timed_local(stage: str, *, items: int) -> Iterator[None]:
    """Times one local model call (embedding, rerank); a no-op outside a
    scope. Not recorded if the call raises."""
    recorder = _recorder.get()
    if recorder is None:
        yield
        return
    start = time.perf_counter()
    yield
    recorder.add(
        ComputeCall(
            kind="local",
            stage=stage,
            pipeline=_pipeline.get(),
            wall_ms=(time.perf_counter() - start) * 1000,
            items=items,
        )
    )
