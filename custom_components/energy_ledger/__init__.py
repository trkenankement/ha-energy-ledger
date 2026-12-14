"""Local bill recording and historical Energy statistics."""
import asyncio
from copy import deepcopy
from functools import partial
import logging
import os
import re
from zoneinfo import ZoneInfo

from homeassistant.components.recorder.statistics import async_add_external_statistics
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder import get_instance
from homeassistant.const import EVENT_CORE_CONFIG_UPDATE
from homeassistant.core import callback
from homeassistant.exceptions import ConfigEntryError, HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util

from .const import (DOMAIN, ORPHAN_ISSUE_PREFIX, PLATFORMS, PROJECTION_VERSION, SIGNAL_UPDATED,
                    STORAGE_MINOR_VERSION, STORAGE_VERSION)
from .ledger import (GAS_ENERGY_METRIC, GAS_ENERGY_UNIT, KINDS, LedgerWriteUnverified,
                     invalidate_excel_undo, merge_records, migrate_storage_data, new_excel_undo,
                     remove, require_reviewed_versions, restore_excel_undo, row_unit, statistics,
                     upsert, validate_record, validate_storage_data, validate_timezone)

_LOGGER = logging.getLogger(__name__)


class LedgerStore(Store):
    """Versioned, atomically written storage with explicit migrations."""

    async def _async_migrate_func(self, old_major_version, old_minor_version,
                                  old_data):
        return migrate_storage_data(old_major_version, old_minor_version,
                                    old_data)


class OrphanLedgerStore(LedgerStore):
    """Read another installation's bill file without ever writing to it.

    HA's Store saves a migrated payload right after loading it; that must not
    happen to a file this config entry does not own.
    """

    async def async_save(self, data):
        return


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
        self.declined_zone = None  # HA's zone, if unusable for months; memory only.
        self.last_resource = None  # Add-bill default; memory only.

    async def load(self):
        stored = await self.store.async_load()
        data = {"records": []} if stored is None else validate_storage_data(stored, require_units=True)
        self.records = data["records"]
        self.excel_undo = data.get("excel_undo")
        # A config entry without a bill file has nothing to project. Its first
        # setup must not clear statistics that an earlier installation of the
        # integration left in Recorder (they can still be adopted in Repairs).
        self.projection_ready = stored is None or data.get("projection_version") == PROJECTION_VERSION
        self.tz = await self._follow_time_zone(has_file=stored is not None)
        if self.projection_ready:
            await self.publish()
        return not self.projection_ready

    async def _follow_time_zone(self, *, has_file):
        """Return the zone of month boundaries, following Home Assistant's setting.

        Bills are month strings; their statistics are placed at local month
        starts. A zone saved at setup would place every bill in the wrong
        month once HA's zone changes, so adopt the new zone and rebuild.
        """
        saved = self.entry.data["timezone"]
        current = self.hass.config.time_zone
        if current not in (saved, self.declined_zone):
            try:
                # Constructing a ZoneInfo can read the tz database from disk.
                tz = await self.hass.async_add_executor_job(ZoneInfo, current)
                validate_timezone(dt_util.utcnow(), tz)
            except (ValueError, KeyError, OSError):  # ZoneInfoNotFoundError is a KeyError.
                self.declined_zone = current
                _LOGGER.warning("Home Assistant's time zone %s does not use whole-hour UTC offsets "
                                "at every month start; Energy Ledger keeps %s", current, saved)
            else:
                try:
                    if has_file and self.projection_ready:
                        # Drop the projection marker first: a restart before the
                        # rebuild must still rebuild in the new zone.
                        await self._write_verified(self._storage_data(self.records, self.excel_undo))
                except LedgerWriteUnverified:
                    _LOGGER.warning("Energy Ledger could not save its bill file and keeps the time "
                                    "zone %s until the next start", saved, exc_info=True)
                else:
                    if has_file:
                        self.projection_ready = False
                    self.hass.config_entries.async_update_entry(
                        self.entry, data={**self.entry.data, "timezone": current})
                    return tz
        return await self.hass.async_add_executor_job(ZoneInfo, saved)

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

    def has_bills(self):
        return any(not row["deleted"] for row in self.records)

    async def adopt_orphan(self, key):
        """Copy the bills of an earlier installation into this empty ledger.

        The other file is only read. The copy is verified by read-back like any
        save, and the statistics are then rebuilt from the adopted bills.
        """
        async with self.lock:
            if self.has_bills():
                raise ValueError("ledger_not_empty")
            if key not in await _async_orphan_keys(self.hass):
                raise ValueError("orphan_unavailable")
            try:
                data = await _async_load_orphan(self.hass, key)
            except _ORPHAN_ERRORS as err:
                raise ValueError("orphan_unavailable") from err
            records = data["records"]
            if not any(not row["deleted"] for row in records):
                raise ValueError("orphan_unavailable")
            now = dt_util.utcnow()
            for kind in KINDS:
                await self.hass.async_add_executor_job(statistics, records, kind, self.tz, now)
            # The other file's Excel undo journal describes another ledger: drop it.
            await self._commit(records, consume_excel_undo=True)
            return sum(not row["deleted"] for row in records)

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
        await self._write_verified(self._storage_data(records, journal))
        self.records = deepcopy(records)
        self.excel_undo = deepcopy(journal)
        self.projection_ready = False
        # The bills are durable from here on. Summary states follow the ledger
        # at once; Recorder statistics are a rebuildable projection and must
        # never turn a successful save into an error shown to the user.
        async_dispatcher_send(self.hass, SIGNAL_UPDATED)
        if self.hass.is_running:
            self._schedule_rebuild()

    async def _write_verified(self, data):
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


_ORPHAN_ERRORS = (ValueError, HomeAssistantError, NotImplementedError, OSError)


def _ledger_store_keys(storage_dir):
    """Names of every Energy Ledger bill file in .storage (runs in the executor)."""
    try:
        names = os.listdir(storage_dir)
    except OSError:
        return []
    pattern = re.compile(re.escape(DOMAIN) + r"\.[0-9A-Za-z]+")
    return sorted(name for name in names if pattern.fullmatch(name))


async def _async_orphan_keys(hass):
    """Bill files that belong to no current config entry of this integration."""
    keys = await hass.async_add_executor_job(_ledger_store_keys, hass.config.path(".storage"))
    owned = {f"{DOMAIN}.{entry.entry_id}" for entry in hass.config_entries.async_entries(DOMAIN)}
    return [key for key in keys if key not in owned]


async def _async_load_orphan(hass, key):
    store = OrphanLedgerStore(hass, STORAGE_VERSION, key, private=True, atomic_writes=True,
                              minor_version=STORAGE_MINOR_VERSION)
    stored = await store.async_load()
    if stored is None:
        raise ValueError("orphan_unavailable")
    return validate_storage_data(stored, require_units=True)


async def _async_find_orphans(hass):
    """Return {key: number of bills} for orphaned bill files that hold bills."""
    found = {}
    for key in await _async_orphan_keys(hass):
        try:
            data = await _async_load_orphan(hass, key)
        except _ORPHAN_ERRORS:
            _LOGGER.debug("Ignoring unreadable Energy Ledger file %s", key, exc_info=True)
            continue
        if count := sum(not row["deleted"] for row in data["records"]):
            found[key] = count
    return found


def _orphan_issue_id(key):
    return ORPHAN_ISSUE_PREFIX + key.removeprefix(f"{DOMAIN}.")


@callback
def async_sync_orphan_issues(hass, entry, orphans):
    """Offer each orphaned bill file in Repairs; drop offers that no longer apply."""
    registry = ir.async_get(hass)
    wanted = {_orphan_issue_id(key): (key, count) for key, count in orphans.items()}
    for domain, issue_id in list(registry.issues):
        if domain == DOMAIN and issue_id.startswith(ORPHAN_ISSUE_PREFIX) and issue_id not in wanted:
            ir.async_delete_issue(hass, DOMAIN, issue_id)
    for issue_id, (key, count) in wanted.items():
        ir.async_create_issue(
            hass, DOMAIN, issue_id, is_fixable=True, severity=ir.IssueSeverity.WARNING,
            translation_key="orphaned_ledger",
            translation_placeholders={"path": f".storage/{key}", "count": str(count)},
            data={"entry_id": entry.entry_id, "key": key})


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
    # Removing and re-adding the integration leaves the old bill file behind
    # under the old entry id. Offer to adopt it while this ledger is empty.
    async_sync_orphan_issues(hass, entry, {} if manager.has_bills() else await _async_find_orphans(hass))
    if migration_needed:
        @callback
        def start_migration(_hass):
            # Tied to the entry so that an unload cancels it: a reload must not
            # leave an old manager rebuilding the same statistics as the new one.
            entry.async_create_background_task(
                hass, manager.migrate_projection(hass), f"{DOMAIN} statistics migration")

        entry.async_on_unload(async_at_started(hass, start_migration))
    entry.async_on_unload(async_track_time_change(hass, manager.refresh, minute=5, second=0))

    @callback
    def core_config_updated(_event):
        # A new HA time zone takes effect without a restart; setup adopts it.
        if hass.config.time_zone not in (entry.data["timezone"], manager.declined_zone):
            hass.config_entries.async_schedule_reload(entry.entry_id)

    entry.async_on_unload(hass.bus.async_listen(EVENT_CORE_CONFIG_UPDATE, core_config_updated))
    return True


async def async_unload_entry(hass, entry):
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
