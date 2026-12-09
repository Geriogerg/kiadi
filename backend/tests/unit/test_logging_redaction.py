# SPDX-License-Identifier: AGPL-3.0-or-later
import json
import logging

import pytest
import structlog

from paroles.logging import REDACTED, configure_logging, redact_sensitive


@pytest.fixture(autouse=True)
def _reset_structlog():
    yield
    structlog.reset_defaults()


@pytest.mark.parametrize(
    "key",
    ["api_key", "MISTRAL_API_KEY", "access_token", "password", "db_password", "client_secret"],
)
def test_sensitive_keys_are_redacted(key: str) -> None:
    event = redact_sensitive(None, "info", {"event": "call", key: "do-not-log-me"})

    assert event[key] == REDACTED
    assert event["event"] == "call"


def test_other_keys_are_untouched() -> None:
    event = {"event": "ingest", "source": "vie-publique", "count": 3}

    assert redact_sensitive(None, "info", dict(event)) == event


def test_nested_values_are_redacted() -> None:
    event = redact_sensitive(
        None,
        "info",
        {
            "event": "request",
            "headers": {"Authorization-Token": "abc", "accept": "application/json"},
            "items": [{"secret": "abc", "id": 1}],
        },
    )

    assert event["headers"] == {"Authorization-Token": REDACTED, "accept": "application/json"}
    assert event["items"] == [{"secret": REDACTED, "id": 1}]


def test_configured_logger_emits_redacted_json(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO")

    structlog.get_logger().info("provider_call", api_key="do-not-log-me", engine="fake")

    line = capsys.readouterr().out.strip()
    payload = json.loads(line)
    assert "do-not-log-me" not in line
    assert payload["api_key"] == REDACTED
    assert payload["engine"] == "fake"
    assert payload["event"] == "provider_call"
    assert payload["level"] == "info"
    assert "timestamp" in payload


def test_log_level_filters_lower_levels(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("WARNING")

    structlog.get_logger().info("hidden")
    structlog.get_logger().warning("shown")

    lines = capsys.readouterr().out.strip().splitlines()
    assert [json.loads(line)["event"] for line in lines] == ["shown"]


# R14: uvicorn reports the errors of the application on its own loggers.
def test_uvicorn_errors_are_logged_through_structlog(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO")

    error = RuntimeError("boom")
    logging.getLogger("uvicorn.error").error(
        "Exception in ASGI application", exc_info=(RuntimeError, error, None)
    )
    logging.getLogger("uvicorn.access").info('%s - "GET /x HTTP/1.1" 200', "192.0.2.1")

    captured = capsys.readouterr()
    [line] = captured.out.strip().splitlines()
    record = json.loads(line)
    assert record["event"] == "Exception in ASGI application"
    assert record["level"] == "error"
    assert "RuntimeError: boom" in record["exception"]
    assert "192.0.2.1" not in captured.out + captured.err
