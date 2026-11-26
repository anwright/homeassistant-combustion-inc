"""Test the prediction action and its UART requests."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest

from custom_components.combustion import async_setup
from custom_components.combustion.combustion_ble.ble_data.prediction_mode import (
    PredictionMode,
)
from custom_components.combustion.combustion_ble.ble_manager import BleManager
from custom_components.combustion.combustion_ble.device_manager import DeviceManager
from custom_components.combustion.combustion_ble.devices.device import Device
from custom_components.combustion.combustion_ble.devices.meat_net_node import MeatNetNode
from custom_components.combustion.combustion_ble.uart import SetPredictionRequest
from custom_components.combustion.combustion_ble.utilities.crc16ccitt import crc16ccitt
from custom_components.combustion.const import DOMAIN


@pytest.mark.parametrize(
    ("mode", "celsius", "payload"),
    [
        (PredictionMode.NONE, 0, b"\x00\x00"),
        (PredictionMode.TIME_TO_REMOVAL, 55.3, b"\x29\x06"),
        (PredictionMode.REMOVAL_AND_RESTING, 102.3, b"\xff\x0b"),
    ],
)
def test_direct_prediction_payload(mode, celsius, payload):
    """Encode the documented message type, length, and packed fields."""
    assert SetPredictionRequest(celsius, mode).data[4:] == b"\x05\x02" + payload


async def test_meatnet_prediction_matches_the_request_id():
    """A reply for a different request on the same node cannot finish the action."""
    manager = DeviceManager()
    try:
        probe = SimpleNamespace(serial_number=0x12345678, ble_identifier=None)
        node = MeatNetNode(None, manager, True, -40, "AA")
        node.update_networked_probe(probe)
        node.connection_state = Device.ConnectionState.CONNECTED
        manager.devices[node.unique_identifier] = node
        manager.enable_meatnet()
        client = object()

        async def write_request(identifier, connected_client, request):
            assert identifier == "AA"
            assert connected_client is client
            assert request.data[9:] == b"\x06\x78\x56\x34\x12\x26\x0a"
            for request_id, success in (
                (request.request_id ^ 1, False),
                (request.request_id, True),
            ):
                body = b"\x85" + request_id.to_bytes(4, "little") + bytes(4)
                body += bytes((success, 0))
                crc = crc16ccitt(body).to_bytes(2, "little")
                manager.handle_uart_data(identifier, b"\xca\xfe" + crc + body)

        with (
            patch.object(BleManager.shared, "connect_for_uart", AsyncMock(return_value=client)),
            patch.object(BleManager.shared, "write_request", AsyncMock(side_effect=write_request)),
        ):
            await manager.set_prediction(probe, PredictionMode.REMOVAL_AND_RESTING, 55)
    finally:
        await manager.async_stop()


@pytest.mark.parametrize(
    ("data", "mode", "celsius"),
    [
        (
            {"mode": "TIME_TO_REMOVAL", "temperature": 131, "unit": "°F"},
            PredictionMode.TIME_TO_REMOVAL,
            55,
        ),
        ({"mode": "NONE"}, PredictionMode.NONE, 0),
    ],
)
async def test_prediction_action_converts_temperature_and_clears(hass, data, mode, celsius):
    """Home Assistant resolves a probe and passes its requested mode and Celsius set point."""
    await async_setup(hass, {})
    probe = SimpleNamespace(serial_number_string="12345678")
    manager = SimpleNamespace(get_probes=lambda: [probe], set_prediction=AsyncMock())
    hass.data[DOMAIN]["mgr"] = SimpleNamespace(device_manager=manager)
    registry = Mock()
    registry.async_get.return_value = SimpleNamespace(identifiers={(DOMAIN, "12345678")})
    with patch("custom_components.combustion.services.dr.async_get", return_value=registry):
        await hass.services.async_call(
            DOMAIN, "set_prediction", {"device_id": "probe-id", **data}, blocking=True
        )

    manager.set_prediction.assert_awaited_once_with(probe, mode, celsius)
