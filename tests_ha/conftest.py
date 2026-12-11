"""Fixtures for the Home Assistant smoke tests."""
import logging

import pytest
from homeassistant import block_async_io

# Warnings that the test environment itself logs, not the integration.
ENVIRONMENT_WARNINGS = (
    "We found a custom integration energy_ledger which has not been tested",
    "zlib_ng and isal are not available",
)


# Autouse fixtures run in definition order. The log check and blocking-call
# detection come first so that they also cover the hass fixture's teardown,
# which unloads the config entries.
@pytest.fixture(autouse=True)
def no_unexpected_logs(request, caplog):
    """Fail on any warning or error that is not expected by the test.

    Covers deprecated-API reports, translation problems and blocking calls by
    the integration. Mark a test with @pytest.mark.expected_log("text") to
    allow a message it provokes on purpose.
    """
    yield
    expected = [text for marker in request.node.iter_markers("expected_log")
                for text in marker.args]
    unexpected = []
    for when in ("setup", "call", "teardown"):
        for record in caplog.get_records(when):
            if record.levelno < logging.WARNING:
                continue
            message = record.getMessage()
            if any(text in message for text in ENVIRONMENT_WARNINGS):
                continue
            # The test harness itself imports patch targets in the event loop.
            if message.startswith("Detected blocking call to import_module") and \
                    "energy_ledger" not in message:
                continue
            if any(text in message for text in expected):
                continue
            unexpected.append(f"{record.levelname} {record.name}: {message}")
    assert not unexpected, "\n".join(unexpected)


@pytest.fixture(autouse=True)
def detect_blocking_calls(monkeypatch):
    """Turn on Home Assistant's blocking-call detection as a real install does.

    Under pytest, HA skips the checks on open(), os.listdir, Path I/O and
    import_module. A blocking call made by this integration in the event loop
    is then logged (or raised) and fails the test through no_unexpected_logs.
    """
    monkeypatch.setattr(block_async_io, "_IN_TESTS", False)
    block_async_io.enable()
    yield
    for call in block_async_io._BLOCKED_CALLS.calls:
        setattr(call.object, call.function, call.original_func)
    block_async_io._BLOCKED_CALLS.calls.clear()


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(recorder_mock, enable_custom_integrations):
    """Load custom_components/ with a real in-memory Recorder.

    The manifest depends on recorder, and the Recorder fixture has to be set
    up before the hass fixture, so it is requested first.
    """
    return
