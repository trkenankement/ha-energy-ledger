"""Smoke tests against a real Home Assistant: setup, one bill, restart, repairs, unload."""
from datetime import UTC, datetime, timedelta
from io import BytesIO
import json
from pathlib import Path
from unittest.mock import patch
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

import aiohttp

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import get_metadata, statistics_during_period
from homeassistant.components.repairs import repairs_flow_manager
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.translation import async_get_translations
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.energy_ledger.const import (DOMAIN, PROJECTION_VERSION,
                                                   STORAGE_MINOR_VERSION, STORAGE_VERSION)

COMPONENT = Path(__file__).resolve().parents[1] / "custom_components" / DOMAIN
# Read at import time: file I/O inside a test would run in the event loop.
STRINGS = json.loads((COMPONENT / "strings.json").read_text(encoding="utf-8"))
SENSOR_UNIQUE_IDS = {
    f"{DOMAIN}_{kind}_{metric}"
    for kind in ("electricity", "gas", "water")
    for metric in ("consumption", "cost")
} | {f"{DOMAIN}_gas_consumption_kwh"}
ELECTRICITY_IDS = {f"{DOMAIN}:electricity_consumption", f"{DOMAIN}:electricity_cost"}


def filled_template():
    """The repository's Excel template with two bills typed in, as an upload would send it.

    Two months back is a valid bill period in every time zone.
    """
    today = datetime.now(UTC)
    serial = today.year * 12 + today.month - 3
    month = f"{serial // 12}-{serial % 12 + 1:02d}"
    template = Path(__file__).resolve().parents[1] / "examples" / "fatura-sablonu.xlsx"
    with ZipFile(template) as book:
        parts = {name: book.read(name) for name in book.namelist()}
    sheet = parts["xl/worksheets/sheet1.xml"].decode()

    def text(ref, value, style=""):
        return f'<c r="{ref}"{style} t="inlineStr"><is><t>{escape(value)}</t></is></c>'

    for number, (kind, unit, usage, cost) in {2: ("Elektrik", "kWh", "210", "640.25"),
                                              3: ("Su", "m³", "6", "396")}.items():
        empty = (f'<row r="{number}"><c r="B{number}" s="2" t="n"></c>'
                 f'<c r="D{number}" s="3"/><c r="E{number}" s="3"/></row>')
        assert empty in sheet
        sheet = sheet.replace(empty, (
            f'<row r="{number}">{text(f"A{number}", kind)}{text(f"B{number}", month, ' s="2"')}'
            f'{text(f"C{number}", unit)}<c r="D{number}" s="3"><v>{usage}</v></c>'
            f'<c r="E{number}" s="3"><v>{cost}</v></c></row>'))
    parts["xl/worksheets/sheet1.xml"] = sheet.encode()
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as book:
        for name, data in parts.items():
            book.writestr(name, data)
    return month, buffer.getvalue()


# Built at import time: file I/O inside a test would run in the event loop.
WORKBOOK_MONTH, WORKBOOK = filled_template()


def previous_month():
    return (dt_util.now().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")


def add_entry(hass):
    entry = MockConfigEntry(domain=DOMAIN, title="Energy Ledger", unique_id=DOMAIN,
                            data={"currency": "TRY", "timezone": hass.config.time_zone})
    entry.add_to_hass(hass)
    return entry


def store_ledger(hass_storage, entry, data):
    key = f"{DOMAIN}.{entry.entry_id}"
    hass_storage[key] = {"version": STORAGE_VERSION, "minor_version": STORAGE_MINOR_VERSION,
                         "key": key, "data": data}
    return key


async def electricity_statistics(hass):
    """Return the metadata and the latest hourly sums of the electricity series."""
    await async_wait_recording_done(hass)
    instance = get_instance(hass)
    metadata = await instance.async_add_executor_job(
        lambda: get_metadata(hass, statistic_ids=ELECTRICITY_IDS))
    rows = await instance.async_add_executor_job(
        statistics_during_period, hass, dt_util.utcnow() - timedelta(days=400), None,
        ELECTRICITY_IDS, "hour", None, {"sum"})
    sums = {statistic_id: rows[statistic_id][-1]["sum"] for statistic_id in rows}
    return metadata, sums


def entity_state(hass, unique_id):
    entity_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, unique_id)
    return hass.states.get(entity_id)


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
    entry = add_entry(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED

    registry = er.async_get(hass)
    entities = er.async_entries_for_config_entry(registry, entry.entry_id)
    assert {entity.unique_id for entity in entities} == SENSOR_UNIQUE_IDS
    assert len({entity.device_id for entity in entities}) == 1
    # Device and entity names come from the translation keys.
    device = dr.async_get(hass).async_get(entities[0].device_id)
    assert device.name == "Energy Ledger"
    assert device.entry_type is dr.DeviceEntryType.SERVICE
    state = entity_state(hass, f"{DOMAIN}_electricity_consumption")
    assert state.attributes["friendly_name"] == "Energy Ledger Electricity consumption (all bills)"

    month = previous_month()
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

    # The summary sensor follows the saved bill at once.
    state = entity_state(hass, f"{DOMAIN}_electricity_consumption")
    assert float(state.state) == 12.5
    assert state.attributes["bill_count"] == 1
    assert state.attributes["latest_month"] == month

    # The statistics rebuild runs as a config entry background task.
    await hass.async_block_till_done(wait_background_tasks=True)
    metadata, sums = await electricity_statistics(hass)
    assert set(metadata) == ELECTRICITY_IDS
    meta = metadata[f"{DOMAIN}:electricity_consumption"][1]
    assert (meta["source"], meta["unit_of_measurement"], meta["unit_class"], meta["has_sum"]) == (
        DOMAIN, "kWh", "energy", True)
    assert metadata[f"{DOMAIN}:electricity_cost"][1]["unit_of_measurement"] == "TRY"
    assert sums == {f"{DOMAIN}:electricity_consumption": 12.5, f"{DOMAIN}:electricity_cost": 240}

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_restart_rebuilds_statistics_after_home_assistant_starts(hass, hass_storage):
    """A ledger from an older projection is rebuilt once HA has started."""
    month = previous_month()
    entry = add_entry(hass)
    key = store_ledger(hass_storage, entry, {
        "records": [{"kind": "electricity", "month": month, "unit": "kWh",
                     "consumption": "30", "cost": "450", "deleted": False}],
        "projection_version": PROJECTION_VERSION - 1,
    })
    hass.set_state(CoreState.not_running)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.state is ConfigEntryState.LOADED
    assert float(entity_state(hass, f"{DOMAIN}_electricity_cost").state) == 450
    # Nothing is rebuilt before Home Assistant has started.
    assert hass_storage[key]["data"]["projection_version"] == PROJECTION_VERSION - 1

    hass.set_state(CoreState.running)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await hass.async_block_till_done(wait_background_tasks=True)
    _, sums = await electricity_statistics(hass)
    assert sums == {f"{DOMAIN}:electricity_consumption": 30, f"{DOMAIN}:electricity_cost": 450}
    assert hass_storage[key]["data"]["projection_version"] == PROJECTION_VERSION
    assert hass_storage[key]["data"]["records"][0]["consumption"] == "30"


@pytest.mark.expected_log("could not be read")
async def test_unreadable_ledger_fails_setup_with_translated_repair(hass, hass_storage):
    entry = add_entry(hass)
    key = store_ledger(hass_storage, entry, {"records": "not a list"})
    path = f".storage/{key}"

    assert not await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    # Home Assistant drops the trailing full stop of translated exception messages.
    assert entry.reason == (f"The bill file {path} could not be read. It was not changed; "
                            "see Settings > Repairs")
    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"corrupt_storage_{entry.entry_id}")
    assert issue is not None
    assert (issue.translation_key, issue.is_fixable, issue.severity) == (
        "corrupt_storage", False, ir.IssueSeverity.ERROR)
    assert issue.translation_placeholders == {"path": path}
    # The unreadable file is left exactly as it was.
    assert hass_storage[key]["data"] == {"records": "not a list"}

    # The options flow explains why bills cannot be changed.
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_loaded"


@pytest.mark.parametrize("language", ["en", "tr"])
async def test_translations_load_for_every_category(hass, language):
    """Home Assistant's own loader finds every string the integration refers to."""
    loaded = {}
    for category in ("title", "config", "options", "selector", "exceptions", "issues",
                     "device", "entity"):
        loaded |= await async_get_translations(hass, language, category, [DOMAIN])

    def flatten(data, prefix):
        for name, value in data.items():
            if isinstance(value, dict):
                yield from flatten(value, f"{prefix}.{name}")
            else:
                yield f"{prefix}.{name}"

    expected = set(flatten(STRINGS, f"component.{DOMAIN}"))
    assert expected <= set(loaded)
    assert all(loaded[key].strip() for key in expected)
    if language == "tr":
        assert loaded[f"component.{DOMAIN}.device.ledger.name"] == "Fatura Defteri"


def ledger_keys(hass_storage):
    """Stand-in for listing .storage: the mock Store keeps files in hass_storage."""
    return lambda _directory: sorted(key for key in hass_storage if key.startswith(f"{DOMAIN}."))


async def test_readded_integration_keeps_history_and_adopts_earlier_bills(hass, hass_storage):
    """Removing and re-adding the integration must not wipe Energy history or bills."""
    month = previous_month()
    bill = {"kind": "electricity", "month": month, "unit": "kWh",
            "consumption": "30", "cost": "450", "deleted": False}
    old_entry = add_entry(hass)
    old_key = store_ledger(hass_storage, old_entry, {"records": [bill]})
    with patch(f"custom_components.{DOMAIN}._ledger_store_keys", ledger_keys(hass_storage)):
        assert await hass.config_entries.async_setup(old_entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        _, sums = await electricity_statistics(hass)
        assert sums == {f"{DOMAIN}:electricity_consumption": 30, f"{DOMAIN}:electricity_cost": 450}
        assert await hass.config_entries.async_remove(old_entry.entry_id)
        await hass.async_block_till_done()
        old_file = json.loads(json.dumps(hass_storage[old_key]))

        entry = add_entry(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert entry.state is ConfigEntryState.LOADED
        # The new, empty ledger neither clears the old statistics nor writes a file.
        _, sums = await electricity_statistics(hass)
        assert sums == {f"{DOMAIN}:electricity_consumption": 30, f"{DOMAIN}:electricity_cost": 450}
        assert f"{DOMAIN}.{entry.entry_id}" not in hass_storage

        issue_id = f"orphaned_ledger_{old_entry.entry_id}"
        issue = ir.async_get(hass).async_get_issue(DOMAIN, issue_id)
        assert (issue.translation_key, issue.is_fixable, issue.severity) == (
            "orphaned_ledger", True, ir.IssueSeverity.WARNING)
        assert issue.translation_placeholders == {"path": f".storage/{old_key}", "count": "1"}

        assert await async_setup_component(hass, "repairs", {})
        flows = repairs_flow_manager(hass)
        result = await flows.async_init(DOMAIN, context={"issue_id": issue_id})
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "confirm"
        assert result["description_placeholders"] == issue.translation_placeholders
        result = await flows.async_configure(result["flow_id"], {})
        assert result["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done(wait_background_tasks=True)

    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None
    new_file = hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"]
    assert new_file["records"] == [bill]
    assert new_file["projection_version"] == PROJECTION_VERSION
    assert float(entity_state(hass, f"{DOMAIN}_electricity_cost").state) == 450
    _, sums = await electricity_statistics(hass)
    assert sums == {f"{DOMAIN}:electricity_consumption": 30, f"{DOMAIN}:electricity_cost": 450}
    # The earlier file is only read: never changed or deleted.
    assert hass_storage[old_key] == old_file


async def electricity_starts(hass):
    """Start times of the hourly electricity consumption statistics."""
    await async_wait_recording_done(hass)
    statistic_id = f"{DOMAIN}:electricity_consumption"
    rows = await get_instance(hass).async_add_executor_job(
        statistics_during_period, hass, dt_util.utcnow() - timedelta(days=400), None,
        {statistic_id}, "hour", None, {"sum"})
    return {dt_util.utc_from_timestamp(row["start"]): row["sum"] for row in rows[statistic_id]}


def month_start(month, zone):
    return dt_util.parse_datetime(f"{month}-01T00:00:00").replace(
        tzinfo=dt_util.get_default_time_zone() if zone is None else zone)


async def test_ledger_follows_home_assistant_time_zone(hass, hass_storage):
    """Bills are placed at month starts of HA's current zone, also after a change."""
    month = previous_month()
    entry = MockConfigEntry(domain=DOMAIN, title="Energy Ledger", unique_id=DOMAIN,
                            data={"currency": "TRY", "timezone": "Europe/Istanbul"})
    entry.add_to_hass(hass)
    key = store_ledger(hass_storage, entry, {
        "records": [{"kind": "electricity", "month": month, "unit": "kWh",
                     "consumption": "30", "cost": "450", "deleted": False}],
        "projection_version": PROJECTION_VERSION,
    })
    assert hass.config.time_zone != "Europe/Istanbul"
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.data == {"currency": "TRY", "timezone": hass.config.time_zone}
    assert hass_storage[key]["data"]["projection_version"] == PROJECTION_VERSION
    starts = await electricity_starts(hass)
    local_start = month_start(month, None)
    assert starts[dt_util.as_utc(local_start)] == 30
    assert min(starts) == dt_util.as_utc(local_start) - timedelta(hours=1)

    # A zone changed in the UI applies at once: the entry reloads and rebuilds.
    await hass.config.async_update(time_zone="Europe/Istanbul")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.state is ConfigEntryState.LOADED
    assert entry.data["timezone"] == "Europe/Istanbul"
    starts = await electricity_starts(hass)
    istanbul_start = dt_util.as_utc(month_start(month, dt_util.get_time_zone("Europe/Istanbul")))
    assert starts[istanbul_start] == 30
    assert min(starts) == istanbul_start - timedelta(hours=1)
    assert float(entity_state(hass, f"{DOMAIN}_electricity_consumption").state) == 30


async def test_excel_import_uploads_reviews_and_records_bills(hass, hass_client, hass_storage):
    """Upload a filled template through file_upload, review it and save it."""
    entry = add_entry(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    form = aiohttp.FormData()
    form.add_field("file", WORKBOOK, filename="faturalar.xlsx",
                   content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    client = await hass_client()
    response = await client.post("/api/file_upload", data=form)
    assert response.status == 200
    file_id = (await response.json())["file_id"]

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "import_excel"})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "import_excel"
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"workbook": file_id})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "import_confirm"
    assert result["errors"] == {}
    placeholders = result["description_placeholders"]
    assert (placeholders["count"], placeholders["replaced"], placeholders["warning"]) == ("2", "0", "")
    assert placeholders["summary"] == (f"{WORKBOOK_MONTH} · Electricity · 210 kWh · 640.25 TRY\n\n"
                                       f"{WORKBOOK_MONTH} · Water · 6 m³ · 396.00 TRY")
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done(wait_background_tasks=True)

    stored = hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"]
    assert [(row["kind"], row["month"], row["consumption"], row["cost"]) for row in stored["records"]] == [
        ("electricity", WORKBOOK_MONTH, "210", "640.25"), ("water", WORKBOOK_MONTH, "6", "396")]
    # An Excel import can be undone.
    assert len(stored["excel_undo"]["changes"]) == 2
    assert float(entity_state(hass, f"{DOMAIN}_electricity_consumption").state) == 210
    assert float(entity_state(hass, f"{DOMAIN}_water_cost").state) == 396
    _, sums = await electricity_statistics(hass)
    assert sums == {f"{DOMAIN}:electricity_consumption": 210, f"{DOMAIN}:electricity_cost": 640.25}

    # The upload is consumed: the same file id cannot be imported twice.
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "import_excel"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"workbook": file_id})
    assert result["step_id"] == "import_excel"
    assert result["errors"] == {"base": "invalid_workbook"}
