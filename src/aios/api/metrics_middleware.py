"""Prometheus metrics middleware for FastAPI.

Author: Leif Naess
"""

import time

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from aios.metrics import REQUEST_COUNT, REQUEST_LATENCY


class MetricsMiddleware(BaseHTTPMiddleware):
    """Record request latency and count per path/method/status.

    Author: Leif Naess
    """

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        """Measure request duration and record metrics.

        Author: Leif Naess
        """
        # Normalize path to avoid high-cardinality labels
        path = _normalize_path(request.url.path)
        method = request.method

        start = time.perf_counter()
        response = await call_next(request)
        duration = time.perf_counter() - start

        status = str(response.status_code)
        REQUEST_LATENCY.labels(method=method, path=path, status=status).observe(duration)
        REQUEST_COUNT.labels(method=method, path=path, status=status).inc()

        return response


def _normalize_path(path: str) -> str:
    """Normalize URL path to reduce label cardinality.

    Replaces numeric path segments with {id} to avoid unique labels per resource.

    Author: Leif Naess
    """
    parts = path.strip("/").split("/")
    normalized = []
    for part in parts:
        if part.isdigit():
            normalized.append("{id}")
        else:
            normalized.append(part)
    return "/" + "/".join(normalized) if normalized else "/"
