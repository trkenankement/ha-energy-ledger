"""Repairs fix flow: adopt the bills of an earlier installation."""
import probatio as vol
from homeassistant.components.repairs import RepairsFlow
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import issue_registry as ir

from . import async_sync_orphan_issues
from .const import DOMAIN
from .ledger import LedgerWriteUnverified


class AdoptLedgerFlow(RepairsFlow):
    """Copy an orphaned bill file into the current, still empty ledger."""

    def __init__(self, data):
        self._data = data or {}

    async def async_step_init(self, user_input=None):
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input=None):
        entry = self.hass.config_entries.async_get_entry(self._data.get("entry_id", ""))
        if entry is None or entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="not_loaded")
        manager = entry.runtime_data
        if user_input is not None:
            try:
                await manager.adopt_orphan(self._data.get("key", ""))
            except ValueError as err:
                if str(err) not in ("ledger_not_empty", "orphan_unavailable"):
                    raise
                # Neither can change by retrying: the offer no longer applies.
                ir.async_delete_issue(self.hass, DOMAIN, self.issue_id)
                return self.async_abort(reason=str(err))
            except LedgerWriteUnverified:
                return self.async_abort(reason="write_unverified")
            # The ledger now holds bills, so other offers no longer apply.
            async_sync_orphan_issues(self.hass, entry, {})
            return self.async_create_entry(data={})
        issue = ir.async_get(self.hass).async_get_issue(DOMAIN, self.issue_id)
        return self.async_show_form(
            step_id="confirm", data_schema=vol.Schema({}),
            description_placeholders=issue.translation_placeholders if issue else None)


async def async_create_fix_flow(hass, issue_id, data):
    return AdoptLedgerFlow(data)
