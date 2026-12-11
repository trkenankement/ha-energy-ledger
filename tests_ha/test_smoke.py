"""Smoke tests against a real Home Assistant: setup, one bill, unload."""
from datetime import timedelta
from unittest.mock import patch

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import get_metadata
from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.energy_ledger.const import DOMAIN

SENSOR_UNIQUE_IDS = {
    f"{DOMAIN}_{kind}_{metric}"
    for kind in ("electricity", "gas", "water")
    for metric in ("consumption", "cost")
} | {f"{DOMAIN}_gas_consumption_kwh"}


async def test_user_flow_creates_one_entry(hass):
    with patch(f"custom_components.{DOMAIN}.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"currency": "TRY"})
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["data"] == {"currency": "TRY", "timezone": hass.config.time_zone}

        second = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        assert second["type"] is FlowResultType.ABORT
        assert second["reason"] == "single_instance_allowed"


async def test_setup_record_bill_and_unload(hass):
    entry = MockConfigEntry(domain=DOMAIN, title="Energy Ledger", unique_id=DOMAIN,
                            data={"currency": "TRY", "timezone": hass.config.time_zone})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED

    registry = er.async_get(hass)
    entities = er.async_entries_for_config_entry(registry, entry.entry_id)
    assert {entity.unique_id for entity in entities} == SENSOR_UNIQUE_IDS
    assert len({entity.device_id for entity in entities}) == 1

    month = (dt_util.now().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "record"})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "record"
    result = await hass.config_entries.options.async_configure(result["flow_id"], {
        "kind": "electricity", "month": month, "consumption": "12.5", "cost": "240"})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "confirm"
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY

    # The statistics rebuild runs as a config entry background task.
    await hass.async_block_till_done(wait_background_tasks=True)
    await async_wait_recording_done(hass)

    entity_id = registry.async_get_entity_id(
        "sensor", DOMAIN, f"{DOMAIN}_electricity_consumption")
    state = hass.states.get(entity_id)
    assert float(state.state) == 12.5
    assert state.attributes["bill_count"] == 1
    assert state.attributes["latest_month"] == month

    metadata = await get_instance(hass).async_add_executor_job(
        lambda: get_metadata(hass, statistic_ids={
            f"{DOMAIN}:electricity_consumption", f"{DOMAIN}:electricity_cost"}))
    assert set(metadata) == {f"{DOMAIN}:electricity_consumption", f"{DOMAIN}:electricity_cost"}

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED
