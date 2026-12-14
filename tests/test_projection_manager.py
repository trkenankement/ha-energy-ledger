"""Execute the real manager against isolated Store/SQLite Recorder doubles.

Recorder imports upsert only supplied timestamps, matching HA 2026.10's public
API. These regressions exercise persistence and orchestration without claiming
live Home Assistant acceptance or importing optional HA runtime dependencies.
"""
import ast
import asyncio
from copy import deepcopy
from functools import partial
from datetime import datetime, timedelta, timezone
import importlib.util
import logging
import os
from pathlib import Path
import re
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

COMPONENT = Path(__file__).resolve().parents[1] / "custom_components/energy_ledger"
TZ = ZoneInfo("Europe/Istanbul")


def module(name):
    spec = importlib.util.spec_from_file_location(name, COMPONENT / f"{name}.py")
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


ledger, const = module("ledger"), module("const")


class StoreDouble:
    def __init__(self, *_args, **kwargs):
        self.private = kwargs.get("private", False)
        self.data = None
        self.fail_dirty_save = False
        self.swallow_dirty_save_error = False
        self.fail_clean_save = False

    async def async_load(self):
        return deepcopy(self.data)

    async def async_save(self, data):
        if "projection_version" not in data and self.fail_dirty_save:
            self.fail_dirty_save = False
            raise OSError("Store write failed")
        if "projection_version" in data and self.fail_clean_save:
            self.fail_clean_save = False
            raise OSError("Projection marker write failed")
        if "projection_version" not in data and self.swallow_dirty_save_error:
            self.swallow_dirty_save_error = False
            return
        self.data = deepcopy(data)


class RecorderDouble:
    def __init__(self):
        self.db = sqlite3.connect(":memory:")
        self.db.execute("CREATE TABLE stats (id TEXT, start REAL, total REAL, PRIMARY KEY(id, start))")
        self.pending = []
        self.clears = []
        self.fail_clear = False
        self.fail_drain = False

    def import_statistics(self, _hass, metadata, values):
        self.pending.append((metadata["statistic_id"], deepcopy(values)))

    def flush(self):
        for name, values in self.pending:
            self.db.executemany(
                "INSERT INTO stats VALUES (?, ?, ?) "
                "ON CONFLICT(id, start) DO UPDATE SET total=excluded.total",
                [(name, row["start"].timestamp(), row["sum"]) for row in values],
            )
        self.pending.clear()

    def async_clear_statistics(self, names, on_done):
        if self.fail_clear:
            self.fail_clear = False
            raise RuntimeError("Recorder clear failed")
        self.flush()  # Older queued imports run before the queued clear.
        self.clears.append(set(names))
        self.db.executemany("DELETE FROM stats WHERE id=?", [(name,) for name in names])
        on_done()

    async def async_block_till_done(self):
        if self.fail_drain:
            self.fail_drain = False
            raise RuntimeError("Recorder drain failed")
        self.flush()

    def total_before(self, name, moment):
        row = self.db.execute(
            "SELECT total FROM stats WHERE id=? AND start<? ORDER BY start DESC LIMIT 1",
            (name, moment.timestamp()),
        ).fetchone()
        return row[0] if row else 0

    def monthly(self, metric, month):
        start = datetime.fromisoformat(month + "-01").replace(tzinfo=TZ)
        end = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
        name = f"energy_ledger:gas_{metric}"
        return self.total_before(name, end) - self.total_before(name, start)


class HassDouble:
    def __init__(self):
        self.loop = asyncio.get_running_loop()
        self.recorder = RecorderDouble()
        self.is_running = True
        self.notifications = []
        self.now = datetime(2026, 1, 31, 23, 30, tzinfo=TZ)
        self.config = SimpleNamespace(time_zone="Europe/Istanbul")
        self.config_entries = SimpleNamespace(async_update_entry=self.update_entry)
        self.listeners = []
        self.bus = SimpleNamespace(async_listen=lambda event, listener: (
            self.listeners.append((event, listener)) or (lambda: None)))

    @staticmethod
    def update_entry(entry, *, data):
        entry.data = data

    async def async_add_executor_job(self, function, *args):
        return function(*args)


def manager_class(hass):
    return component_namespace(hass)["LedgerManager"]


def component_namespace(hass, extra=None):
    # Compile the actual classes and functions rather than copying behavior into tests.
    source = ast.parse((COMPONENT / "__init__.py").read_text(encoding="utf-8"))
    classes = ast.Module(body=[node for node in source.body if isinstance(
        node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) or (
        isinstance(node, ast.Assign) and node.targets[0].id != "_LOGGER")], type_ignores=[])
    namespace = {
        "asyncio": asyncio, "deepcopy": deepcopy, "partial": partial, "ZoneInfo": ZoneInfo,
        "os": os, "re": re,
        "callback": lambda function: function,
        "HomeAssistantError": HomeAssistantErrorDouble,
        "Store": StoreDouble, "dt_util": SimpleNamespace(utcnow=lambda: hass.now),
        "get_instance": lambda _hass: hass.recorder,
        "async_add_external_statistics": hass.recorder.import_statistics,
        "StatisticMeanType": SimpleNamespace(NONE=0),
        "async_dispatcher_send": lambda _hass, signal: hass.notifications.append(signal),
        "_LOGGER": logging.getLogger("energy_ledger_test"),
        "EVENT_CORE_CONFIG_UPDATE": "core_config_updated",
    }
    namespace.update({name: value for name, value in vars(ledger).items() if not name.startswith("_")})
    namespace.update({name: value for name, value in vars(const).items() if name.isupper()})
    namespace.update(extra or {})
    exec(compile(classes, str(COMPONENT / "__init__.py"), "exec"), namespace)
    return namespace


class EntryDouble(SimpleNamespace):
    """Track background tasks like ConfigEntry.async_create_background_task."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.tasks = []

    def async_create_background_task(self, _hass, target, name):
        task = asyncio.get_running_loop().create_task(target, name=name)
        self.tasks.append(task)
        return task


class ProjectionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.hass = HassDouble()
        self.raw_manager_type = manager_class(self.hass)
        self.manager_type = self.settling(self.raw_manager_type)
        self.entry = EntryDouble(entry_id="synthetic", data={"timezone": "Europe/Istanbul", "currency": "TRY"})
        self.manager = self.manager_type(self.hass, self.entry)
        await self.manager.load()
        await self.manager.migrate_projection(self.hass)

    def settling(self, base):
        """Most tests check statistics right after a commit: wait for the rebuild."""
        test = self

        class Settled(base):
            pass

        for name in ("save_record", "save_records", "delete_record", "undo_excel_import"):
            async def method(manager, *args, _name=name, **kwargs):
                try:
                    return await getattr(base, _name)(manager, *args, **kwargs)
                finally:
                    await test.settle()
            setattr(Settled, name, method)
        return Settled

    async def settle(self):
        """Wait for statistics rebuilds that commits scheduled in the background."""
        while pending := [task for task in self.entry.tasks if not task.done()]:
            await asyncio.gather(*pending)

    async def asyncTearDown(self):
        self.hass.recorder.db.close()

    async def save(self, month, usage, cost=None):
        await self.manager.save_record({"kind": "gas", "month": month,
                                        "consumption": str(usage), "cost": str(cost if cost is not None else usage * 10)})

    async def seed_two_months_with_old_hourly_tails(self):
        await self.save("2026-01", 100)
        self.hass.now = datetime(2026, 2, 15, 12, tzinfo=TZ)
        await self.manager.refresh(None)
        self.hass.recorder.flush()
        await self.save("2026-02", 100)
        self.hass.now += timedelta(hours=2)
        await self.manager.refresh(None)
        self.hass.recorder.flush()
        self.hass.now += timedelta(days=1)

    def assert_months(self, january, february):
        self.assertEqual(self.hass.recorder.monthly("consumption", "2026-01"), january)
        self.assertEqual(self.hass.recorder.monthly("consumption", "2026-02"), february)
        self.assertEqual(self.hass.recorder.monthly("cost", "2026-01"), january * 10)
        self.assertEqual(self.hass.recorder.monthly("cost", "2026-02"), february * 10)

    async def test_storage_is_private_and_partial_payload_is_not_treated_as_empty(self):
        self.assertTrue(self.manager.store.private)
        self.manager.store.data = {"projection_version": const.PROJECTION_VERSION}
        with self.assertRaisesRegex(ValueError, "invalid_storage"):
            await self.manager.load()

    async def test_stale_admin_review_does_not_overwrite_newer_bill_for_any_operation(self):
        await self.save("2026-01", 100)
        reviewed = ledger.record_versions(self.manager.records, [("gas", "2026-01")])
        await self.save("2026-01", 200)
        current = deepcopy(self.manager.store.data)
        clears = len(self.hass.recorder.clears)
        proposal = {"kind": "gas", "month": "2026-01", "consumption": "300", "cost": "3000"}
        for operation, args in ((self.manager.save_record, (proposal,)),
                                (self.manager.save_records, ([proposal],)),
                                (self.manager.delete_record, ("gas", "2026-01"))):
            with self.assertRaisesRegex(ValueError, "record_changed"):
                await operation(*args, reviewed=reviewed)
        self.assertEqual(self.manager.store.data, current)
        self.assertEqual(len(self.hass.recorder.clears), clears)
        updated_review = ledger.record_versions(self.manager.records, [("gas", "2026-01")])
        await self.manager.save_record(proposal, reviewed=updated_review)
        self.assertEqual(self.manager.records[0]["consumption"], "300")

    async def test_unrelated_bill_does_not_invalidate_review(self):
        await self.save("2026-01", 100)
        reviewed = ledger.record_versions(self.manager.records, [("gas", "2026-01")])
        await self.save("2025-12", 50)
        await self.manager.delete_record("gas", "2026-01", reviewed=reviewed)
        self.assertEqual([record["deleted"] for record in self.manager.records], [False, True])

    async def test_correction_replaces_old_tails_and_preserves_other_integrations(self):
        await self.seed_two_months_with_old_hourly_tails()
        self.hass.recorder.db.execute("INSERT INTO stats VALUES ('other:usage', 0, 987)")
        await self.save("2026-01", 200)
        self.assert_months(200, 100)
        self.assertEqual(self.hass.recorder.db.execute("SELECT total FROM stats WHERE id='other:usage'").fetchone()[0], 987)
        expected = {f"energy_ledger:{kind}_{metric}" for kind in ledger.KINDS for metric in ("consumption", "cost")}
        expected.add("energy_ledger:gas_consumption_kwh")
        self.assertTrue(all(names == expected for names in self.hass.recorder.clears))

    async def test_mixed_gas_units_publish_separate_series_and_one_cost(self):
        recorder = self.hass.recorder
        await self.save("2026-01", 11, 90)
        self.hass.now = datetime(2026, 2, 17, 12, tzinfo=TZ)
        row = {"kind": "gas", "month": "2026-02", "unit": "kWh", "consumption": "125", "cost": "500"}
        await self.manager.save_records([row])
        self.assertEqual(recorder.monthly("consumption", "2026-01"), 11)
        self.assertEqual(recorder.monthly("consumption", "2026-02"), 0)
        self.assertEqual(recorder.monthly("consumption_kwh", "2026-01"), 0)
        self.assertEqual(recorder.monthly("consumption_kwh", "2026-02"), 125)
        self.assertEqual(recorder.monthly("cost", "2026-01"), 90)
        self.assertEqual(recorder.monthly("cost", "2026-02"), 500)
        self.hass.now += timedelta(hours=1)
        await self.manager.refresh(None)
        self.assertTrue(all(len(points) == 1 for _, points in recorder.pending))
        recorder.flush()
        await self.manager.save_record(row | {"unit": "m³", "consumption": "10", "cost": "499"})
        self.assertEqual(len(self.manager.records), 2)
        self.assertEqual(recorder.monthly("consumption", "2026-02"), 10)
        self.assertEqual(recorder.monthly("cost", "2026-02"), 499)
        self.assertIsNone(recorder.db.execute("SELECT 1 FROM stats WHERE id=?",
                                            ("energy_ledger:gas_consumption_kwh",)).fetchone())

    async def test_gas_unit_change_invalidates_confirmation_even_if_values_match(self):
        await self.save("2026-01", 12, 120)
        reviewed = ledger.record_versions(self.manager.records, [("gas", "2026-01")])
        row = {"kind": "gas", "month": "2026-01", "consumption": "12", "cost": "120"}
        await self.manager.save_record(row | {"unit": "kWh"})
        with self.assertRaisesRegex(ValueError, "record_changed"):
            await self.manager.save_record(row, reviewed=reviewed)

    async def test_delete_rebuilds_consumption_and_cost(self):
        await self.seed_two_months_with_old_hourly_tails()
        await self.manager.delete_record("gas", "2026-01")
        self.assert_months(0, 100)
        self.assertTrue(self.manager.records[0]["deleted"])

    async def test_backdated_import_clears_the_former_baseline(self):
        await self.seed_two_months_with_old_hourly_tails()
        await self.manager.save_records([dict(kind="gas", month="2025-12", consumption="50", cost="500")])
        self.assertEqual(self.hass.recorder.monthly("consumption", "2025-12"), 50)
        self.assert_months(100, 100)

    async def test_same_bill_is_a_noop_and_hourly_refresh_is_incremental(self):
        await self.save("2026-01", 100)
        count = len(self.hass.recorder.clears)
        await self.save("2026-01", 100)
        self.hass.now += timedelta(hours=1)
        await self.manager.refresh(None)
        self.hass.recorder.flush()
        self.assertEqual(len(self.hass.recorder.clears), count)
        self.assertEqual(self.hass.recorder.monthly("consumption", "2026-01"), 100)

    async def test_clear_failure_persists_dirty_ledger_and_hourly_refresh_recovers(self):
        await self.seed_two_months_with_old_hourly_tails()
        self.hass.recorder.fail_clear = True
        with self.assertLogs("energy_ledger_test", "ERROR"):
            await self.save("2026-01", 200)  # Saved bills are not reported as failed.
        self.assertNotIn("projection_version", self.manager.store.data)
        self.assertFalse(self.manager.projection_ready)
        self.assertEqual(self.manager.store.data["records"][0]["consumption"], "200")
        self.assertTrue(self.hass.notifications)
        await self.manager.refresh(None)
        self.assert_months(200, 100)
        self.assertTrue(self.manager.projection_ready)
        self.assertEqual(self.manager.store.data["projection_version"], const.PROJECTION_VERSION)

    async def test_restart_recovers_a_dirty_projection_after_startup(self):
        await self.seed_two_months_with_old_hourly_tails()
        self.hass.recorder.fail_clear = True
        with self.assertLogs("energy_ledger_test", "ERROR"):
            await self.save("2026-01", 200)
        restarted = self.manager_type(self.hass, self.entry)
        restarted.store.data = deepcopy(self.manager.store.data)
        before = len(self.hass.recorder.clears)
        self.assertTrue(await restarted.load())
        self.assertEqual(len(self.hass.recorder.clears), before)
        await restarted.migrate_projection(self.hass)
        self.assert_months(200, 100)

    async def test_projection_v2_is_rebuilt_without_changing_bill_rows(self):
        await self.seed_two_months_with_old_hourly_tails()
        self.manager.store.data["projection_version"] = 2
        original = deepcopy(self.manager.store.data["records"])
        restarted = self.manager_type(self.hass, self.entry)
        restarted.store.data = deepcopy(self.manager.store.data)
        before = len(self.hass.recorder.clears)
        self.assertTrue(await restarted.load())
        self.assertEqual(len(self.hass.recorder.clears), before)
        await restarted.migrate_projection(self.hass)
        self.assertEqual(restarted.store.data["records"], original)
        self.assertEqual(restarted.store.data["projection_version"], 3)

    async def test_recorder_drain_failure_is_retried(self):
        await self.seed_two_months_with_old_hourly_tails()
        self.hass.recorder.fail_drain = True
        with self.assertLogs("energy_ledger_test", "ERROR"):
            await self.save("2026-01", 200)
        self.assertNotIn("projection_version", self.manager.store.data)
        await self.manager.refresh(None)
        self.assert_months(200, 100)

    async def test_final_marker_write_failure_is_retried(self):
        await self.seed_two_months_with_old_hourly_tails()
        self.manager.store.fail_clean_save = True
        with self.assertLogs("energy_ledger_test", "ERROR"):
            await self.save("2026-01", 200)
        self.assertNotIn("projection_version", self.manager.store.data)
        self.assertFalse(self.manager.projection_ready)
        await self.manager.refresh(None)
        self.assert_months(200, 100)

    async def test_failed_bill_save_does_not_clear_history_or_change_memory(self):
        await self.seed_two_months_with_old_hourly_tails()
        snapshot = deepcopy(self.manager.records)
        clears = len(self.hass.recorder.clears)
        self.manager.store.fail_dirty_save = True
        with self.assertRaises(ledger.LedgerWriteUnverified) as raised:
            await self.save("2026-01", 200)
        self.assertIsInstance(raised.exception.__cause__, OSError)
        self.assertNotIsInstance(raised.exception, OSError)
        self.assertEqual(self.manager.records, snapshot)
        self.assertEqual(len(self.hass.recorder.clears), clears)
        self.assert_months(100, 100)

    async def test_startup_edit_defers_recorder_rebuild(self):
        self.hass.is_running = False
        clears = len(self.hass.recorder.clears)
        await self.save("2026-01", 100)
        await self.manager.refresh(None)
        self.assertEqual(len(self.hass.recorder.clears), clears)
        self.assertNotIn("projection_version", self.manager.store.data)
        self.hass.is_running = True
        await self.manager.migrate_projection(self.hass)
        self.assertEqual(self.hass.recorder.monthly("consumption", "2026-01"), 100)

    async def test_failed_readback_reports_unverified_save(self):
        clears = len(self.hass.recorder.clears)
        for error in (OSError("read failed"), HomeAssistantErrorDouble("load failed")):
            with self.subTest(error=type(error).__name__):
                self.manager.store.async_load = AsyncMock(side_effect=error)
                with self.assertRaises(ledger.LedgerWriteUnverified) as raised:
                    await self.save("2026-01", 100)
                self.assertIs(raised.exception.__cause__, error)
                self.assertEqual(self.manager.records, [])
                self.assertEqual(len(self.hass.recorder.clears), clears)

    async def test_concurrent_corrections_replace_instead_of_accumulating(self):
        await asyncio.gather(*(self.save("2026-01", value) for value in range(10, 20)))
        self.assertEqual(len(self.manager.records), 1)
        self.assertEqual(self.hass.recorder.monthly("consumption", "2026-01"), 19)
        self.assertEqual(self.manager.store.data["records"], self.manager.records)

    @staticmethod
    def bill(month, usage, unit="m³"):
        return dict(kind="gas", month=month, unit=unit, consumption=str(usage),
                    cost=str(float(usage) * 10))

    async def test_excel_undo_restores_overwrites_and_removes_new_series_after_restart(self):
        await self.save("2026-01", 100)
        self.hass.now = datetime(2026, 2, 15, 12, tzinfo=TZ)
        await self.manager.save_records([self.bill("2026-01", 200),
                                         self.bill("2026-02", 300, "kWh")], track_excel=True)
        preview = self.manager.preview_excel_undo()
        first, second = preview["changes"]
        self.assertEqual(first["before"]["consumption"], "100")
        self.assertEqual(first["after"]["consumption"], "200")
        self.assertIsNone(second["before"])
        self.assertEqual(self.hass.recorder.monthly("consumption_kwh", "2026-02"), 300)
        restarted = self.manager_type(self.hass, self.entry)
        restarted.store.data = deepcopy(self.manager.store.data)
        self.assertFalse(await restarted.load())
        self.assertEqual(restarted.preview_excel_undo(), preview)
        self.assertEqual(await restarted.undo_excel_import(preview["token"]), 2)
        self.assertNotIn("excel_undo", restarted.store.data)
        self.assertEqual(restarted.records, [first["before"]])
        self.assert_months(100, 0)
        self.assertIsNone(self.hass.recorder.db.execute("SELECT 1 FROM stats WHERE id=?",
                                                       ("energy_ledger:gas_consumption_kwh",)).fetchone())
        with self.assertRaisesRegex(ValueError, "undo_unavailable"):
            await restarted.undo_excel_import(preview["token"])

    async def test_excel_undo_skips_edits_even_if_values_are_later_restored(self):
        january, december = self.bill("2026-01", 200), self.bill("2025-12", 300)
        await self.manager.save_records([january, december], track_excel=True)
        stale = self.manager.preview_excel_undo()
        await self.save("2026-01", 201)
        await self.manager.save_record(january)
        await self.save("2025-11", 777)
        with self.assertRaisesRegex(ValueError, "undo_changed"):
            await self.manager.undo_excel_import(stale["token"])
        preview = self.manager.preview_excel_undo()
        self.assertEqual(preview["skipped"], 1)
        self.assertEqual(len(preview["changes"]), 1)
        self.assertEqual(preview["changes"][0]["after"]["month"], "2025-12")
        self.assertEqual(await self.manager.undo_excel_import(preview["token"]), 1)
        self.assertEqual([(row["month"], row["consumption"]) for row in self.manager.records],
                         [("2025-11", "777"), ("2026-01", "200")])

    async def test_excel_undo_deleted_bill_restores_tombstone(self):
        await self.save("2026-01", 100)
        await self.manager.delete_record("gas", "2026-01")
        original = deepcopy(self.manager.records)
        await self.manager.save_records([self.bill("2026-01", 200)], track_excel=True)
        preview = self.manager.preview_excel_undo()
        self.assertTrue(preview["changes"][0]["before"]["deleted"])
        await self.manager.undo_excel_import(preview["token"])
        self.assertEqual(self.manager.records, original)
        self.assert_months(0, 0)

    async def test_noop_excel_keeps_last_changing_import_and_unrelated_edits_keep_token(self):
        row = self.bill("2026-01", 200)
        await self.manager.save_records([row], track_excel=True)
        preview = self.manager.preview_excel_undo()
        await self.manager.save_records([row | {"consumption": "200.00", "cost": "2000,00"}],
                                        track_excel=True)
        await self.manager.save_record(row | {"consumption": "200.0"})
        await self.save("2025-12", 77)
        self.assertEqual(self.manager.preview_excel_undo(), preview)
        await self.manager.save_records([row | {"consumption": "201"}], track_excel=True)
        latest = self.manager.preview_excel_undo()
        self.assertEqual(latest["changes"][0]["before"], preview["changes"][0]["after"])
        with self.assertRaisesRegex(ValueError, "undo_changed"):
            await self.manager.undo_excel_import(preview["token"])

    async def test_excel_undo_requires_fresh_review_after_delete_and_cannot_restore_edited_key(self):
        row = self.bill("2026-01", 200)
        await self.manager.save_records([row], track_excel=True)
        preview = self.manager.preview_excel_undo()
        await self.manager.delete_record("gas", "2026-01")
        with self.assertRaisesRegex(ValueError, "undo_changed"):
            await self.manager.undo_excel_import(preview["token"])
        latest = self.manager.preview_excel_undo()
        self.assertEqual(latest["changes"], [])
        self.assertEqual(latest["skipped"], 1)
        with self.assertRaisesRegex(ValueError, "undo_unavailable"):
            await self.manager.undo_excel_import(latest["token"])

    async def test_excel_import_undo_and_invalidation_fail_atomically_on_store_failure(self):
        row = self.bill("2026-01", 200)
        await self.manager.save_records([row], track_excel=True)
        token = self.manager.preview_excel_undo()["token"]
        original = deepcopy(self.manager.store.data)
        clears = len(self.hass.recorder.clears)
        for op in (lambda: self.manager.save_record(row | {"cost": "30"}),
                   lambda: self.manager.save_records([row | {"cost": "31"}], track_excel=True),
                   lambda: self.manager.undo_excel_import(token)):
            with self.subTest(operation=op):
                self.manager.store.swallow_dirty_save_error = True
                with self.assertRaisesRegex(ledger.LedgerWriteUnverified, "could not be verified"):
                    await op()
                self.assertEqual(self.manager.store.data, original)
                self.assertEqual(self.manager.records, original["records"])
                self.assertEqual(self.manager.preview_excel_undo(), original["excel_undo"])
                self.assertEqual(len(self.hass.recorder.clears), clears)

    async def test_silently_failed_save_is_detected_without_an_undo_journal(self):
        await self.save("2026-01", 100)
        self.assertNotIn("excel_undo", self.manager.store.data)
        original = deepcopy(self.manager.store.data)
        snapshot = deepcopy(self.manager.records)
        notifications, clears = len(self.hass.notifications), len(self.hass.recorder.clears)
        for operation in (lambda: self.save("2026-01", 200),
                          lambda: self.manager.delete_record("gas", "2026-01"),
                          lambda: self.manager.save_records([self.bill("2025-12", 5)])):
            with self.subTest(operation=operation):
                self.manager.store.swallow_dirty_save_error = True
                with self.assertRaisesRegex(ledger.LedgerWriteUnverified, "could not be verified"):
                    await operation()
                self.assertEqual(self.manager.store.data, original)
                self.assertEqual(self.manager.records, snapshot)
                self.assertEqual(len(self.hass.notifications), notifications)
                self.assertEqual(len(self.hass.recorder.clears), clears)

    async def test_undo_commit_survives_projection_error_and_rebuild_removes_old_statistics(self):
        await self.manager.save_records([self.bill("2026-01", 200)], track_excel=True)
        token = self.manager.preview_excel_undo()["token"]
        self.hass.recorder.fail_clear = True
        with self.assertLogs("energy_ledger_test", "ERROR"):
            self.assertEqual(await self.manager.undo_excel_import(token), 1)
        self.assertEqual(self.manager.store.data, {"records": []})
        self.assertFalse(self.manager.projection_ready)
        await self.manager.refresh(None)
        self.assert_months(0, 0)
        self.assertTrue(self.manager.projection_ready)

    async def raw_manager(self):
        manager = self.raw_manager_type(self.hass, self.entry)
        await manager.load()
        await manager.migrate_projection(self.hass)
        return manager

    async def test_commit_returns_before_statistics_rebuild_and_notifies_at_once(self):
        manager = await self.raw_manager()
        clears = len(self.hass.recorder.clears)
        await manager.save_record({"kind": "gas", "month": "2026-01", "consumption": "5", "cost": "50"})
        self.assertEqual(manager.store.data["records"][0]["consumption"], "5")
        self.assertIn(const.SIGNAL_UPDATED, self.hass.notifications)
        self.assertFalse(manager.projection_ready)
        self.assertEqual(len(self.hass.recorder.clears), clears)
        await self.settle()
        self.assertTrue(manager.projection_ready)
        self.assertEqual(self.hass.recorder.monthly("consumption", "2026-01"), 5)

    async def test_recorder_timeout_after_save_is_logged_not_reported(self):
        manager = await self.raw_manager()

        def timeout(_names, on_done):
            raise TimeoutError("Recorder did not answer")

        self.hass.recorder.async_clear_statistics = timeout
        self.assertTrue(issubclass(TimeoutError, OSError))  # Why the flow must not catch OSError.
        with self.assertLogs("energy_ledger_test", "ERROR") as logs:
            await manager.save_record({"kind": "gas", "month": "2026-01", "consumption": "5", "cost": "50"})
            await self.settle()
        self.assertIn("will be retried", logs.output[0])
        self.assertEqual(manager.records[0]["consumption"], "5")
        self.assertFalse(manager.projection_ready)
        del self.hass.recorder.async_clear_statistics
        await manager.refresh(None)
        self.assertTrue(manager.projection_ready)
        self.assertEqual(self.hass.recorder.monthly("consumption", "2026-01"), 5)

    async def test_many_commits_share_one_pending_rebuild(self):
        manager = await self.raw_manager()
        clears = len(self.hass.recorder.clears)
        await asyncio.gather(*(manager.save_record(
            {"kind": "gas", "month": "2026-01", "consumption": str(value), "cost": "1"})
            for value in range(1, 6)))
        await self.settle()
        self.assertEqual(len(self.hass.recorder.clears), clears + 1)
        self.assertEqual(self.hass.recorder.monthly("consumption", "2026-01"), 5)

    async def test_incomplete_month_hour_is_published_on_later_refresh(self):
        self.hass.now = datetime(2026, 2, 1, 0, 30, tzinfo=TZ)
        await self.save("2026-02", 100)
        self.assertEqual(self.hass.recorder.monthly("consumption", "2026-02"), 0)
        self.hass.now += timedelta(hours=1)
        await self.manager.refresh(None)
        self.hass.recorder.flush()
        self.assertEqual(self.hass.recorder.monthly("consumption", "2026-02"), 100)

    async def test_new_entry_without_bill_file_keeps_earlier_statistics(self):
        """Re-adding the integration must not wipe the Energy history of the old ledger."""
        self.hass.recorder.db.execute("INSERT INTO stats VALUES ('energy_ledger:gas_consumption', 1, 50)")
        manager = self.manager_type(self.hass, EntryDouble(
            entry_id="fresh", data={"timezone": "Europe/Istanbul", "currency": "TRY"}))
        self.assertFalse(await manager.load())
        await manager.migrate_projection(self.hass)
        await manager.refresh(None)
        self.hass.recorder.flush()
        self.assertEqual(self.hass.recorder.clears, [])
        self.assertIsNone(manager.store.data)
        self.assertEqual(self.hass.recorder.total_before("energy_ledger:gas_consumption", self.hass.now), 50)


    async def restarted(self):
        """A manager for the same entry after a restart, reading the same Store."""
        manager = self.manager_type(self.hass, self.entry)
        manager.store.data = deepcopy(self.manager.store.data)
        self.manager = manager
        return await manager.load()

    def gas_total_before(self, moment):
        return self.hass.recorder.total_before("energy_ledger:gas_consumption", moment)

    async def test_new_home_assistant_time_zone_rebuilds_bills_at_its_month_starts(self):
        await self.save("2026-01", 100)
        utc_midnight = datetime(2026, 1, 1, tzinfo=timezone.utc)
        # Istanbul (UTC+3) starts January at 21:00 UTC on 31 December.
        self.assertEqual(self.gas_total_before(utc_midnight), 100)
        clears = len(self.hass.recorder.clears)

        self.hass.config.time_zone = "Europe/London"
        self.assertTrue(await self.restarted())
        self.assertEqual(self.entry.data, {"timezone": "Europe/London", "currency": "TRY"})
        self.assertEqual(self.manager.tz, ZoneInfo("Europe/London"))
        # The marker is gone before the entry changed: a restart now still rebuilds.
        self.assertNotIn("projection_version", self.manager.store.data)
        self.assertEqual(self.manager.store.data["records"][0]["month"], "2026-01")
        self.assertTrue(await self.restarted())
        self.assertEqual(len(self.hass.recorder.clears), clears)

        await self.manager.migrate_projection(self.hass)
        self.hass.recorder.flush()
        self.assertEqual(len(self.hass.recorder.clears), clears + 1)
        self.assertEqual(self.gas_total_before(utc_midnight), 0)
        self.assertEqual(self.gas_total_before(utc_midnight + timedelta(hours=1)), 100)
        self.assertEqual(self.manager.store.data["projection_version"], const.PROJECTION_VERSION)
        self.assertFalse(await self.restarted())

    async def test_unusable_home_assistant_time_zone_keeps_the_saved_zone(self):
        await self.save("2026-01", 100)
        stored = deepcopy(self.manager.store.data)
        self.hass.config.time_zone = "Asia/Kathmandu"  # UTC+05:45
        with self.assertLogs("energy_ledger_test", "WARNING") as logs:
            self.assertFalse(await self.restarted())
        self.assertIn("Asia/Kathmandu", logs.output[0])
        self.assertEqual(self.manager.declined_zone, "Asia/Kathmandu")
        self.assertEqual(self.entry.data["timezone"], "Europe/Istanbul")
        self.assertEqual(self.manager.tz, TZ)
        self.assertEqual(self.manager.store.data, stored)

    async def test_failed_marker_write_keeps_the_saved_zone_until_next_start(self):
        await self.save("2026-01", 100)
        self.hass.config.time_zone = "Europe/London"
        manager = self.manager_type(self.hass, self.entry)
        manager.store.data = deepcopy(self.manager.store.data)
        manager.store.fail_dirty_save = True
        with self.assertLogs("energy_ledger_test", "WARNING"):
            self.assertFalse(await manager.load())
        self.assertEqual(self.entry.data["timezone"], "Europe/Istanbul")
        self.assertEqual(manager.tz, TZ)
        self.assertTrue(manager.projection_ready)

    async def test_new_time_zone_without_bill_file_needs_no_rebuild(self):
        self.hass.config.time_zone = "Europe/London"
        manager = self.manager_type(self.hass, self.entry)
        self.assertFalse(await manager.load())
        self.assertEqual(self.entry.data["timezone"], "Europe/London")
        self.assertIsNone(manager.store.data)


class HomeAssistantErrorDouble(Exception):
    pass


class ConfigEntryErrorDouble(HomeAssistantErrorDouble):
    def __init__(self, *, translation_domain, translation_key, translation_placeholders):
        super().__init__(translation_key)
        self.translation_domain = translation_domain
        self.translation_key = translation_key
        self.translation_placeholders = translation_placeholders


class IssueRegistryDouble:
    IssueSeverity = SimpleNamespace(ERROR="error", WARNING="warning")

    def __init__(self):
        self.issues = {}

    def async_get(self, _hass):
        return self

    def async_create_issue(self, _hass, domain, issue_id, **kwargs):
        self.issues[(domain, issue_id)] = kwargs

    def async_delete_issue(self, _hass, domain, issue_id):
        self.issues.pop((domain, issue_id), None)


class SetupHarness(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.hass = HassDouble()
        self.hass.data = {}
        self.hass.config_entries.async_forward_entry_setups = self.forward
        self.reloads = []
        self.hass.config_entries.async_schedule_reload = self.reloads.append
        self.forwarded = []
        self.ir = IssueRegistryDouble()
        self.saves = []
        stores = []
        # Bill files of other (removed) config entries: key -> stored payload.
        self.files = files = {}
        self.storage_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.storage_dir.cleanup)
        self.hass.config.path = lambda *parts: os.path.join(self.storage_dir.name, *parts[1:])
        self.hass.config_entries.async_entries = lambda domain: [self.entry]

        class RecordingStore(StoreDouble):
            def __init__(store, *args, **kwargs):
                super().__init__(*args, **kwargs)
                store.key = args[2]
                store.data = deepcopy(files.get(store.key))
                stores.append(store)

            async def async_save(store, data):
                self.saves.append(deepcopy(data))
                await super().async_save(data)

        self.stores = stores
        self.namespace = component_namespace(self.hass, {
            "Store": RecordingStore, "ir": self.ir,
            "ConfigEntryError": ConfigEntryErrorDouble, "HomeAssistantError": HomeAssistantErrorDouble,
            "async_at_started": lambda _hass, _callback: (lambda: None),
            "async_track_time_change": lambda _hass, _callback, **_kw: (lambda: None),
        })
        self.entry = EntryDouble(entry_id="synthetic", data={"timezone": "Europe/Istanbul", "currency": "TRY"},
                                 async_on_unload=lambda _remove: None)

    async def forward(self, entry, platforms):
        self.forwarded.append(platforms)

    async def setup(self, stored):
        original = self.namespace["LedgerManager"].load

        async def load(manager):
            manager.store.data = deepcopy(stored)
            return await original(manager)

        self.namespace["LedgerManager"].load = load
        try:
            return await self.namespace["async_setup_entry"](self.hass, self.entry)
        finally:
            self.namespace["LedgerManager"].load = original


class SetupTests(SetupHarness):
    async def test_corrupt_storage_fails_setup_with_repair_and_is_never_overwritten(self):
        corrupt = {"records": [{"kind": "gas", "month": "2026-13", "unit": "m³",
                                "consumption": "1", "cost": "2"}]}
        with self.assertRaises(ConfigEntryErrorDouble) as raised:
            await self.setup(corrupt)
        error = raised.exception
        self.assertEqual((error.translation_domain, error.translation_key), ("energy_ledger", "corrupt_storage"))
        self.assertEqual(error.translation_placeholders, {"path": ".storage/energy_ledger.synthetic"})
        issue = self.ir.issues[("energy_ledger", "corrupt_storage_synthetic")]
        self.assertEqual((issue["translation_key"], issue["is_fixable"], issue["severity"]),
                         ("corrupt_storage", False, "error"))
        self.assertEqual(issue["translation_placeholders"], error.translation_placeholders)
        self.assertEqual(self.saves, [])
        self.assertEqual(self.stores[-1].data, corrupt)
        self.assertEqual(self.forwarded, [])
        self.assertFalse(hasattr(self.entry, "runtime_data"))

    async def test_unreadable_file_and_unknown_version_are_reported_the_same_way(self):
        for failure in (HomeAssistantErrorDouble("JSON decode"), NotImplementedError("version")):
            with self.subTest(failure=failure):
                async def broken(_store, failure=failure):
                    raise failure
                original = StoreDouble.async_load
                StoreDouble.async_load = broken
                try:
                    with self.assertRaises(ConfigEntryErrorDouble):
                        await self.namespace["async_setup_entry"](self.hass, self.entry)
                finally:
                    StoreDouble.async_load = original
                self.assertIn(("energy_ledger", "corrupt_storage_synthetic"), self.ir.issues)
                self.assertEqual(self.saves, [])

    async def test_home_assistant_time_zone_change_reloads_the_entry(self):
        self.assertTrue(await self.setup({"records": [], "projection_version": const.PROJECTION_VERSION}))
        [(event, listener)] = self.hass.listeners
        self.assertEqual(event, "core_config_updated")
        listener(None)  # Another setting changed.
        self.assertEqual(self.reloads, [])
        self.hass.config.time_zone = "Europe/London"
        listener(None)
        self.assertEqual(self.reloads, ["synthetic"])

    async def test_repaired_file_sets_up_and_clears_the_repair(self):
        with self.assertRaises(ConfigEntryErrorDouble):
            await self.setup({"records": "broken"})
        self.assertTrue(await self.setup({"records": [], "projection_version": const.PROJECTION_VERSION}))
        self.assertEqual(self.ir.issues, {})
        self.assertEqual(self.forwarded, [const.PLATFORMS])
        self.assertIsInstance(self.entry.runtime_data, self.namespace["LedgerManager"])


BILL = {"kind": "electricity", "month": "2025-12", "unit": "kWh",
        "consumption": "30", "cost": "450", "deleted": False}
WATER = {"kind": "water", "month": "2025-11", "unit": "m³",
         "consumption": "4", "cost": "80", "deleted": False}


class OrphanTests(SetupHarness):
    """A removed config entry leaves its bill file; a new, empty entry may adopt it."""

    def orphan(self, name, records):
        key = f"energy_ledger.{name}"
        self.files[key] = {"records": records, "projection_version": const.PROJECTION_VERSION}
        Path(self.storage_dir.name, key).write_text("{}")  # Only the name is listed.
        return key

    def offers(self):
        return {issue_id: issue for (domain, issue_id), issue in self.ir.issues.items()
                if domain == "energy_ledger" and issue_id.startswith("orphaned_ledger_")}

    async def settle(self):
        while pending := [task for task in self.entry.tasks if not task.done()]:
            await asyncio.gather(*pending)

    async def test_empty_ledger_offers_orphaned_bills_in_repairs(self):
        self.orphan("01OLDENTRY", [BILL, {**WATER, "deleted": True}])
        self.orphan("01TOMBSTONES", [{**BILL, "consumption": "0", "cost": "0", "deleted": True}])
        self.orphan("01BROKEN", "not a list")
        for name in ("energy_ledger.synthetic", "energy_ledger.01OLD.corrupt.2026", "core.config_entries"):
            Path(self.storage_dir.name, name).write_text("{}")
        self.files["energy_ledger.synthetic"] = {"records": [BILL]}  # Owned: never an orphan.
        before = deepcopy(self.files)

        self.assertTrue(await self.setup(None))
        self.assertEqual(self.offers(), {"orphaned_ledger_01OLDENTRY": {
            "is_fixable": True, "severity": "warning", "translation_key": "orphaned_ledger",
            "translation_placeholders": {"path": ".storage/energy_ledger.01OLDENTRY", "count": "1"},
            "data": {"entry_id": "synthetic", "key": "energy_ledger.01OLDENTRY"},
        }})
        # Nothing was written and Recorder was not cleared.
        self.assertEqual(self.saves, [])
        self.assertEqual(self.files, before)
        self.assertEqual(self.hass.recorder.clears, [])
        self.assertTrue(self.entry.runtime_data.projection_ready)

    async def test_ledger_with_bills_drops_stale_offers(self):
        self.orphan("01OLDENTRY", [BILL])
        self.ir.issues[("energy_ledger", "orphaned_ledger_01OLDENTRY")] = {}
        self.ir.issues[("other", "orphaned_ledger_01OLDENTRY")] = {}
        self.assertTrue(await self.setup({"records": [WATER], "projection_version": const.PROJECTION_VERSION}))
        self.assertEqual(self.offers(), {})
        self.assertIn(("other", "orphaned_ledger_01OLDENTRY"), self.ir.issues)

    async def test_adoption_copies_bills_verifies_and_rebuilds_without_touching_the_old_file(self):
        key = self.orphan("01OLDENTRY", [WATER, BILL])
        original = deepcopy(self.files[key])
        self.assertTrue(await self.setup(None))
        manager = self.entry.runtime_data
        manager.excel_undo = None

        self.assertEqual(await manager.adopt_orphan(key), 2)
        await self.settle()
        current = next(store for store in self.stores if store.key == "energy_ledger.synthetic")
        # Stored bills are kept sorted by kind and month.
        self.assertEqual(current.data["records"], [BILL, WATER])
        self.assertEqual(current.data["projection_version"], const.PROJECTION_VERSION)
        self.assertEqual(manager.records, [BILL, WATER])
        self.assertEqual(self.hass.notifications, [const.SIGNAL_UPDATED])
        self.assertEqual(len(self.hass.recorder.clears), 1)
        self.assertEqual(self.hass.recorder.total_before("energy_ledger:electricity_cost", self.hass.now), 450)
        # The old file is only read, never written, even when HA would migrate it.
        self.assertEqual(self.files[key], original)
        for store in self.stores:
            if store.key == key:
                await store.async_save({"records": []})
                self.assertEqual(store.data, original)

        with self.assertRaisesRegex(ValueError, "ledger_not_empty"):
            await manager.adopt_orphan(key)

    async def test_adoption_refuses_unknown_owned_and_billless_files(self):
        empty = self.orphan("01TOMBSTONES", [{**BILL, "consumption": "0", "cost": "0", "deleted": True}])
        self.files["energy_ledger.synthetic"] = None
        Path(self.storage_dir.name, "energy_ledger.synthetic").write_text("{}")
        self.assertTrue(await self.setup(None))
        manager = self.entry.runtime_data
        for key in (empty, "energy_ledger.synthetic", "energy_ledger.01MISSING", "../core.config_entries"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "orphan_unavailable"):
                await manager.adopt_orphan(key)
        self.assertEqual(self.saves, [])
        self.assertEqual(manager.records, [])


if __name__ == "__main__":
    unittest.main()
