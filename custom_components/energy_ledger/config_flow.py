"""HA-native forms: configure, enter, correct and delete monthly bills."""
import probatio as vol
from homeassistant import config_entries
from homeassistant.components.file_upload import process_uploaded_file
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.util import dt as dt_util
from .const import DOMAIN
from .ledger import (GAS_ENERGY_UNIT, parse_import, record_versions, row_unit,
                     validate_record, validate_timezone)

from .xlsx_import import parse_xlsx


def _read_uploaded_workbook(hass, file_id):
    # Enter and leave the upload context on the executor, never on the HA event loop.
    with process_uploaded_file(hass, file_id) as path:
        return parse_xlsx(path)


RESOURCE_OPTIONS = ["electricity", "gas", "gas_kwh", "water"]


class EnergyLedgerFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        errors = {}
        if user_input is not None:
            timezone = dt_util.get_time_zone(self.hass.config.time_zone)
            try:
                if timezone is None:
                    raise ValueError("unsupported_timezone")
                validate_timezone(dt_util.utcnow(), timezone)
            except ValueError as err:
                errors["base"] = str(err)
            else:
                return self.async_create_entry(title="Energy Ledger", data={
                    "currency": user_input["currency"],
                    "timezone": self.hass.config.time_zone,
                })
        return self.async_show_form(step_id="user", errors=errors, data_schema=vol.Schema({
            vol.Required("currency", default=self.hass.config.currency):
                vol.In(["TRY", "EUR", "USD", "GBP"]),
        }))

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return BillOptions()


class BillOptions(config_entries.OptionsFlow):
    @property
    def manager(self):
        return self.hass.data[DOMAIN][self.config_entry.entry_id]

    async def async_step_init(self, user_input=None):
        return self.async_show_menu(step_id="init", menu_options=["record", "import_excel", "import", "delete"])

    def summary(self, row):
        unit = row_unit(row)
        return f"{row['month']} · {row['kind']} · {row['consumption']} {unit} · {row['cost']} {self.manager.currency}"


    async def async_step_import_excel(self, user_input=None):
        errors = {}
        if user_input is not None:
            try:
                text = await self.hass.async_add_executor_job(
                    _read_uploaded_workbook, self.hass, user_input["workbook"])
            except (OSError, ValueError, KeyError):
                errors["base"] = "invalid_workbook"
            else:
                try:
                    self.pending_batch = parse_import(text, dt_util.utcnow(), self.manager.tz)
                except ValueError as err:
                    errors["base"] = str(err)
                else:
                    return await self.async_step_import_confirm()
        return self.async_show_form(step_id="import_excel", errors=errors, data_schema=vol.Schema({
            vol.Required("workbook"): selector.FileSelector(selector.FileSelectorConfig(accept=".xlsx")),
        }))

    async def async_step_import(self, user_input=None):
        errors = {}
        if user_input is not None:
            try:
                self.pending_batch = parse_import(user_input["bills"], dt_util.utcnow(), self.manager.tz)
            except ValueError as err:
                errors["base"] = str(err)
            else:
                return await self.async_step_import_confirm()
        return self.async_show_form(step_id="import", errors=errors, data_schema=vol.Schema({
            vol.Required("bills"):
                selector.TextSelector(selector.TextSelectorConfig(multiline=True)),
        }))

    async def async_step_import_confirm(self, user_input=None):
        errors = {}
        if user_input is not None:
            try:
                await self.manager.save_records(self.pending_batch, reviewed=self.batch_reviewed)
            except ValueError as err:
                errors["base"] = str(err)
            else:
                return self.async_create_entry(title="", data={})
        keys = [(row["kind"], row["month"]) for row in self.pending_batch]
        self.batch_reviewed = record_versions(self.manager.records, keys)
        return self.async_show_form(step_id="import_confirm", data_schema=vol.Schema({}),
            errors=errors, description_placeholders=self.batch_preview())

    def batch_preview(self):
        existing = {(r["kind"], r["month"]): r for r in self.manager.records if not r["deleted"]}
        previous = [existing.get((r["kind"], r["month"])) for r in self.pending_batch]
        summaries = [f"{self.summary(old)} → {self.summary(new)}" if old else self.summary(new)
                     for old, new in zip(previous, self.pending_batch, strict=True)]
        return {"count": str(len(summaries)), "replaced": str(sum(row is not None for row in previous)),
                "summary": "\n\n".join(summaries)}

    async def async_step_record(self, user_input=None):
        errors = {}
        if user_input is not None:
            try:
                bill = dict(user_input)
                if bill["kind"] == "gas_kwh":
                    bill.update(kind="gas", unit=GAS_ENERGY_UNIT)
                else:
                    bill.pop("unit", None)
                record = validate_record(bill, dt_util.utcnow(), self.manager.tz)
            except ValueError as err:
                errors["base"] = str(err)
            else:
                self.pending = record
                return await self.async_step_confirm()
        defaults = user_input or {}
        return self.async_show_form(step_id="record", errors=errors, data_schema=vol.Schema({
            vol.Required("kind", default=defaults.get("kind", "gas")): selector.SelectSelector(
                selector.SelectSelectorConfig(options=RESOURCE_OPTIONS, translation_key="resource")),
            vol.Required("month", default=defaults.get("month", "")): str,
            vol.Required("consumption", default=str(defaults.get("consumption", ""))): str,
            vol.Required("cost", default=str(defaults.get("cost", ""))): str,
        }))

    async def async_step_confirm(self, user_input=None):
        errors = {}
        if user_input is not None:
            try:
                await self.manager.save_record(self.pending, reviewed=self.single_reviewed)
            except ValueError as err:
                errors["base"] = str(err)
            else:
                return self.async_create_entry(title="", data={})
        row = self.pending
        key = (row["kind"], row["month"])
        self.single_reviewed = record_versions(self.manager.records, [key])
        previous = next((r for r in self.manager.records
                         if (r["kind"], r["month"]) == key and not r["deleted"]), None)
        return self.async_show_form(step_id="confirm", data_schema=vol.Schema({}), errors=errors,
            description_placeholders={
                "summary": self.summary(row),
                "previous": self.summary(previous) if previous else "—",
            })

    async def async_step_delete(self, user_input=None):
        choices = {f"{r['kind']}:{r['month']}": self.summary(r)
                   for r in self.manager.records if not r["deleted"]}
        if not choices:
            return self.async_abort(reason="no_records")
        if user_input is not None:
            self.delete_key = user_input.get("record")
            if self.delete_key not in choices:
                return self.async_show_form(step_id="delete", errors={"base": "record_not_found"},
                    data_schema=vol.Schema({vol.Required("record"): vol.In(choices)}))
            return await self.async_step_delete_confirm()
        return self.async_show_form(step_id="delete", data_schema=vol.Schema({
            vol.Required("record"): vol.In(choices),
        }))

    async def async_step_delete_confirm(self, user_input=None):
        errors = {}
        key = tuple(self.delete_key.split(":"))
        if user_input is not None:
            try:
                await self.manager.delete_record(*key, reviewed=self.delete_reviewed)
            except ValueError as err:
                errors["base"] = str(err)
            else:
                return self.async_create_entry(title="", data={})
        row = next((r for r in self.manager.records
                    if (r["kind"], r["month"]) == key and not r["deleted"]), None)
        if row is None:
            return self.async_abort(reason="record_not_found")
        self.delete_reviewed = record_versions(self.manager.records, [key])
        return self.async_show_form(step_id="delete_confirm", data_schema=vol.Schema({}),
                                    errors=errors, description_placeholders={"summary": self.summary(row)})
