"""Local bill recording and historical Energy statistics."""
import asyncio
from copy import deepcopy
from functools import partial
import logging
from zoneinfo import ZoneInfo

from homeassistant.components.recorder.statistics import async_add_external_statistics
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder import get_instance
from homeassistant.core import callback
from homeassistant.exceptions import ConfigEntryError, HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util

from .const import (DOMAIN, PLATFORMS, PROJECTION_VERSION, SIGNAL_UPDATED,
                    STORAGE_MINOR_VERSION, STORAGE_VERSION)
from .ledger import (GAS_ENERGY_METRIC, GAS_ENERGY_UNIT, KINDS, LedgerWriteUnverified,
                     invalidate_excel_undo, merge_records, migrate_storage_data, new_excel_undo,
                     remove, require_reviewed_versions, restore_excel_undo, row_unit, statistics,
                     upsert, validate_record, validate_storage_data)

_LOGGER = logging.getLogger(__name__)


class LedgerStore(Store):
    """Versioned, atomically written storage with explicit migrations."""

    async def _async_migrate_func(self, old_major_version, old_minor_version,
                                  old_data):
        return migrate_storage_data(old_major_version, old_minor_version,
                                    old_data)


class LedgerManager:
    """Serialize local commits; Recorder data is a rebuildable projection."""
    def __init__(self, hass, entry):
        self.hass = hass
        self.entry = entry
        self.records = []
        self.excel_undo = None
        # The major version prevents older software from misinterpreting kWh
        # gas bills as m³. The optional Excel journal keeps the 2.1 envelope
        # so older releases can still read the authoritative bill records.
        self.store = LedgerStore(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}",
            private=True, atomic_writes=True, minor_version=STORAGE_MINOR_VERSION)
        self.lock = asyncio.Lock()
        # Resolved in load(): constructing a ZoneInfo that is not cached yet
        # reads the tz database from disk, which must not run in the event loop.
        self.tz = None
        self.currency = entry.data["currency"]
        self.projected = {}
        self.projection_ready = False
        self._rebuild_task = None
        self.last_resource = None  # Add-bill default; memory only.

    async def load(self):
        self.tz = await self.hass.async_add_executor_job(ZoneInfo, self.entry.data["timezone"])
        stored = await self.store.async_load()
        data = {"records": []} if stored is None else validate_storage_data(stored, require_units=True)
        self.records = data["records"]
        self.excel_undo = data.get("excel_undo")
        self.projection_ready = data.get("projection_version") == PROJECTION_VERSION
        if self.projection_ready:
            await self.publish()
        return not self.projection_ready

    def storage_data(self):
        return self._storage_data(self.records, self.excel_undo) | {"projection_version": PROJECTION_VERSION}

    @staticmethod
    def _storage_data(records, excel_undo):
        data = {"records": records}
        if excel_undo is not None:
            data["excel_undo"] = excel_undo
        return data

    async def clear_statistics(self):
        """Remove only this integration's owned series before a rebuild."""
        done = asyncio.Event()

        def finished():
            self.hass.loop.call_soon_threadsafe(done.set)

        statistic_ids = [f"{DOMAIN}:{kind}_{metric}"
                         for kind in KINDS for metric in ("consumption", "cost")]
        statistic_ids.append(f"{DOMAIN}:gas_{GAS_ENERGY_METRIC}")
        get_instance(self.hass).async_clear_statistics(statistic_ids, on_done=finished)
        async with asyncio.timeout(60):
            await done.wait()

    async def migrate_projection(self, _hass):
        """Rebuild after HA starts so Recorder can process its queued clear."""
        async with self.lock:
            if self.projection_ready:
                return
            await self._rebuild_projection()

    async def _rebuild_projection(self):
        """Replace owned history while holding the lock; retain a dirty Store on failure.

        Recorder upserts only the timestamps supplied to it. Old hourly tails and
        old baseline points must be cleared when bills change, otherwise those
        points retain obsolete cumulative totals between the new sparse points.
        """
        await self.clear_statistics()
        self.projected.clear()
        await self.publish()
        await get_instance(self.hass).async_block_till_done()
        await self.store.async_save(self.storage_data())
        self.projection_ready = True

    async def refresh(self, _now):
        """Extend completed hours, or retry an interrupted authoritative rebuild."""
        if not self.hass.is_running:
            return
        async with self.lock:
            if self.projection_ready:
                await self.publish()
            else:
                await self._rebuild_projection()

    async def publish(self):
        """Upsert all owned series; do not touch other integrations' data."""
        now = dt_util.utcnow()
        for kind, unit in KINDS.items():
            signature = tuple((r["month"], row_unit(r), r["consumption"], r["cost"], r["deleted"])
                              for r in self.records if r["kind"] == kind)
            usage, costs = await self.hass.async_add_executor_job(
                statistics, self.records, kind, self.tz, now)
            sources = [
                ("consumption", usage, unit, "energy" if kind == "electricity" else "volume"),
                ("cost", costs, self.currency, None),
            ]
            if kind == "gas" and any(row[1] == GAS_ENERGY_UNIT for row in signature):
                energy, _ = await self.hass.async_add_executor_job(
                    partial(statistics, unit=GAS_ENERGY_UNIT), self.records, kind, self.tz, now)
                sources.append((GAS_ENERGY_METRIC, energy, GAS_ENERGY_UNIT, "energy"))
            for metric, values, measurement, unit_class in sources:
                # Use each source's own latest published hour. Gas volume and
                # gas energy can start in different months.
                series_id = f"{DOMAIN}:{kind}_{metric}"
                if previous := self.projected.get(series_id):
                    if previous[0] == signature:
                        values = [row for row in values if row["start"] > previous[1]]
                if values:
                    async_add_external_statistics(self.hass, {
                        "mean_type": StatisticMeanType.NONE, "has_sum": True,
                        "name": f"Energy Ledger {kind} {metric}",
                        "source": DOMAIN,
                        "statistic_id": series_id,
                        "unit_class": unit_class,
                        "unit_of_measurement": measurement,
                    }, values)
                    self.projected[series_id] = (signature, values[-1]["start"])

    async def save_record(self, data, *, reviewed=None):
        async with self.lock:
            require_reviewed_versions(self.records, reviewed)
            record = validate_record(data, dt_util.utcnow(), self.tz)
            await self._commit(upsert(self.records, record))

    async def delete_record(self, kind, month, *, reviewed=None):
        async with self.lock:
            require_reviewed_versions(self.records, reviewed)
            await self._commit(remove(self.records, kind, month))

    async def save_records(self, incoming, *, reviewed=None, track_excel=False):
        async with self.lock:
            require_reviewed_versions(self.records, reviewed)
            now = dt_util.utcnow()
            records = merge_records(self.records, incoming, now, self.tz)
            # Reject projection bounds before committing any of the batch.
            for kind in KINDS:
                await self.hass.async_add_executor_job(statistics, records, kind, self.tz, now)
            await self._commit(records, track_excel=track_excel)

    def preview_excel_undo(self):
        """Return a snapshot suitable for a subsequent confirmation."""
        if self.excel_undo is None:
            raise ValueError("undo_unavailable")
        return deepcopy(self.excel_undo)

    async def undo_excel_import(self, token):
        async with self.lock:
            journal = self.excel_undo
            if journal is None:
                raise ValueError("undo_unavailable")
            if journal["token"] != token:
                raise ValueError("undo_changed")
            if not journal["changes"]:
                raise ValueError("undo_unavailable")
            records = restore_excel_undo(self.records, journal)
            await self._commit(records, consume_excel_undo=True)
            return len(journal["changes"])

    async def _commit(self, records, *, track_excel=False, consume_excel_undo=False):
        if records == self.records:
            return
        if track_excel:
            journal = new_excel_undo(self.records, records)
        elif consume_excel_undo:
            journal = None
        else:
            journal = invalidate_excel_undo(self.excel_undo, records)
        # Persist both authoritative bills and undo in the same atomic write,
        # before clearing Recorder. An interrupted projection can be retried.
        data = self._storage_data(records, journal)
        try:
            await self.store.async_save(data)
        except (OSError, HomeAssistantError) as err:
            raise LedgerWriteUnverified("Ledger Store write failed") from err
        # HA's Store may log a write failure rather than raise. Always read the
        # file back before treating the bills (and any undo journal) as saved.
        try:
            verified = await self.store.async_load()
        except (OSError, HomeAssistantError) as err:
            raise LedgerWriteUnverified("Ledger Store write could not be verified") from err
        if verified != data:
            raise LedgerWriteUnverified("Ledger Store write could not be verified")
        self.records = deepcopy(records)
        self.excel_undo = deepcopy(journal)
        self.projection_ready = False
        # The bills are durable from here on. Summary states follow the ledger
        # at once; Recorder statistics are a rebuildable projection and must
        # never turn a successful save into an error shown to the user.
        async_dispatcher_send(self.hass, SIGNAL_UPDATED)
        if self.hass.is_running:
            self._schedule_rebuild()

    def _schedule_rebuild(self):
        """Rebuild statistics after the caller releases the lock.

        A task still waiting for the lock will see the newest bills, so one
        pending task is enough for any number of commits.
        """
        if self._rebuild_task is not None and not self._rebuild_task.done():
            return
        self._rebuild_task = self.entry.async_create_background_task(
            self.hass, self._rebuild_in_background(), f"{DOMAIN} statistics rebuild")

    async def _rebuild_in_background(self):
        async with self.lock:
            if self.projection_ready:
                return
            try:
                await self._rebuild_projection()
            except Exception:  # Broad on purpose: any failure is retried hourly.
                # The Store still lacks the projection marker, so the next
                # hourly refresh or restart retries the complete rebuild.
                _LOGGER.exception("Energy Ledger statistics rebuild failed; it will be retried "
                                  "at the next hourly refresh. Saved bills are not affected")


def _storage_issue_id(entry):
    return f"corrupt_storage_{entry.entry_id}"


async def async_setup_entry(hass, entry):
    manager = LedgerManager(hass, entry)
    placeholders = {"path": f".storage/{DOMAIN}.{entry.entry_id}"}
    try:
        migration_needed = await manager.load()
    except (ValueError, HomeAssistantError, NotImplementedError) as err:
        # Never fall back to an empty ledger: the next save would overwrite
        # the user's bills. Leave the file untouched and explain in Repairs.
        ir.async_create_issue(
            hass, DOMAIN, _storage_issue_id(entry), is_fixable=False,
            severity=ir.IssueSeverity.ERROR, translation_key="corrupt_storage",
            translation_placeholders=placeholders)
        raise ConfigEntryError(translation_domain=DOMAIN, translation_key="corrupt_storage",
                               translation_placeholders=placeholders) from err
    ir.async_delete_issue(hass, DOMAIN, _storage_issue_id(entry))
    entry.runtime_data = manager
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    if migration_needed:
        @callback
        def start_migration(_hass):
            # Tied to the entry so that an unload cancels it: a reload must not
            # leave an old manager rebuilding the same statistics as the new one.
            entry.async_create_background_task(
                hass, manager.migrate_projection(hass), f"{DOMAIN} statistics migration")

        entry.async_on_unload(async_at_started(hass, start_migration))
    entry.async_on_unload(async_track_time_change(hass, manager.refresh, minute=5, second=0))
    return True


async def async_unload_entry(hass, entry):
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
