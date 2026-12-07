"""A locally bundled, read-only bill dashboard for HA administrators."""

import logging
from pathlib import Path

import probatio as vol
from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import callback
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .ledger import row_unit

PANEL_PATH = "energy-ledger"
ASSET_URL = "/energy_ledger_assets/0.5.1-home.1/energy-ledger-panel.js"
PANEL_KEY = f"{DOMAIN}_panel_registered"
_LOGGER = logging.getLogger(__name__)


async def setup(hass):
    """Register only a single static JS file; private bills are never static."""
    await hass.http.async_register_static_paths([
        StaticPathConfig(
            ASSET_URL, str(Path(__file__).parent / "frontend" / "energy-ledger-panel.js"),
            False,
        )
    ])
    websocket_api.async_register_command(hass, ws_dashboard)
    hass.data[PANEL_KEY] = False


async def add_entry(hass):
    """Keep ledger/Recorder functionality if a user already owns this route."""
    if hass.data.get(PANEL_KEY):
        return
    if frontend.async_panel_exists(hass, PANEL_PATH):
        _LOGGER.warning("Energy Ledger dashboard not added: /%s is already in use", PANEL_PATH)
        return
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_PATH,
        webcomponent_name="energy-ledger-panel",
        sidebar_title="Enerji Takip" if hass.config.language == "tr" else "Energy Ledger",
        sidebar_icon="mdi:chart-box-outline",
        module_url=ASSET_URL,
        require_admin=True,
    )
    hass.data[PANEL_KEY] = True


@callback
def remove_entry(hass):
    if hass.data.get(PANEL_KEY) and not hass.data.get(DOMAIN):
        frontend.async_remove_panel(hass, PANEL_PATH)
        hass.data[PANEL_KEY] = False


def dashboard_data(manager, now, requested_year=None):
    """Return only active amounts in the selected year (at most 36 bills)."""
    local_now = now.astimezone(manager.tz)
    active = [row for row in manager.records if not row["deleted"]]
    years = sorted({local_now.year, *(int(row["month"][:4]) for row in active)}, reverse=True)
    # A current year with no records should not mask a meaningful historical view.
    year = requested_year if requested_year in years else max(
        (int(row["month"][:4]) for row in active), default=local_now.year
    )
    return {
        "currency": manager.currency,
        "years": years,
        "year": year,
        "current_month": local_now.strftime("%Y-%m"),
        "records": [
            {**{key: row[key] for key in ("kind", "month", "consumption", "cost")},
             "unit": row_unit(row)}
            for row in active if int(row["month"][:4]) == year
        ],
    }


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "energy_ledger/dashboard_v2",
    vol.Optional("year"): vol.All(int, vol.Range(min=1, max=9999)),
})
@callback
def ws_dashboard(hass, connection, msg):
    """Read the configured ledger only; no client-selected entry, I/O or writes."""
    manager = next(iter(hass.data.get(DOMAIN, {}).values()), None)
    if manager is None:
        connection.send_error(msg["id"], "not_found", "Ledger not available")
        return
    connection.send_result(
        msg["id"], dashboard_data(manager, dt_util.utcnow(), msg.get("year"))
    )
