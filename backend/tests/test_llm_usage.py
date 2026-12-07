"""Per-call compute recording (PRD-NFR-1, PRD-NFR-4; DEVIATIONS.md #326):
`app.llm.usage` scopes, the gateway's per-attempt records, and the
review-queue generator storing them on `eval.result.compute`. Offline: the
gateway runs on httpx.MockTransport."""

from __future__ import annotations

import contextvars
import json
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from app.config import Settings
from app.llm.gateway import LLMGateway, LLMGatewayError
from app.llm.usage import (
    compute_stage,
    pipeline_run,
    record_compute,
    resume_compute,
    timed_local,
)

_REPLY = {
    "id": "x",
    "model": "primary-model",
    "content": "ok",
    "backend_used": "ollama-secondary-2",
    "finish_reason": "stop",
    "usage": {"prompt_tokens": 120, "completion_tokens": 7},
    "latency_ms": 201,
}


def _gateway(handler) -> LLMGateway:  # noqa: ANN001
    settings = Settings(
        llm_gateway_url="http://llm-gateway:8080",
        model_id="primary-model",
        model_id_verified=True,
        llm_max_retries=1,
    )
    gw = LLMGateway(settings=settings)
    gw._client = httpx.Client(
        base_url=settings.llm_gateway_url, transport=httpx.MockTransport(handler)
    )
    return gw


def _chat(gw: LLMGateway) -> object:
    return gw.chat(system="", messages=[{"role": "user", "content": "hi"}])


def test_nothing_is_recorded_outside_a_scope() -> None:
    gw = _gateway(lambda request: httpx.Response(200, json=_REPLY))  # noqa: ARG005
    result = _chat(gw)
    assert result.backend_used == "ollama-secondary-2"
    assert result.latency_ms == 201


def test_a_call_is_recorded_with_tokens_latency_backend_and_labels() -> None:
    gw = _gateway(lambda request: httpx.Response(200, json=_REPLY))  # noqa: ARG005
    with record_compute() as rec, pipeline_run("single_stage"), compute_stage("synthesis"):
        _chat(gw)
    gateway_calls = [c for c in rec.calls if c.kind == "gateway"]
    assert len(gateway_calls) == 1
    call = gateway_calls[0]
    assert (call.stage, call.pipeline, call.status) == ("synthesis", "single_stage", "ok")
    assert (call.prompt_tokens, call.completion_tokens) == (120, 7)
    assert call.gateway_latency_ms == 201
    assert call.backend_used == "ollama-secondary-2"
    assert call.model == "primary-model"
    assert call.used_fallback is False
    assert call.wall_ms >= 0
    runs = [c for c in rec.calls if c.kind == "pipeline"]
    assert [(r.pipeline, r.status) for r in runs] == [("single_stage", "ok")]


def test_failed_attempts_are_recorded_before_the_retry_that_succeeds() -> None:
    replies = iter([httpx.Response(503), httpx.Response(200, json=_REPLY)])
    gw = _gateway(lambda request: next(replies))  # noqa: ARG005
    with record_compute() as rec:
        _chat(gw)
    assert [(c.status, c.attempt) for c in rec.calls] == [("error", 0), ("ok", 1)]
    assert rec.calls[0].prompt_tokens is None


def test_a_run_that_fails_is_recorded_as_an_error() -> None:
    gw = _gateway(lambda request: httpx.Response(503))  # noqa: ARG005
    with (
        record_compute() as rec,
        pytest.raises(LLMGatewayError),
        pipeline_run("single_stage"),
    ):
        _chat(gw)
    assert [c.status for c in rec.calls if c.kind == "gateway"] == ["error", "error"]
    assert [c.status for c in rec.calls if c.kind == "pipeline"] == ["error"]


def test_calls_in_worker_threads_land_in_the_same_scope() -> None:
    """LangGraph runs nodes with a copied context; the recorder is shared."""

    def rerank() -> None:
        with timed_local("rerank", items=3):
            pass

    with record_compute() as rec, pipeline_run("multi_stage"):
        ctx = contextvars.copy_context()
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(ctx.run, rerank).result()
        with timed_local("embed_query", items=1):
            pass
    local = [c for c in rec.calls if c.kind == "local"]
    assert sorted(c.stage for c in local) == ["embed_query", "rerank"]
    assert all(c.pipeline == "multi_stage" for c in local)


def test_timed_local_records_stage_items_and_pipeline() -> None:
    with record_compute() as rec, pipeline_run("single_stage"), timed_local("rerank", items=24):
        pass
    local = [c for c in rec.calls if c.kind == "local"]
    assert [(c.stage, c.items, c.pipeline) for c in local] == [("rerank", 24, "single_stage")]


def test_resume_compute_adds_to_the_same_record_and_it_serialises() -> None:
    with record_compute() as rec, timed_local("embed_query", items=1):
        pass
    with resume_compute(rec), timed_local("rerank", items=2):
        pass
    data = rec.as_dict()
    assert data["version"] == 1
    assert [c["stage"] for c in data["calls"]] == ["embed_query", "rerank"]
    json.dumps(data)
