"""HA-native forms: configure, enter, correct and delete monthly bills."""
import probatio as vol
from homeassistant import config_entries
from homeassistant.components.file_upload import process_uploaded_file
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.util import dt as dt_util
from .const import DOMAIN
from .ledger import (GAS_ENERGY_UNIT, LedgerWriteUnverified, parse_import, record_versions,
                     row_unit, validate_record, validate_timezone)

from .xlsx_import import parse_xlsx


def _read_uploaded_workbook(hass, file_id):
    # Enter and leave the upload context on the executor, never on the HA event loop.
    with process_uploaded_file(hass, file_id) as path:
        return parse_xlsx(path)


RESOURCE_OPTIONS = ["electricity", "gas", "gas_kwh", "water"]
RESOURCE_NAMES = {
    "en": {"electricity": "Electricity", "gas": "Natural gas", "water": "Water"},
    "tr": {"electricity": "Elektrik", "gas": "Doğal gaz", "water": "Su"},
}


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
        return self.async_show_menu(step_id="init",
            menu_options=["record", "edit", "import_excel", "import", "undo_excel", "delete"])

    @property
    def language(self):
        # Dynamic dropdown labels and preview rows are not translation keys in HA.
        return getattr(getattr(self.hass, "config", None), "language", "en").split("-")[0]

    def bill_label(self, row):
        name = RESOURCE_NAMES.get(self.language, RESOURCE_NAMES["en"])[row["kind"]]
        return f"{row['month']} · {name}"

    def summary(self, row):
        unit = row_unit(row)
        return f"{self.bill_label(row)} · {row['consumption']} {unit} · {row['cost']} {self.manager.currency}"

    async def async_step_edit(self, user_input=None):
        choices = {
            f"{row['kind']}:{row['month']}": row
            for row in sorted(self.manager.records, key=lambda row: row["month"], reverse=True)
            if not row["deleted"]
        }
        if not choices:
            return self.async_abort(reason="no_records")
        errors = {}
        if user_input is not None:
            previous = choices.get(user_input.get("record"))
            if previous is not None:
                self.edit_previous = dict(previous)
                key = previous["kind"], previous["month"]
                self.edit_reviewed = record_versions(self.manager.records, [key])
                return await self.async_step_edit_record()
            errors["base"] = "record_not_found"
        options = [{"value": key, "label": self.bill_label(row)} for key, row in choices.items()]
        return self.async_show_form(step_id="edit", errors=errors, data_schema=vol.Schema({
            vol.Required("record"): selector.SelectSelector(
                selector.SelectSelectorConfig(options=options, mode=selector.SelectSelectorMode.DROPDOWN)),
        }))

    async def async_step_edit_record(self, user_input=None):
        previous = self.edit_previous
        if self.edit_reviewed != record_versions(self.manager.records, self.edit_reviewed):
            return self.async_abort(reason="edit_changed")
        errors = {}
        if user_input is not None:
            try:
                self.edit_pending = validate_record({
                    "kind": previous["kind"], "month": previous["month"],
                    "unit": user_input.get("unit", row_unit(previous))
                        if previous["kind"] == "gas" else row_unit(previous),
                    "consumption": user_input.get("consumption"), "cost": user_input.get("cost"),
                }, dt_util.utcnow(), self.manager.tz)
            except ValueError as err:
                errors["base"] = str(err)
            else:
                return await self.async_step_edit_confirm()
        defaults = previous if user_input is None else {
            **previous, **{key: user_input[key] for key in ("unit", "consumption", "cost") if key in user_input}
        }
        fields = {}
        if previous["kind"] == "gas":
            units = ["m³", GAS_ENERGY_UNIT]
            unit = row_unit(defaults)
            fields[vol.Required("unit", default=unit if unit in units else row_unit(previous))] = (
                selector.SelectSelector(selector.SelectSelectorConfig(options=units)))

        fields.update({
            vol.Required("consumption", default=str(defaults["consumption"])): str,
            vol.Required("cost", default=str(defaults["cost"])): str,
        })
        return self.async_show_form(step_id="edit_record", errors=errors, data_schema=vol.Schema(fields),
            description_placeholders={"bill": self.bill_label(previous), "unit": row_unit(previous)})

    async def async_step_edit_confirm(self, user_input=None):
        errors = {}
        if user_input is not None:
            try:
                await self.manager.save_record(self.edit_pending, reviewed=self.edit_reviewed)
            except ValueError as err:
                if str(err) == "record_changed":
                    return self.async_abort(reason="edit_changed")
                errors["base"] = str(err)
            except LedgerWriteUnverified:
                return self.async_abort(reason="write_unverified")
            else:
                return self.async_create_entry(title="", data={})
        return self.async_show_form(step_id="edit_confirm", data_schema=vol.Schema({}), errors=errors,
            description_placeholders={
                "previous": self.summary(self.edit_previous), "summary": self.summary(self.edit_pending),
            })

    async def async_step_undo_excel(self, user_input=None):
        if user_input is not None:
            try:
                await self.manager.undo_excel_import(self.undo_token)
            except ValueError as err:
                if str(err) not in {"undo_changed", "undo_unavailable"}:
                    raise
                return self.async_abort(reason=str(err))
            except LedgerWriteUnverified:
                return self.async_abort(reason="write_unverified")
            return self.async_create_entry(title="", data={})
        try:
            preview = self.manager.preview_excel_undo()
        except ValueError as err:
            if str(err) != "undo_unavailable":
                raise
            return self.async_abort(reason="undo_unavailable")
        if preview is None:
            return self.async_abort(reason="undo_unavailable")
        changes = preview["changes"]
        skipped = str(preview["skipped"])
        if not changes:
            return self.async_abort(reason="undo_no_applicable", description_placeholders={"skipped": skipped})
        self.undo_token = preview["token"]
        removed = "Kaldırılacak" if self.language == "tr" else "Will be removed"
        summaries = [
            f"{self.summary(row['after'])} → {self.summary(row['before']) if row['before'] else removed}"
            for row in changes
        ]
        return self.async_show_form(step_id="undo_excel", data_schema=vol.Schema({}),
            description_placeholders={"count": str(len(changes)), "skipped": skipped,
                                      "summary": "\n\n".join(summaries)})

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
                    self.track_excel = True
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
                self.track_excel = False
                return await self.async_step_import_confirm()
        return self.async_show_form(step_id="import", errors=errors, data_schema=vol.Schema({
            vol.Required("bills"):
                selector.TextSelector(selector.TextSelectorConfig(multiline=True)),
        }))

    async def async_step_import_confirm(self, user_input=None):
        errors = {}
        if user_input is not None:
            try:
                if self.track_excel:
                    await self.manager.save_records(self.pending_batch, reviewed=self.batch_reviewed, track_excel=True)
                else:
                    await self.manager.save_records(self.pending_batch, reviewed=self.batch_reviewed)
            except ValueError as err:
                errors["base"] = str(err)
            except LedgerWriteUnverified:
                return self.async_abort(reason="write_unverified")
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
            except LedgerWriteUnverified:
                return self.async_abort(reason="write_unverified")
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
            except LedgerWriteUnverified:
                return self.async_abort(reason="write_unverified")
            else:
                return self.async_create_entry(title="", data={})
        row = next((r for r in self.manager.records
                    if (r["kind"], r["month"]) == key and not r["deleted"]), None)
        if row is None:
            return self.async_abort(reason="record_not_found")
        self.delete_reviewed = record_versions(self.manager.records, [key])
        return self.async_show_form(step_id="delete_confirm", data_schema=vol.Schema({}),
                                    errors=errors, description_placeholders={"summary": self.summary(row)})
