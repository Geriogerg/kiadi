# SPDX-License-Identifier: AGPL-3.0-or-later
"""Unhandled errors sent to an error tracker (roadmap S16, ADR-0028).

GlitchTip speaks the protocol of Sentry: the ``sentry-sdk`` package sends the events. The SDK
is used as a plain client, never initialised for the process: nothing is instrumented, and an
event holds what the logs already hold (the type of the error, its message, where it was
raised) and the id of the request. Nothing of the request itself nor of who sent it: no
address, header, cookie, query string, body, nor the value of any variable.
"""

from typing import TYPE_CHECKING, Any

import sentry_sdk
from pydantic import SecretStr
from sentry_sdk.transport import Transport

if TYPE_CHECKING:  # the SDK defines its option types for type checkers only
    from sentry_sdk._types import DataCollectionUserOptions

# What an event may hold. An allow-list: a field a later version of the SDK adds stays out.
_KEPT = frozenset(
    {
        "event_id",
        "timestamp",
        "platform",
        "level",
        "exception",
        "tags",
        "release",
        "environment",
        "sdk",
    }
)
# Every category of data the SDK collects on its own, turned off.
_NOTHING_COLLECTED: "DataCollectionUserOptions" = {
    "user_info": False,
    "cookies": {"mode": "off"},
    "http_headers": {"request": {"mode": "off"}},
    "http_bodies": [],
    "url_query_params": {"mode": "off"},
    "graphql": {"document": False, "variables": False},
    "gen_ai": {"inputs": False, "outputs": False},
    "mcp": {"inputs": False, "outputs": False},
    "database_query_data": False,
    "queues": False,
    "stack_frame_variables": False,
}
_CLOSE_TIMEOUT_S = 2.0


def _only_what_is_kept(event: Any, _hint: Any) -> Any:
    return {name: value for name, value in event.items() if name in _KEPT}


class ErrorTracker:
    """Reports an error with the id of its request; without an address, does nothing.

    Args:
        dsn: The address of the project in the tracker, which holds its key; never logged.
        transport: How events leave (default: over HTTPS, from a background thread).
    """

    def __init__(
        self,
        dsn: SecretStr | None,
        *,
        environment: str,
        release: str,
        transport: Transport | None = None,
    ) -> None:
        self._client: sentry_sdk.Client | None = None
        if dsn is None:
            return
        self._client = sentry_sdk.Client(
            dsn=dsn.get_secret_value(),
            environment=environment,
            release=release,
            server_name="",
            transport=transport,
            default_integrations=False,
            auto_enabling_integrations=False,
            auto_session_tracking=False,  # GlitchTip has no sessions
            send_client_reports=False,
            data_collection=_NOTHING_COLLECTED,
            before_send=_only_what_is_kept,
        )

    @property
    def enabled(self) -> bool:
        return self._client is not None

    def report(self, error: BaseException, *, request_id: str) -> None:
        """Queue the error for the tracker. Never raises, never waits for the network."""
        if self._client is None:
            return
        # The client is bound to this scope only: the process has no global tracker state.
        with sentry_sdk.new_scope() as scope:
            scope.set_client(self._client)
            scope.set_tag("request_id", request_id)
            scope.capture_exception(error)

    def close(self) -> None:
        """Send what is queued, for a short time at most, and stop."""
        if self._client is not None:
            self._client.close(timeout=_CLOSE_TIMEOUT_S)
