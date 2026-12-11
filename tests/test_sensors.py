"""Summary sensors with synthetic HA stubs: names, devices and stable IDs."""
import json
import sys
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

COMPONENT = Path(__file__).resolve().parents[1] / "custom_components/energy_ledger"


class SensorEntity:
    def async_on_remove(self, _remove):
        pass


class DeviceInfo(dict):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)


class SensorTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        package = ModuleType("sensor_test")
        package.__path__ = [str(COMPONENT)]
        device_class = SimpleNamespace(MONETARY="monetary", ENERGY="energy", GAS="gas", WATER="water")
        mocks = {
            "sensor_test": package,
            "homeassistant.components.sensor": SimpleNamespace(SensorEntity=SensorEntity,
                                                                SensorDeviceClass=device_class),
            "homeassistant.helpers.device_registry": SimpleNamespace(
                DeviceInfo=DeviceInfo, DeviceEntryType=SimpleNamespace(SERVICE="service")),
            "homeassistant.helpers.dispatcher": SimpleNamespace(async_dispatcher_connect=lambda *_: None),
        }
        with patch.dict(sys.modules, mocks):
            spec = spec_from_file_location("sensor_test.sensor", COMPONENT / "sensor.py")
            module = module_from_spec(spec)
            spec.loader.exec_module(module)
        records = [
            {"kind": "gas", "month": "2026-01", "unit": "m³", "consumption": "12.5", "cost": "240", "deleted": False},
            {"kind": "gas", "month": "2026-02", "unit": "kWh", "consumption": "130", "cost": "260.5", "deleted": False},
            {"kind": "water", "month": "2026-01", "unit": "m³", "consumption": "6", "cost": "90", "deleted": True},
        ]
        self.manager = SimpleNamespace(currency="TRY", records=records, entry=SimpleNamespace(entry_id="abc"))
        entry = SimpleNamespace(entry_id="abc", runtime_data=self.manager)
        self.entities = []
        await module.async_setup_entry(None, entry, self.entities.extend)

    def test_unique_ids_are_unchanged_and_names_are_translated(self):
        self.assertEqual({entity._attr_unique_id for entity in self.entities},
                         {f"energy_ledger_{kind}_{metric}" for kind in ("electricity", "gas", "water")
                          for metric in ("consumption", "cost")} | {"energy_ledger_gas_consumption_kwh"})
        keys = {entity._attr_translation_key for entity in self.entities}
        for path in (COMPONENT / "strings.json", *(COMPONENT / "translations").glob("*.json")):
            strings = json.loads(path.read_text(encoding="utf-8"))
            with self.subTest(path=path.name):
                self.assertEqual(set(strings["entity"]["sensor"]), keys)
                self.assertTrue(strings["device"]["ledger"]["name"])
        for entity in self.entities:
            self.assertTrue(entity._attr_has_entity_name)
            self.assertFalse(hasattr(entity, "_attr_name"))
            self.assertFalse(hasattr(entity, "_attr_state_class"))

    def test_one_service_device_and_cost_precision(self):
        devices = {json.dumps(entity._attr_device_info, sort_keys=True, default=sorted)
                   for entity in self.entities}
        self.assertEqual(len(devices), 1)
        info = self.entities[0]._attr_device_info
        self.assertEqual((info["identifiers"], info["entry_type"], info["translation_key"]),
                         ({("energy_ledger", "abc")}, "service", "ledger"))
        for entity in self.entities:
            precision = getattr(entity, "_attr_suggested_display_precision", None)
            self.assertEqual(precision, 2 if entity.metric == "cost" else None)

    def test_values_follow_active_bills_per_unit(self):
        values = {entity._attr_translation_key: entity.native_value for entity in self.entities}
        self.assertEqual(str(values["gas_consumption"]), "12.5")
        self.assertEqual(str(values["gas_consumption_kwh"]), "130")
        self.assertEqual(str(values["gas_cost"]), "500.5")
        self.assertEqual(str(values["water_cost"]), "0")
