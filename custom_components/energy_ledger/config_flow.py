"""HA-native forms: configure, enter, correct and delete monthly bills."""
from datetime import timedelta
from decimal import Decimal

import probatio as vol
from homeassistant import config_entries
from homeassistant.components.file_upload import process_uploaded_file
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.util import dt as dt_util
from .const import DOMAIN
from .ledger import (GAS_ENERGY_UNIT, LedgerWriteUnverified, normal_period, parse_import,
                     record_versions, row_unit, validate_record, validate_timezone)

from .xlsx_import import read_xlsx


def _read_uploaded_workbook(hass, file_id):
    # Enter and leave the upload context on the executor, never on the HA event loop.
    with process_uploaded_file(hass, file_id) as path:
        return read_xlsx(path)


RESOURCE_OPTIONS = ["electricity", "gas", "gas_kwh", "water"]
RESOURCE_NAMES = {
    "en": {"electricity": "Electricity", "gas": "Natural gas", "water": "Water"},
    "tr": {"electricity": "Elektrik", "gas": "Doğal gaz", "water": "Su"},
}
CURRENCY_SYMBOLS = {"TRY": "₺", "EUR": "€", "USD": "$", "GBP": "£"}
# Links in translations must be placeholders (hassfest). HEAD follows the default branch.
TEMPLATE_URL = ("https://raw.githubusercontent.com/trkenankement/ha-energy-ledger/HEAD/"
                "examples/fatura-sablonu.xlsx")
MIXED_GAS_UNITS = {
    "en": "Warning: this import enters natural gas in both m³ and kWh. The two units are kept "
          "in separate consumption statistics; use one unit for every month if you can.\n\n",
    "tr": "Uyarı: Bu aktarımda doğal gaz hem m³ hem kWh ile girilmiş. İki birim ayrı tüketim "
          "istatistiklerinde tutulur; mümkünse tüm aylarda aynı birimi kullanın.\n\n",
}
# Import errors name the column by the header users see in the template.
FIELD_NAMES = {
    "en": {"kind": "Kind", "month": "Month", "unit": "Unit", "consumption": "Consumption", "cost": "Cost"},
    "tr": {"kind": "Tür", "month": "Dönem", "unit": "Birim", "consumption": "Tüketim", "cost": "Tutar"},
}
# {reason} placeholders of import_cell/import_row; HA cannot translate placeholders.
IMPORT_REASONS = {
    "en": {
        "formula": "it contains a formula; type the calculated value instead",
        "invalid_text": "the text is too long or contains hidden characters",
        "unsupported_cell": "TRUE/FALSE and error values are not supported",
        "empty": "the cell is empty",
        "invalid_kind": "unknown kind; use Electricity, Natural gas or Water (Elektrik, Doğal Gaz, Su)",
        "invalid_unit": "unknown unit; use kWh for electricity, m³ or kWh for natural gas and m³ for water",
        "invalid_period": "use a month such as 2026-01 within the last 120 months, not in the future",
        "date_amount": "the number is formatted as a date; change the cell format to Number",
        "invalid_amount": "enter a valid number such as 1234.56, without thousands separators "
                          "(1,234.56) or a currency",
        "duplicate_record": "the same kind and month appear on an earlier row; keep one row",
        "field_count": "five fields are required: kind;month;unit;consumption;cost",
        "too_many_rows": "at most 360 records can be imported at once",
        "unsupported_timezone": "your time zone does not use a whole-hour UTC offset in this month",
    },
    "tr": {
        "formula": "formül var; hücreye hesaplanmış değeri yazın",
        "invalid_text": "metin çok uzun veya görünmeyen karakter içeriyor",
        "unsupported_cell": "DOĞRU/YANLIŞ ve hata değerleri desteklenmiyor",
        "empty": "hücre boş",
        "invalid_kind": "tür tanınmadı; Elektrik, Doğal Gaz veya Su (electricity, gas, water) yazın",
        "invalid_unit": "birim tanınmadı; elektrik için kWh, doğal gaz için m³ veya kWh, su için m³ yazın",
        "invalid_period": "dönem 2026-01 gibi, gelecekte olmayan ve son 120 ay içindeki bir ay olmalı",
        "date_amount": "sayı tarih olarak biçimlendirilmiş; hücre biçimini Sayı yapın",
        "invalid_amount": "geçerli bir sayı girin, örn. 1234,56; binlik ayırıcı (1.234,56) ve "
                          "para birimi (TL) yazmayın",
        "duplicate_record": "aynı tür ve dönem daha önceki bir satırda da var; tek satır bırakın",
        "field_count": "beş alan olmalı: tür;dönem;birim;tüketim;tutar",
        "too_many_rows": "tek seferde en fazla 360 kayıt aktarılabilir",
        "unsupported_timezone": "saat diliminiz bu ayda tam saatlik UTC farkı kullanmıyor",
    },
}


class EnergyLedgerFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        errors = {}
        if user_input is not None:
            timezone = await dt_util.async_get_time_zone(self.hass.config.time_zone)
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
        return self.config_entry.runtime_data

    async def async_step_init(self, user_input=None):
        if getattr(self.config_entry, "runtime_data", None) is None:
            # Setup failed (for example an unreadable bill file): see Repairs.
            return self.async_abort(reason="not_loaded")
        return self.async_show_menu(step_id="init",
            menu_options=["record", "edit", "import_excel", "import", "undo_excel", "delete"])

    @property
    def language(self):
        # Dynamic dropdown labels and preview rows are not translation keys in HA.
        return getattr(getattr(self.hass, "config", None), "language", "en").split("-")[0]

    def import_error(self, err, columns=None, *, fallback=None):
        """Return (error key, placeholders); never echo other exception details."""
        code = getattr(err, "code", None)
        if code is None:
            return fallback or str(err), {}
        if code not in ("import_cell", "import_row"):
            return code, {}
        language = self.language if self.language in IMPORT_REASONS else "en"
        reason = IMPORT_REASONS[language].get(err.reason, err.reason)
        placeholders = {"row": str(err.row), "reason": reason}
        if code == "import_cell":
            letter = err.column or (columns or {}).get(err.field)
            name = FIELD_NAMES[language].get(err.field)
            placeholders["column"] = (f"{name} ({letter})" if name and letter else name or letter or "?")
        return code, placeholders

    def bill_label(self, row):
        name = RESOURCE_NAMES.get(self.language, RESOURCE_NAMES["en"])[row["kind"]]
        return f"{row['month']} · {name}"

    def number(self, value, *, places=0):
        """Show a stored decimal; Turkish uses a decimal comma, never a thousands mark."""
        number = Decimal(value)
        if -number.as_tuple().exponent < places:
            number = number.quantize(Decimal(1).scaleb(-places))
        text = format(number, "f")
        return text.replace(".", ",") if self.language == "tr" else text

    def money(self, value):
        currency = self.manager.currency
        if self.language == "tr":
            return f"{self.number(value, places=2)} {CURRENCY_SYMBOLS.get(currency, currency)}"
        return f"{self.number(value, places=2)} {currency}"

    def summary(self, row):
        return (f"{self.bill_label(row)} · {self.number(row['consumption'])} {row_unit(row)} · "
                f"{self.money(row['cost'])}")

    def bill_options(self, label):
        """Active bills, newest period first, as dropdown options keyed kind:month."""
        rows = sorted((row for row in self.manager.records if not row["deleted"]),
                      key=lambda row: (row["month"], row["kind"]), reverse=True)
        choices = {f"{row['kind']}:{row['month']}": row for row in rows}
        options = [{"value": key, "label": label(row)} for key, row in choices.items()]
        return choices, selector.SelectSelector(
            selector.SelectSelectorConfig(options=options, mode=selector.SelectSelectorMode.DROPDOWN))

    async def async_step_edit(self, user_input=None):
        choices, widget = self.bill_options(self.bill_label)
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
        return self.async_show_form(step_id="edit", errors=errors, data_schema=vol.Schema({
            vol.Required("record"): widget,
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
        restored = [f"{self.summary(row['after'])} → {self.summary(row['before'])}"
                    for row in changes if row["before"]]
        removed = [self.summary(row["after"]) for row in changes if not row["before"]]
        return self.async_show_form(step_id="undo_excel", data_schema=vol.Schema({}),
            description_placeholders={"count": str(len(changes)), "skipped": skipped,
                                      "summary": "\n\n".join(restored) or "—",
                                      "removed": "\n\n".join(removed) or "—"})

    async def async_step_import_excel(self, user_input=None):
        errors = {}
        placeholders = {}
        if user_input is not None:
            try:
                table = await self.hass.async_add_executor_job(
                    _read_uploaded_workbook, self.hass, user_input["workbook"])
            except (OSError, ValueError, KeyError) as err:
                errors["base"], placeholders = self.import_error(err, fallback="invalid_workbook")
            else:
                try:
                    self.pending_batch = parse_import(table.text, dt_util.utcnow(), self.manager.tz,
                                                      source_rows=table.rows)
                except ValueError as err:
                    errors["base"], placeholders = self.import_error(err, table.columns)
                else:
                    self.track_excel = True
                    return await self.async_step_import_confirm()
        return self.async_show_form(step_id="import_excel", errors=errors, data_schema=vol.Schema({
            vol.Required("workbook"): selector.FileSelector(selector.FileSelectorConfig(accept=".xlsx")),
        }), description_placeholders={"template_url": TEMPLATE_URL, **placeholders})

    async def async_step_import(self, user_input=None):
        errors = {}
        placeholders = {}
        if user_input is not None:
            try:
                self.pending_batch = parse_import(user_input["bills"], dt_util.utcnow(), self.manager.tz)
            except ValueError as err:
                errors["base"], placeholders = self.import_error(err)
            else:
                self.track_excel = False
                return await self.async_step_import_confirm()
        return self.async_show_form(step_id="import", errors=errors, data_schema=vol.Schema({
            vol.Required("bills"):
                selector.TextSelector(selector.TextSelectorConfig(multiline=True)),
        }), description_placeholders=placeholders)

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
        gas_units = {row_unit(row) for row in self.pending_batch if row["kind"] == "gas"}
        warning = MIXED_GAS_UNITS.get(self.language, MIXED_GAS_UNITS["en"]) if len(gas_units) > 1 else ""
        return {"count": str(len(summaries)), "replaced": str(sum(row is not None for row in previous)),
                "summary": "\n\n".join(summaries), "warning": warning}

    async def async_step_record(self, user_input=None):
        errors = {}
        if user_input is not None:
            try:
                bill = dict(user_input)
                # Same period spellings as Excel and pasted text: 2026/01, 01.2026.
                bill["month"] = normal_period(str(bill.get("month", "")).strip())
                if bill["kind"] == "gas_kwh":
                    bill.update(kind="gas", unit=GAS_ENERGY_UNIT)
                else:
                    bill.pop("unit", None)
                record = validate_record(bill, dt_util.utcnow(), self.manager.tz)
            except ValueError as err:
                errors["base"] = str(err)
            else:
                self.pending = record
                self.pending_resource = user_input["kind"]
                return await self.async_step_confirm()
        defaults = user_input or {}
        # Bills usually arrive the month after consumption: offer the previous
        # month and the resource entered last in this Home Assistant session.
        local = dt_util.utcnow().astimezone(self.manager.tz)
        previous_month = (local.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
        last = getattr(self.manager, "last_resource", None)
        return self.async_show_form(step_id="record", errors=errors, data_schema=vol.Schema({
            vol.Required("kind", default=defaults.get("kind", last if last in RESOURCE_OPTIONS else "electricity")):
                selector.SelectSelector(
                    selector.SelectSelectorConfig(options=RESOURCE_OPTIONS, translation_key="resource")),
            vol.Required("month", default=defaults.get("month", previous_month)): str,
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
                self.manager.last_resource = self.pending_resource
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
        choices, widget = self.bill_options(self.summary)
        if not choices:
            return self.async_abort(reason="no_records")
        errors = {}
        if user_input is not None:
            self.delete_key = user_input.get("record")
            if self.delete_key in choices:
                return await self.async_step_delete_confirm()
            errors["base"] = "record_not_found"
        return self.async_show_form(step_id="delete", errors=errors, data_schema=vol.Schema({
            vol.Required("record"): widget,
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
