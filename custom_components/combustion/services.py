"""Home Assistant actions for Combustion probes."""

import voluptuous as vol

from homeassistant.const import ATTR_DEVICE_ID, UnitOfTemperature
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.util.unit_conversion import TemperatureConverter

from .combustion_ble.ble_data.food_safe_data import IntegratedProduct, Serving
from .combustion_ble.ble_data.prediction_mode import PredictionMode
from .combustion_ble.device_manager import DeviceManager
from .combustion_ble.devices.probe import Probe
from .combustion_ble.exceptions import CombustionError
from .combustion_ble.uart.set_prediction import PREDICTION_MODES
from .const import DOMAIN

PREDICTION_MODES_BY_NAME = {mode.name: mode for mode in PREDICTION_MODES}
PROBE_SCHEMA = vol.Schema({vol.Required(ATTR_DEVICE_ID): cv.string})
SET_PREDICTION_SCHEMA = PROBE_SCHEMA.extend(
    {
        vol.Required("mode"): vol.In(PREDICTION_MODES_BY_NAME),
        vol.Optional("temperature"): vol.Coerce(float),
        vol.Optional("unit"): vol.In((UnitOfTemperature.CELSIUS, UnitOfTemperature.FAHRENHEIT)),
    }
)
FOOD_SAFE_PRODUCTS = {
    "POULTRY_INTACT": IntegratedProduct.POULTRY,
    "POULTRY_GROUND": IntegratedProduct.POULTRY_GROUND,
    "MEATS_INTACT": IntegratedProduct.MEATS,
    "MEATS_GROUND": IntegratedProduct.MEATS_GROUND,
    "SEAFOOD_INTACT": IntegratedProduct.SEAFOOD,
    "SEAFOOD_GROUND": IntegratedProduct.SEAFOOD_GROUND,
    "SEAFOOD_STUFFED": IntegratedProduct.SEAFOOD_STUFFED,
    "EGGS_WHOLE": IntegratedProduct.EGGS,
    "EGGS_WHITE": IntegratedProduct.EGG_WHITE,
    "EGGS_YOLK": IntegratedProduct.EGG_YOLK,
    "DAIRY_LOW_FAT": IntegratedProduct.MILK,
    "DAIRY_CREAMS": IntegratedProduct.CREAMS,
    "DAIRY_CUSTARD_ICE_CREAM_EGGNOG": IntegratedProduct.ICE_CREAM_MIX_OR_EGGNOG,
    "OTHER": IntegratedProduct.OTHER,
    # Compatibility with dashboards created before the product keys were standardized.
    "ANY_POULTRY": IntegratedProduct.POULTRY,
    "GROUND_POULTRY": IntegratedProduct.POULTRY_GROUND,
    "GROUND_MEATS": IntegratedProduct.MEATS_GROUND,
    "GROUND_SEAFOOD": IntegratedProduct.SEAFOOD_GROUND,
    "STUFFED_SEAFOOD": IntegratedProduct.SEAFOOD_STUFFED,
}
CONFIGURE_FOOD_SAFE_SCHEMA = PROBE_SCHEMA.extend(
    {
        vol.Required("product"): vol.In(FOOD_SAFE_PRODUCTS),
        vol.Optional("serving", default=Serving.SERVED_IMMEDIATELY.name): vol.In(
            (Serving.SERVED_IMMEDIATELY.name,)
        ),
    }
)


def _get_probe(hass: HomeAssistant, device_id: str) -> tuple[DeviceManager, Probe]:
    bridge = hass.data[DOMAIN].get("mgr")
    manager = bridge.device_manager if bridge is not None else None
    if manager is None:
        raise ServiceValidationError("Set up the Combustion integration first")

    device = dr.async_get(hass).async_get(device_id)
    if device is not None:
        for probe in manager.get_probes():
            if (DOMAIN, probe.serial_number_string) in device.identifiers:
                return manager, probe
    raise ServiceValidationError("Select a Combustion probe that has been discovered")


@callback
def async_register_services(hass: HomeAssistant) -> None:
    """Register the probe actions."""

    async def async_set_prediction(call: ServiceCall) -> None:
        manager, probe = _get_probe(hass, call.data[ATTR_DEVICE_ID])

        mode = PREDICTION_MODES_BY_NAME[call.data["mode"]]
        if "temperature" in call.data:
            temperature = TemperatureConverter.convert(
                call.data["temperature"],
                call.data.get("unit", hass.config.units.temperature_unit),
                UnitOfTemperature.CELSIUS,
            )
        elif mode is PredictionMode.NONE:
            temperature = 0.0
        else:
            raise ServiceValidationError("A target temperature is required for this prediction mode")

        try:
            await manager.set_prediction(probe, mode, temperature)
        except ValueError as err:
            raise ServiceValidationError(str(err)) from err
        except CombustionError as err:
            raise HomeAssistantError(str(err)) from err

    async def async_configure_food_safe(call: ServiceCall) -> None:
        manager, probe = _get_probe(hass, call.data[ATTR_DEVICE_ID])
        try:
            await manager.configure_food_safe(
                probe, FOOD_SAFE_PRODUCTS[call.data["product"]], Serving[call.data["serving"]]
            )
        except ValueError as err:
            raise ServiceValidationError(str(err)) from err
        except CombustionError as err:
            raise HomeAssistantError(str(err)) from err

    async def async_reset_food_safe(call: ServiceCall) -> None:
        manager, probe = _get_probe(hass, call.data[ATTR_DEVICE_ID])
        try:
            await manager.reset_food_safe(probe)
        except CombustionError as err:
            raise HomeAssistantError(str(err)) from err

    async def async_disable_food_safe(call: ServiceCall) -> None:
        manager, probe = _get_probe(hass, call.data[ATTR_DEVICE_ID])
        try:
            await manager.disable_food_safe(probe)
        except CombustionError as err:
            raise HomeAssistantError(str(err)) from err

    hass.services.async_register(
        DOMAIN, "set_prediction", async_set_prediction, schema=SET_PREDICTION_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, "configure_food_safe", async_configure_food_safe, schema=CONFIGURE_FOOD_SAFE_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, "reset_food_safe", async_reset_food_safe, schema=PROBE_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, "disable_food_safe", async_disable_food_safe, schema=PROBE_SCHEMA
    )
