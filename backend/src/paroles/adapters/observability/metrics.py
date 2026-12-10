# SPDX-License-Identifier: AGPL-3.0-or-later
"""Counts and durations of the requests, in the text format of Prometheus (roadmap S16,
ADR-0028).

A request is labelled by its method, the template of its route and its status: never by its
path, which holds ids, nor by anything of its query string. The counters live in the process:
with several server processes, each would answer with its own.
"""

from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Histogram
from prometheus_client import generate_latest as text_of

# A request no route answers, and a method outside the usual ones, are one label each: what a
# client makes up never becomes a label.
UNMATCHED = "unmatched"
OTHER_METHOD = "OTHER"
_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})


class HttpMetrics:
    """The metrics of one application, in a registry of its own."""

    content_type = CONTENT_TYPE_LATEST

    def __init__(self) -> None:
        self._registry = CollectorRegistry()
        self._requests = Counter(
            "paroles_http_requests",
            "Requests answered, by method, route template and status.",
            ("method", "route", "status"),
            registry=self._registry,
        )
        self._durations = Histogram(
            "paroles_http_request_duration_seconds",
            "Time to answer a request, by method and route template.",
            ("method", "route"),
            registry=self._registry,
        )

    def observe(self, *, method: str, route: str | None, status: int, seconds: float) -> None:
        """Count one answered request. ``route`` is the template of the route, None if none."""
        method = method if method in _METHODS else OTHER_METHOD
        route = UNMATCHED if route is None else route
        self._requests.labels(method, route, str(status)).inc()
        self._durations.labels(method, route).observe(seconds)

    def render(self) -> bytes:
        return text_of(self._registry)
