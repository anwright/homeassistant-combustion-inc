"""Safe Cook protocol and Home Assistant action tests."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.combustion import async_setup
from custom_components.combustion.combustion_ble.ble_data.advertising_data import AdvertisingData
from custom_components.combustion.combustion_ble.ble_data.food_safe_data import (
    FoodSafeMode,
    Serving,
    SimplifiedProduct,
)
from custom_components.combustion.combustion_ble.ble_data.food_safe_state import FoodSafeState
from custom_components.combustion.combustion_ble.ble_data.hop_count import HopCount
from custom_components.combustion.combustion_ble.ble_data.probe_status import ProbeStatus
from custom_components.combustion.combustion_ble.ble_manager import BleManager
from custom_components.combustion.combustion_ble.device_manager import DeviceManager
from custom_components.combustion.combustion_ble.devices.device import Device
from custom_components.combustion.combustion_ble.devices.meat_net_node import MeatNetNode
from custom_components.combustion.combustion_ble.devices.probe import Probe
from custom_components.combustion.combustion_ble.uart.meatnet.node_uart_message import (
    NodeUARTMessage,
)
from custom_components.combustion.combustion_ble.utilities.crc16ccitt import crc16ccitt
from custom_components.combustion.const import DOMAIN
from custom_components.combustion.sensor import SENSOR_TYPES, CombustionProbeEntity

SERIAL = b"\x78\x56\x34\x12"
SIMPLIFIED_CONFIG = b"\x08\x20" + bytes(8)
# Safe, zero log reduction, 45 seconds above threshold, sequence 0x01020304.
SIMPLIFIED_STATUS = bytes.fromhex("01 68 01 20 18 10 08 00")
BASE_STATUS = bytes(30)


def uart_frame(body: bytes) -> bytes:
    return b"\xca\xfe" + crc16ccitt(body).to_bytes(2, "little") + body


def test_direct_food_safe_status():
    status = ProbeStatus.from_data(BASE_STATUS + SIMPLIFIED_CONFIG + SIMPLIFIED_STATUS)

    assert status.food_safe_data.food_safe_mode is FoodSafeMode.SIMPLIFIED
    assert status.food_safe_data.product is SimplifiedProduct.ANY_POULTRY
    assert status.food_safe_data.serving is Serving.COOKED_AND_CHILLED
    assert status.food_safe_status.state is FoodSafeState.SAFE
    assert status.food_safe_status.seconds_above_threshold == 45
    assert status.food_safe_status.log_sequence_number == 0x01020304


@pytest.mark.parametrize("extended", [False, True])
def test_meatnet_hop_offset_and_optional_food_safe_fields(extended):
    payload = SERIAL + BASE_STATUS
    if extended:
        payload += SIMPLIFIED_CONFIG + SIMPLIFIED_STATUS
    payload += b"\x02"  # Third hop. The first byte of the configuration differs.
    request_body = b"\x45" + bytes(4) + bytes((len(payload),)) + payload
    [message] = NodeUARTMessage.from_data(uart_frame(request_body))

    assert message.serial_number == 0x12345678
    assert message.hop_count is HopCount.HOP3
    if extended:
        assert message.probe_status.food_safe_status.state is FoodSafeState.SAFE
    else:
        assert message.probe_status.food_safe_data is None
        assert message.probe_status.food_safe_status is None


async def test_safe_cook_sensor_expires_without_status(hass):
    """A probe's temperature advertisements cannot keep a Safe Cook report fresh."""
    manager = DeviceManager()
    try:
        advertising = AdvertisingData.from_bleak_data(b"\x01" + SERIAL + bytes(17))
        probe = Probe(advertising, manager)
        manager.devices[probe.unique_identifier] = probe
        sensor = CombustionProbeEntity(hass, probe, {}, SENSOR_TYPES["food_safe"])
        status = ProbeStatus.from_data(BASE_STATUS + SIMPLIFIED_CONFIG + SIMPLIFIED_STATUS)
        with (
            patch(
                "custom_components.combustion.combustion_ble.devices.probe.ensure_future",
                side_effect=lambda coroutine, **_: coroutine.close(),
            ),
            patch(
                "custom_components.combustion.combustion_ble.devices.probe.monotonic",
                return_value=100.0,
            ) as clock,
        ):
            probe._update_probe_status(status)
            assert sensor.available
            assert sensor.native_value == "SAFE"
            assert sensor.extra_state_attributes["seconds_above_threshold"] == 45

            clock.return_value += probe.STATUS_NOTIFICATION_STALE_TIMEOUT + 1
            probe.update_with_advertising(advertising, False, -40, "AA")
            assert not sensor.available
            assert sensor.native_value is None
    finally:
        await manager.async_stop()


@pytest.mark.parametrize("meatnet", [False, True])
@pytest.mark.parametrize(
    ("action", "command", "parameters", "configuration", "success"),
    [
        (
            "configure_food_safe",
            7,
            {"product": "ANY_POULTRY", "serving": "COOKED_AND_CHILLED"},
            SIMPLIFIED_CONFIG,
            True,
        ),
        ("reset_food_safe", 8, {}, b"", True),
        ("reset_food_safe", 8, {}, b"", False),
    ],
)
async def test_food_safe_action(
    hass, meatnet, action, command, parameters, configuration, success
):
    """Run the HA action through the protocol, including crossed and rejected replies."""
    await async_setup(hass, {})
    manager = DeviceManager()
    try:
        hass.data[DOMAIN]["mgr"] = SimpleNamespace(device_manager=manager)
        advertising = AdvertisingData.from_bleak_data(b"\x01" + SERIAL + bytes(17))
        probe = Probe(advertising, manager, identifier=None if meatnet else "AA")
        manager.devices[probe.unique_identifier] = probe
        if meatnet:
            node = MeatNetNode(None, manager, True, -40, "AA")
            node.update_networked_probe(probe)
            node.connection_state = Device.ConnectionState.CONNECTED
            manager.devices[node.unique_identifier] = node
            manager.enable_meatnet()

        client = object()
        registry = Mock()
        registry.async_get.return_value = SimpleNamespace(identifiers={(DOMAIN, "12345678")})

        async def write_request(identifier, connected_client, request):
            assert identifier == "AA"
            assert connected_client is client
            assert request.data[4] == command
            if meatnet:
                assert request.data[9:] == bytes((len(configuration) + 4,)) + SERIAL + configuration
                reply_header = request.request_id.to_bytes(4, "little") + bytes(4)
            else:
                assert request.data[5:] == bytes((len(configuration),)) + configuration
                reply_header = b""
            response_flag = 0x80 if meatnet else 0
            other_command = 8 if command == 7 else 7
            for response_type, accepted in ((other_command, not success), (command, success)):
                body = bytes((response_flag | response_type,)) + reply_header + bytes((accepted, 0))
                manager.handle_uart_data(identifier, uart_frame(body))

        with (
            patch("custom_components.combustion.services.dr.async_get", return_value=registry),
            patch.object(BleManager.shared, "connect_for_uart", AsyncMock(return_value=client)),
            patch.object(BleManager.shared, "write_request", AsyncMock(side_effect=write_request)),
        ):
            data = {"device_id": "probe-id", **parameters}
            if success:
                await hass.services.async_call(DOMAIN, action, data, blocking=True)
            else:
                with pytest.raises(HomeAssistantError, match="rejected"):
                    await hass.services.async_call(DOMAIN, action, data, blocking=True)
        assert not manager.message_handlers.pending_commands
    finally:
        await manager.async_stop()
