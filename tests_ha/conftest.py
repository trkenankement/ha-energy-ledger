"""Fixtures for the Home Assistant smoke tests."""
import pytest


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(recorder_mock, enable_custom_integrations):
    """Load custom_components/ with a real in-memory Recorder.

    The manifest depends on recorder, and the Recorder fixture has to be set
    up before the hass fixture, so it is requested first.
    """
    return
