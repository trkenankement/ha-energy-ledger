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


class Flow:
    def __init_subclass__(cls, **_):
        super().__init_subclass__()

    def async_show_form(self, **kwargs):
        return kwargs

    def async_show_menu(self, **kwargs):
        return kwargs

    def async_create_entry(self, **kwargs):
        return {"type": "create_entry", **kwargs}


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
            if self.contents is None:
                raise ValueError("invalid workbook")
            return self.contents

        async def schedule(func, *args):
            self.executor = True
            try:
                return func(*args)
            finally:
                self.executor = False

        selector = SimpleNamespace(**{key: lambda *args, **kwargs: args or kwargs for key in (
            "FileSelector", "FileSelectorConfig", "TextSelector", "TextSelectorConfig",
            "SelectSelector", "SelectSelectorConfig")})
        pseudo_package = ModuleType("bill_options_test")
        pseudo_package.__path__ = [str(COMPONENT)]
        mocks = {
            "bill_options_test": pseudo_package,
            "bill_options_test.xlsx_import": SimpleNamespace(parse_xlsx=parse),
            "homeassistant": SimpleNamespace(config_entries=SimpleNamespace(ConfigFlow=Flow, OptionsFlow=Flow)),
            "homeassistant.components.file_upload": SimpleNamespace(process_uploaded_file=upload),
            "homeassistant.core": SimpleNamespace(callback=lambda fn: fn),
            "homeassistant.helpers": SimpleNamespace(selector=selector),
            "homeassistant.util": SimpleNamespace(dt=SimpleNamespace(utcnow=lambda: NOW)),
            "probatio": SimpleNamespace(Schema=lambda d: d, Required=lambda key, **_: key),
        }
        with patch.dict(sys.modules, mocks):
            spec = spec_from_file_location("bill_options_test.config_flow", COMPONENT / "config_flow.py")
            flow = module_from_spec(spec)
            spec.loader.exec_module(flow)
        self.flow = flow.BillOptions()
        self.manager = SimpleNamespace(records=[], currency="TRY", tz=ZoneInfo("Europe/Istanbul"),
                                       save_records=AsyncMock(), save_record=AsyncMock())
        self.flow.hass = SimpleNamespace(data={"energy_ledger": {"fixture": self.manager}},
                                        async_add_executor_job=schedule)
        self.flow.config_entry = SimpleNamespace(entry_id="fixture")

    async def test_excel_is_native_and_explicitly_confirmed(self):
        self.assertIn("import_excel", (await self.flow.async_step_init())["menu_options"])
        self.assertIn("workbook", (await self.flow.async_step_import_excel())["data_schema"])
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

    async def test_unusable_upload_is_generic_and_never_saved(self):
        self.contents = None
        err = await self.flow.async_step_import_excel({"workbook": "fixture"})
        self.assertEqual(err["errors"], {"base": "invalid_workbook"})
        self.assertEqual(self.file_events, ["open", "closed"])
        missing = await self.flow.async_step_import_excel({"workbook": "missing-private-id"})
        self.assertEqual(missing["errors"], {"base": "invalid_workbook"})
        self.assertNotIn("missing-private-id", repr(missing))
        self.manager.save_records.assert_not_awaited()

    async def test_existing_bill_review_and_stale_guard(self):
        self.manager.records = [{"kind": "gas", "month": "2026-11", "unit": "kWh",
                                 "consumption": "100", "cost": "155", "deleted": False}]
        preview = await self.flow.async_step_import_excel({"workbook": "fixture"})
        self.assertEqual(preview["description_placeholders"]["replaced"], "1")
        self.assertIn("155 TRY →", preview["description_placeholders"]["summary"])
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
