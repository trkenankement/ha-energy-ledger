"""Test the dashboard response and its HA registration/auth contract in isolation."""
import importlib.util
from inspect import iscoroutinefunction
from datetime import datetime, timezone
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "energy_ledger"
NOW = datetime(2026, 12, 31, 22, tzinfo=timezone.utc)


def bill(kind, month, *, deleted=False):
    return {"kind": kind, "month": month, "consumption": "15.00", "cost": "20",
            "unit": "kWh" if kind == "electricity" else "m³",
            "deleted": deleted, "internal": "never expose"}


class Connection:
    def __init__(self, admin, user_id='reviewer'):
        self.user = SimpleNamespace(is_admin=admin, id=user_id)
        self.response = None

    def send_result(self, _id, data):
        self.response = data

    def send_error(self, _id, code, _message):
        self.response = code


class DashboardTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.panels = {}
        self.commands = []
        self.paths = []
        frontend = SimpleNamespace(
            async_panel_exists=lambda _hass, path: path in self.panels,
            async_remove_panel=lambda _hass, path: self.panels.pop(path),
        )

        async def register_panel(_hass, **kwargs):
            self.panels[kwargs["frontend_url_path"]] = kwargs

        async def register_static(paths):
            self.paths.extend(paths)

        def require_admin(handler):
            def command(hass, conn, msg):
                if not conn.user.is_admin:
                    conn.send_error(msg["id"], "unauthorized", "Admin only")
                    return None
                return handler(hass, conn, msg)

            if iscoroutinefunction(handler):
                async def async_command(hass, conn, msg):
                    result = command(hass, conn, msg)
                    if result is not None:
                        return await result
                    return None

                return async_command
            return command

        self.manager = SimpleNamespace(
            currency="TRY", tz=ZoneInfo("Europe/Istanbul"),
            entry=SimpleNamespace(entry_id="configured-entry"),
            save_records=AsyncMock(), records=[
                bill("gas", "2024-12"), bill("water", "2026-11"),
                bill("electricity", "2026-12"), bill("water", "2026-10", deleted=True),
                bill("gas", "2026-12") | {"unit": "kWh"},
            ],
        )
        self.hass = SimpleNamespace(
            data={"energy_ledger": {"configured-entry": self.manager}},
            http=SimpleNamespace(async_register_static_paths=register_static),
            config=SimpleNamespace(language="tr"),
        )
        ledger_spec = importlib.util.spec_from_file_location("dashboard_test.ledger", ROOT / "ledger.py")
        ledger = importlib.util.module_from_spec(ledger_spec)
        ledger_spec.loader.exec_module(ledger)
        mocks = {
            "homeassistant": ModuleType("homeassistant"),
            "homeassistant.components": SimpleNamespace(
                frontend=frontend,
                panel_custom=SimpleNamespace(async_register_panel=register_panel),
                websocket_api=SimpleNamespace(
                    require_admin=require_admin,
                    async_response=lambda handler: handler,
                    websocket_command=lambda _schema: lambda handler: handler,
                    async_register_command=lambda _hass, command: self.commands.append(command),
                ),
            ),
            "homeassistant.components.http": SimpleNamespace(
                StaticPathConfig=lambda *args: args,
            ),
            "homeassistant.core": SimpleNamespace(callback=lambda func: func),
            "homeassistant.util": SimpleNamespace(dt=SimpleNamespace(utcnow=lambda: NOW)),
            "probatio": SimpleNamespace(
                Required=str, Optional=str, Range=lambda **kw: kw, All=tuple_wrap,
                In=tuple, Length=lambda **kw: kw, Match=str,
            ),
            "dashboard_test": ModuleType("dashboard_test"),
            "dashboard_test.ledger": ledger,
            "dashboard_test.const": SimpleNamespace(DOMAIN="energy_ledger"),
        }
        with patch.dict(sys.modules, mocks):
            spec = importlib.util.spec_from_file_location("dashboard_test.panel", ROOT / "panel.py")
            self.panel = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.panel)

    def test_response_filters_year_deletion_and_internal_metadata(self):
        data = self.panel.dashboard_data(self.manager, NOW)
        self.assertEqual(data["years"], [2027, 2026, 2024])
        self.assertEqual(data["year"], 2026)
        self.assertEqual(data["current_month"], "2027-01")
        self.assertEqual(data["records"], [
            {"kind": "water", "month": "2026-11", "consumption": "15.00", "cost": "20", "unit": "m³"},
            {"kind": "electricity", "month": "2026-12", "consumption": "15.00", "cost": "20", "unit": "kWh"},
            {"kind": "gas", "month": "2026-12", "consumption": "15.00", "cost": "20", "unit": "kWh"},
        ])
        self.assertEqual(self.panel.dashboard_data(self.manager, NOW, 2024)["records"][0]["month"], "2024-12")
        self.assertEqual(self.panel.dashboard_data(self.manager, NOW, 2027)["records"], [])

    def test_only_admin_command_and_ledger_required(self):
        connection = Connection(False)
        self.panel.ws_dashboard(self.hass, connection, {"id": 1})
        self.assertEqual(connection.response, "unauthorized")
        connection = Connection(True)
        self.panel.ws_dashboard(self.hass, connection, {"id": 2, "year": 2024})
        self.assertEqual(connection.response["year"], 2024)
        self.hass.data.clear()
        self.panel.ws_dashboard(self.hass, connection, {"id": 3})
        self.assertEqual(connection.response, "not_found")

    async def test_registers_only_one_local_bundle_and_admin_sidebar(self):
        await self.panel.setup(self.hass)
        await self.panel.add_entry(self.hass)
        await self.panel.add_entry(self.hass)
        self.assertEqual(self.commands, [self.panel.ws_dashboard, self.panel.ws_bill])
        self.assertEqual(len(self.paths), 1)
        url, filename, _cache = self.paths[0]
        self.assertEqual(url, self.panel.ASSET_URL)
        self.assertEqual(Path(filename), ROOT / "frontend" / "energy-ledger-panel.js")
        self.assertTrue(Path(filename).is_file())
        view = self.panels["energy-ledger"]
        self.assertTrue(view["require_admin"])
        self.assertEqual(view["sidebar_title"], "Enerji Takip")
        self.panel.remove_entry(self.hass)
        self.assertEqual(len(self.panels), 1)
        self.hass.data["energy_ledger"].clear()
        self.panel.remove_entry(self.hass)
        self.assertEqual(self.panels, {})

    async def test_bill_command_is_admin_only_and_requires_ledger(self):
        await self.panel.setup(self.hass)
        connection = Connection(False)
        await self.panel.ws_bill(self.hass, connection, {"id": 1})
        self.assertEqual(connection.response, "unauthorized")
        self.manager.save_records.assert_not_awaited()
        self.hass.data["energy_ledger"].clear()
        connection = Connection(True)
        await self.panel.ws_bill(self.hass, connection, {"id": 2})
        self.assertEqual(connection.response, "not_found")

    async def test_bill_preview_and_confirm_keep_the_reviewed_record(self):
        await self.panel.setup(self.hass)
        connection = Connection(True)
        bill = {"kind": "gas", "month": "2026-12", "unit": "kWh",
                "consumption": "22,5", "cost": "60"}
        await self.panel.ws_bill(self.hass, connection, {"id": 1, **bill})
        preview = connection.response
        self.assertEqual(preview["bill"], bill | {"consumption": "22.5"})
        self.assertEqual(preview["previous"], bill | {"consumption": "15.00", "cost": "20"})
        self.manager.save_records.assert_not_awaited()

        await self.panel.ws_bill(self.hass, connection, {"id": 2, **bill, "review": preview["review"]})
        self.assertEqual(connection.response, {"saved": True, "year": 2026})
        self.manager.save_records.assert_awaited_once_with(
            [bill], reviewed={("gas", "2026-12"): ("kWh", "15.00", "20", False)}
        )

    async def test_bill_review_rejects_changed_current_record(self):
        await self.panel.setup(self.hass)
        connection = Connection(True)
        bill = {"kind": "gas", "month": "2026-12", "unit": "kWh",
                "consumption": "22", "cost": "60"}
        await self.panel.ws_bill(self.hass, connection, {"id": 1, **bill})
        review = connection.response["review"]
        self.manager.records[-1]["cost"] = "21"
        await self.panel.ws_bill(self.hass, connection, {"id": 2, **bill, "review": review})
        self.assertEqual(connection.response, "record_changed")
        self.manager.save_records.assert_not_awaited()

    async def test_new_bill_preview_has_no_previous_record(self):
        await self.panel.setup(self.hass)
        connection = Connection(True)
        bill = {"kind": "water", "month": "2027-01", "unit": "m³",
                "consumption": "7", "cost": "50"}
        await self.panel.ws_bill(self.hass, connection, {"id": 1, **bill})
        self.assertIsNone(connection.response["previous"])
        self.assertEqual(connection.response["bill"], bill)
        self.manager.save_records.assert_not_awaited()

    async def test_existing_route_is_not_replaced_or_removed(self):
        self.panels["energy-ledger"] = {"other": True}
        await self.panel.setup(self.hass)
        with self.assertLogs("dashboard_test.panel", level="WARNING"):
            await self.panel.add_entry(self.hass)
        self.hass.data["energy_ledger"].clear()
        self.panel.remove_entry(self.hass)
        self.assertEqual(self.panels, {"energy-ledger": {"other": True}})


def tuple_wrap(*items):
    return items
