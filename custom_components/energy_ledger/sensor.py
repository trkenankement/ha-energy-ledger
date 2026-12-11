"""Summary entities. Historical statistics are owned by the external source."""
from decimal import Decimal

from homeassistant.components.sensor import SensorEntity, SensorDeviceClass
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import DOMAIN, SIGNAL_UPDATED
from .ledger import GAS_ENERGY_METRIC, GAS_ENERGY_UNIT, KINDS, row_unit


async def async_setup_entry(hass, entry, async_add_entities):
    manager = entry.runtime_data
    entities = [BillSensor(manager, kind, metric)
                for kind in KINDS for metric in ("consumption", "cost")]
    entities.append(BillSensor(manager, "gas", GAS_ENERGY_METRIC))
    async_add_entities(entities)


class BillSensor(SensorEntity):
    _attr_should_poll = False
    _attr_has_entity_name = True

    def __init__(self, manager, kind, metric):
        self.manager, self.kind, self.metric = manager, kind, metric
        # Unchanged unique IDs keep existing entity IDs and their history.
        self._attr_unique_id = f"{DOMAIN}_{kind}_{metric}"
        self._attr_translation_key = f"{kind}_{metric}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, manager.entry.entry_id)}, entry_type=DeviceEntryType.SERVICE,
            translation_key="ledger")
        if metric == "cost":
            self._attr_native_unit_of_measurement = manager.currency
            self._attr_device_class = SensorDeviceClass.MONETARY
            self._attr_suggested_display_precision = 2
        elif metric == GAS_ENERGY_METRIC:
            self._attr_native_unit_of_measurement = GAS_ENERGY_UNIT
            self._attr_device_class = SensorDeviceClass.ENERGY
            self._attr_suggested_display_precision = 1
        else:
            # Excel imports keep six decimals; the UI shows one by default.
            self._attr_suggested_display_precision = 1
            self._attr_native_unit_of_measurement = KINDS[kind]
            self._attr_device_class = {
                "electricity": SensorDeviceClass.ENERGY,
                "gas": SensorDeviceClass.GAS,
                "water": SensorDeviceClass.WATER,
            }[kind]
        # No state_class: do not create a second live statistics stream.

    def _rows(self):
        return [r for r in self.manager.records if r["kind"] == self.kind and not r["deleted"]
                and (self.metric == "cost" or
                     row_unit(r) == self._attr_native_unit_of_measurement)]

    @property
    def native_value(self):
        column = "cost" if self.metric == "cost" else "consumption"
        return sum((Decimal(r[column]) for r in self._rows()), Decimal(0))

    @property
    def extra_state_attributes(self):
        active = self._rows()
        return {"statistic_id": f"{DOMAIN}:{self.kind}_{self.metric}",
                "accounting_method": "monthly_bill_at_month_start_not_daily_measurement",
                "bill_count": len(active),
                "latest_month": active[-1]["month"] if active else None}

    async def async_added_to_hass(self):
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL_UPDATED,
                                                     self.async_write_ha_state))
