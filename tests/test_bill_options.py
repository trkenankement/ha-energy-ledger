"""Exercise native options flow with synthetic HA and upload doubles."""
from contextlib import contextmanager
from datetime import datetime, timezone
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

COMPONENT = Path(__file__).resolve().parents[1] / "custom_components/energy_ledger"
NOW = datetime(2026, 12, 7, tzinfo=timezone.utc)
DATA = "kind;month;unit;consumption;cost\ngas;2026-11;kWh;224,67;351\n"
GAS = {"kind": "gas", "month": "2026-11", "unit": "kWh",
       "consumption": "100", "cost": "155", "deleted": False}
WATER = {"kind": "water", "month": "2026-10", "unit": "m³",
         "consumption": "6", "cost": "396", "deleted": False}


class Required(str):
    def __new__(cls, key, default=None):
        instance = super().__new__(cls, key)
        instance.default = default
        return instance


class Flow:
    def __init_subclass__(cls, **_):
        super().__init_subclass__()

    def async_show_form(self, **kwargs):
        return kwargs

    def async_show_menu(self, **kwargs):
        return kwargs

    def async_create_entry(self, **kwargs):
        return {"type": "create_entry", **kwargs}

    def async_abort(self, **kwargs):
        return {"type": "abort", **kwargs}


class BillOptionsTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.file_events = []
        self.executor = False
        self.contents = DATA

        @contextmanager
        def upload(hass, file_id):
            self.assertTrue(self.executor)
            if file_id != "fixture":
                raise ValueError("private token details must not be echoed")
            self.file_events.append("open")
            try:
                yield Path("fixture.xlsx")
            finally:
                self.file_events.append("closed")

        def parse(path):
            self.assertTrue(self.executor)
            self.assertEqual(path, Path("fixture.xlsx"))
            if isinstance(self.contents, Exception):
                raise self.contents
            if self.contents is None:
                raise ValueError("invalid workbook")
            rows = list(range(2, 2 + self.contents.count("\n") - 1))
            return SimpleNamespace(text=self.contents, rows=rows, columns=dict(zip(
                ("kind", "month", "unit", "consumption", "cost"), "ABCDE")))

        async def schedule(func, *args):
            self.executor = True
            try:
                return func(*args)
            finally:
                self.executor = False

        selector = SimpleNamespace(**{key: lambda *args, **kwargs: args or kwargs for key in (
            "FileSelector", "FileSelectorConfig", "TextSelector", "TextSelectorConfig",
            "SelectSelector", "SelectSelectorConfig")})
        selector.SelectSelectorMode = SimpleNamespace(DROPDOWN="dropdown")
        pseudo_package = ModuleType("bill_options_test")
        pseudo_package.__path__ = [str(COMPONENT)]
        mocks = {
            "bill_options_test": pseudo_package,
            "bill_options_test.xlsx_import": SimpleNamespace(read_xlsx=parse),
            "homeassistant": SimpleNamespace(config_entries=SimpleNamespace(ConfigFlow=Flow, OptionsFlow=Flow)),
            "homeassistant.components.file_upload": SimpleNamespace(process_uploaded_file=upload),
            "homeassistant.core": SimpleNamespace(callback=lambda fn: fn),
            "homeassistant.helpers": SimpleNamespace(selector=selector),
            "homeassistant.util": SimpleNamespace(dt=SimpleNamespace(utcnow=lambda: NOW)),
            "probatio": SimpleNamespace(Schema=lambda d: d, Required=Required),
        }
        with patch.dict(sys.modules, mocks):
            spec = spec_from_file_location("bill_options_test.config_flow", COMPONENT / "config_flow.py")
            flow = module_from_spec(spec)
            spec.loader.exec_module(flow)
        self.module = flow
        self.flow = flow.BillOptions()
        self.manager = SimpleNamespace(records=[], currency="TRY", tz=ZoneInfo("Europe/Istanbul"),
                                       save_records=AsyncMock(), save_record=AsyncMock(),
                                       delete_record=AsyncMock(), undo_excel_import=AsyncMock())
        self.flow.hass = SimpleNamespace(config=SimpleNamespace(language="en"), async_add_executor_job=schedule)
        self.flow.config_entry = SimpleNamespace(entry_id="fixture", runtime_data=self.manager)

    async def test_excel_is_native_and_explicitly_confirmed(self):
        self.assertIn("import_excel", (await self.flow.async_step_init())["menu_options"])
        form = await self.flow.async_step_import_excel()
        self.assertIn("workbook", form["data_schema"])
        self.assertTrue(form["description_placeholders"]["template_url"].endswith(
            "/examples/fatura-sablonu.xlsx"))
        preview = await self.flow.async_step_import_excel({"workbook": "fixture"})
        self.assertEqual(preview["step_id"], "import_confirm")
        self.assertEqual(preview["description_placeholders"]["count"], "1")
        self.assertEqual(self.file_events, ["open", "closed"])
        self.manager.save_records.assert_not_awaited()
        self.assertEqual((await self.flow.async_step_import_confirm({}))["type"], "create_entry")
        args, kwargs = self.manager.save_records.await_args
        self.assertEqual(args[0][0]["unit"], "kWh")
        self.assertEqual(args[0][0]["consumption"], "224.67")
        self.assertIn(("gas", "2026-11"), kwargs["reviewed"])
        self.assertIs(kwargs["track_excel"], True)

    async def test_add_bill_defaults_to_previous_month_and_last_resource(self):
        form = await self.flow.async_step_record()
        defaults = {key: key.default for key in form["data_schema"]}
        self.assertEqual((defaults["kind"], defaults["month"]), ("electricity", "2026-11"))
        await self.flow.async_step_record({"kind": "gas_kwh", "month": "2026-10",
                                           "consumption": "100", "cost": "150"})
        await self.flow.async_step_confirm({})
        form = await self.flow.async_step_record()
        self.assertEqual({key: key.default for key in form["data_schema"]}["kind"], "gas_kwh")
        # A rejected form keeps what the user typed.
        retry = await self.flow.async_step_record({"kind": "water", "month": "2026-13",
                                                   "consumption": "1", "cost": "2"})
        self.assertEqual(retry["errors"], {"base": "invalid_period"})
        self.assertEqual({key: key.default for key in retry["data_schema"]}["month"], "2026-13")

    async def test_add_bill_accepts_the_same_period_spellings_as_imports(self):
        for typed in ("2026/10", "10.2026", " 2026-10 "):
            with self.subTest(typed=typed):
                form = await self.flow.async_step_record({"kind": "water", "month": typed,
                                                          "consumption": "1", "cost": "2"})
                self.assertEqual(form["step_id"], "confirm")
                self.assertEqual(self.flow.pending["month"], "2026-10")
        retry = await self.flow.async_step_record({"kind": "water", "month": "10/2026",
                                                   "consumption": "1", "cost": "2"})
        self.assertEqual(retry["errors"], {"base": "invalid_period"})

    async def test_delete_list_matches_edit_list_newest_first(self):
        self.manager.records = [dict(WATER), dict(GAS), {**GAS, "month": "2026-09"},
                                {**WATER, "month": "2026-11", "deleted": True}]
        self.flow.hass.config.language = "tr"
        widget = (await self.flow.async_step_delete())["data_schema"]["record"][0]
        self.assertEqual(widget["mode"], "dropdown")
        self.assertEqual([option["value"] for option in widget["options"]],
                         ["gas:2026-11", "water:2026-10", "gas:2026-09"])
        self.assertEqual(widget["options"][1]["label"], "2026-10 · Su · 6 m³ · 396,00 ₺")
        edit = (await self.flow.async_step_edit())["data_schema"]["record"][0]
        self.assertEqual([option["value"] for option in edit["options"]],
                         [option["value"] for option in widget["options"]])
        missing = await self.flow.async_step_delete({"record": "water:2026-11"})
        self.assertEqual(missing["errors"], {"base": "record_not_found"})
        confirm = await self.flow.async_step_delete({"record": "water:2026-10"})
        self.assertEqual(confirm["step_id"], "delete_confirm")

    async def test_number_format_keeps_entered_precision(self):
        self.flow.hass.config.language = "tr"
        row = {**GAS, "consumption": "1234.567", "cost": "1850.4"}
        self.assertEqual(self.flow.summary(row), "2026-11 · Doğal gaz · 1234,567 kWh · 1850,40 ₺")
        self.assertEqual(self.flow.money("12.345"), "12,345 ₺")
        self.manager.currency = "EUR"
        self.assertEqual(self.flow.money("3"), "3,00 €")
        self.flow.hass.config.language = "en"
        self.assertEqual(self.flow.money("3"), "3.00 EUR")

    async def test_options_explain_an_entry_that_did_not_load(self):
        self.flow.config_entry = SimpleNamespace(entry_id="fixture")
        self.assertEqual(await self.flow.async_step_init(), {"type": "abort", "reason": "not_loaded"})

    async def test_text_import_does_not_create_undo_journal(self):
        await self.flow.async_step_import({"bills": DATA})
        await self.flow.async_step_import_confirm({})
        self.assertNotIn("track_excel", self.manager.save_records.await_args.kwargs)

    async def test_unusable_upload_is_generic_and_never_saved(self):
        self.contents = None
        err = await self.flow.async_step_import_excel({"workbook": "fixture"})
        self.assertEqual(err["errors"], {"base": "invalid_workbook"})
        self.assertEqual(self.file_events, ["open", "closed"])
        missing = await self.flow.async_step_import_excel({"workbook": "missing-private-id"})
        self.assertEqual(missing["errors"], {"base": "invalid_workbook"})
        self.assertNotIn("missing-private-id", repr(missing))
        self.manager.save_records.assert_not_awaited()

    async def test_import_errors_name_row_column_and_reason(self):
        self.contents = ("kind;month;unit;consumption;cost\ngas;2026-11;kWh;224,67;351\n"
                         "water;2026-10;m3;1.234,5;90\n")
        for lang, expected in (("en", {"row": "3", "column": "Consumption (D)", "reason": "enter a valid number"}),
                               ("tr", {"row": "3", "column": "Tüketim (D)", "reason": "geçerli bir sayı"})):
            self.flow.hass.config.language = lang
            with self.subTest(lang=lang):
                form = await self.flow.async_step_import_excel({"workbook": "fixture"})
                self.assertEqual(form["errors"], {"base": "import_cell"})
                values = form["description_placeholders"]
                self.assertEqual((values["row"], values["column"]), (expected["row"], expected["column"]))
                self.assertTrue(values["reason"].startswith(expected["reason"]), values["reason"])

        class CellError(ValueError):
            code, reason, row, column, field = "import_cell", "formula", 7, "E", "cost"
        self.contents = CellError("import_cell")
        form = await self.flow.async_step_import_excel({"workbook": "fixture"})
        self.assertEqual(form["errors"], {"base": "import_cell"})
        self.assertEqual(form["description_placeholders"]["column"], "Tutar (E)")
        self.assertIn("formül", form["description_placeholders"]["reason"])
        text = await self.flow.async_step_import({"bills": "kind;month;unit;consumption;cost\n"
                                                            "gas;2026-11;kWh;1;2\ngas;2026-11;kWh;3;4"})
        self.assertEqual(text["errors"], {"base": "import_row"})
        self.assertEqual(text["description_placeholders"]["row"], "3")
        header = await self.flow.async_step_import({"bills": "wrong;header\n"})
        self.assertEqual((header["errors"], header["description_placeholders"]), ({"base": "import_header"}, {}))
        self.manager.save_records.assert_not_awaited()

    async def test_preview_warns_when_one_import_mixes_gas_units(self):
        for lang, word in (("en", "Warning"), ("tr", "Uyarı")):
            self.flow.hass.config.language = lang
            with self.subTest(lang=lang):
                mixed = await self.flow.async_step_import({"bills": "kind;month;unit;consumption;cost\n"
                                                                    "gas;2026-10;m3;10;200\ngas;2026-11;kWh;105;210"})
                self.assertTrue(mixed["description_placeholders"]["warning"].startswith(word))
        single = await self.flow.async_step_import({"bills": DATA})
        self.assertEqual(single["description_placeholders"]["warning"], "")

    async def test_existing_bill_review_and_stale_guard(self):
        self.manager.records = [{"kind": "gas", "month": "2026-11", "unit": "kWh",
                                 "consumption": "100", "cost": "155", "deleted": False}]
        preview = await self.flow.async_step_import_excel({"workbook": "fixture"})
        self.assertEqual(preview["description_placeholders"]["replaced"], "1")
        self.assertIn("155.00 TRY →", preview["description_placeholders"]["summary"])
        self.manager.save_records.side_effect = ValueError("record_changed")
        review = await self.flow.async_step_import_confirm({})
        self.assertEqual(review["errors"], {"base": "record_changed"})

    async def test_single_bill_uses_same_existing_confirmation(self):
        p = await self.flow.async_step_record({"kind": "gas_kwh", "month": "2026-11",
                                               "consumption": "224,67", "cost": "351"})
        self.assertEqual(p["step_id"], "confirm")
        self.manager.save_record.assert_not_awaited()
        await self.flow.async_step_confirm({})
        self.assertEqual(self.manager.save_record.await_args.args[0]["unit"], "kWh")

    async def test_edit_selector_defaults_identity_and_preview(self):
        self.manager.records = [dict(WATER), dict(GAS),
                                {**WATER, "month": "2026-09", "deleted": True}]
        menu = (await self.flow.async_step_init())["menu_options"]
        self.assertIn("edit", menu)
        self.assertIn("undo_excel", menu)
        for lang, labels in (("en", ("Natural gas", "Water")), ("tr-TR", ("Doğal gaz", "Su"))):
            self.flow.hass.config.language = lang
            with self.subTest(lang=lang):
                choices = (await self.flow.async_step_edit())["data_schema"]["record"][0]
                self.assertEqual(choices, {"mode": "dropdown", "options": [
                    {"value": "gas:2026-11", "label": f"2026-11 · {labels[0]}"},
                    {"value": "water:2026-10", "label": f"2026-10 · {labels[1]}"},
                ]})
        form = await self.flow.async_step_edit({"record": "gas:2026-11"})
        self.assertEqual(form["step_id"], "edit_record")
        self.assertEqual(form["description_placeholders"], {"bill": "2026-11 · Doğal gaz", "unit": "kWh"})
        self.assertEqual({key: key.default for key in form["data_schema"]},
                         {"consumption": "100", "cost": "155", "unit": "kWh"})
        review = await self.flow.async_step_edit_record({"unit": "m³", "consumption": "15,3", "cost": "159",
                                                      "kind": "water", "month": "2026-10"})
        self.assertEqual(review["step_id"], "edit_confirm")
        self.assertEqual(review["description_placeholders"], {
            "previous": "2026-11 · Doğal gaz · 100 kWh · 155,00 ₺",
            "summary": "2026-11 · Doğal gaz · 15,3 m³ · 159,00 ₺"})
        self.manager.save_record.assert_not_awaited()
        self.assertEqual((await self.flow.async_step_edit_confirm({}))["type"], "create_entry")
        args, kwargs = self.manager.save_record.await_args
        self.assertEqual(args[0], {**GAS, "unit": "m³", "consumption": "15.3", "cost": "159"})
        self.assertEqual(kwargs["reviewed"], {("gas", "2026-11"): ("kWh", "100", "155", False)})

    async def test_edit_conflicts_do_not_reset_initial_baseline(self):
        self.manager.records = [dict(WATER)]
        self.assertEqual((await self.flow.async_step_edit({"record": "missing"}))["errors"],
                         {"base": "record_not_found"})
        form = await self.flow.async_step_edit({"record": "water:2026-10"})
        self.assertNotIn("unit", form["data_schema"])
        self.manager.records[0]["cost"] = "365"
        edit = await self.flow.async_step_edit_record({"consumption": "15", "cost": "160"})
        self.assertEqual(edit, {"type": "abort", "reason": "edit_changed"})
        self.manager.save_record.assert_not_awaited()

        await self.flow.async_step_edit({"record": "water:2026-10"})
        await self.flow.async_step_edit_record({"consumption": "15", "cost": "160"})
        self.manager.records[0]["cost"] = "381"
        self.manager.save_record.side_effect = ValueError("record_changed")
        commit = await self.flow.async_step_edit_confirm({})
        self.assertEqual(commit, {"type": "abort", "reason": "edit_changed"})
        self.assertEqual(self.manager.save_record.await_args.kwargs["reviewed"],
                         {("water", "2026-10"): ("m³", "6", "365", False)})

    async def test_undo_review_localized_and_explicit(self):
        self.manager.preview_excel_undo = lambda: {
            "token": "review-only", "changes": [{"before": GAS, "after": {**GAS, "cost": "351"}},
                                                {"before": None, "after": WATER}],
            "skipped": 1}
        for lang, gas, before, after, water in (
                ("en", "Natural gas", "351.00 TRY", "155.00 TRY", "2026-10 · Water · 6 m³ · 396.00 TRY"),
                ("tr", "Doğal gaz", "351,00 ₺", "155,00 ₺", "2026-10 · Su · 6 m³ · 396,00 ₺")):
            self.flow.hass.config.language = lang
            with self.subTest(lang=lang):
                review = await self.flow.async_step_undo_excel()
                self.assertEqual(review["step_id"], "undo_excel")
                values = review["description_placeholders"]
                self.assertEqual((values["count"], values["skipped"]), ("2", "1"))
                self.assertEqual(values["summary"],
                                 f"2026-11 · {gas} · 100 kWh · {before} → 2026-11 · {gas} · 100 kWh · {after}")
                self.assertEqual(values["removed"], water)
                self.assertNotIn("review-only", repr(review))
                self.manager.undo_excel_import.assert_not_awaited()
        self.assertEqual((await self.flow.async_step_undo_excel({}))["type"], "create_entry")
        self.manager.undo_excel_import.assert_awaited_once_with("review-only")

    async def test_undo_conflict_or_nothing_to_restore(self):
        def unavailable():
            raise ValueError("undo_unavailable")

        self.manager.preview_excel_undo = unavailable
        self.assertEqual(await self.flow.async_step_undo_excel(), {"type": "abort", "reason": "undo_unavailable"})
        self.manager.preview_excel_undo = lambda: {"token": "nothing", "changes": [], "skipped": 2}
        self.assertEqual(await self.flow.async_step_undo_excel(), {"type": "abort", "reason": "undo_no_applicable",
                                                                 "description_placeholders": {"skipped": "2"}})
        self.manager.undo_excel_import.assert_not_awaited()
        self.manager.preview_excel_undo = lambda: {"token": "stale", "changes": [{"before": None, "after": WATER}],
                                                   "skipped": 0}
        await self.flow.async_step_undo_excel()
        self.manager.undo_excel_import.side_effect = ValueError("undo_changed")
        self.assertEqual(await self.flow.async_step_undo_excel({}), {"type": "abort", "reason": "undo_changed"})
        self.manager.undo_excel_import.assert_awaited_once_with("stale")

    async def test_unverified_writes_require_reopening_and_never_expose_details(self):
        self.manager.records = [dict(GAS), dict(WATER)]
        self.manager.preview_excel_undo = lambda: {"token": "fixture", "changes": [
            {"before": None, "after": WATER}], "skipped": 0}
        unverified = self.module.LedgerWriteUnverified
        self.assertFalse(issubclass(unverified, OSError))
        steps = (
            (lambda: self.flow.async_step_edit({"record": "gas:2026-11"}),
             lambda: self.flow.async_step_edit_record({"consumption": "130", "cost": "219"}),
             self.flow.async_step_edit_confirm, self.manager.save_record),
            (lambda: self.flow.async_step_record({"kind": "water", "month": "2026-11",
                                                  "consumption": "5", "cost": "90"}),
             None, self.flow.async_step_confirm, self.manager.save_record),
            (lambda: self.flow.async_step_delete({"record": "water:2026-10"}),
             None, self.flow.async_step_delete_confirm, self.manager.delete_record),
            (lambda: self.flow.async_step_import_excel({"workbook": "fixture"}),
             None, self.flow.async_step_import_confirm, self.manager.save_records),
            (self.flow.async_step_undo_excel, None,
             self.flow.async_step_undo_excel, self.manager.undo_excel_import),
        )
        for open_form, fill, confirm, save in steps:
            with self.subTest(step=confirm.__name__):
                await open_form()
                if fill:
                    await fill()
                save.side_effect = unverified("private storage file details")
                result = await confirm({})
                self.assertEqual(result, {"type": "abort", "reason": "write_unverified"})
                self.assertNotIn("private", repr(result))
                save.side_effect = None
