"""Request-context middleware: assigns/propagates a request id (ARCH-015).

Ported from Hospital_RAG_Platform `app/api/middleware.py`.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable

import structlog
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.config import get_settings


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        header = get_settings().request_id_header
        req_id = request.headers.get(header) or str(uuid.uuid4())
        request.state.request_id = req_id
        structlog.contextvars.bind_contextvars(request_id=req_id)
        try:
            response = await call_next(request)
        finally:
            structlog.contextvars.unbind_contextvars("request_id")
        response.headers[header] = req_id
        return response
