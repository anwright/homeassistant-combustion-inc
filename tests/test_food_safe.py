"""Safe Cook protocol and Home Assistant action tests."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.combustion import async_setup
from custom_components.combustion.combustion_ble.ble_data.advertising_data import AdvertisingData
from custom_components.combustion.combustion_ble.ble_data.food_safe_data import (
    FoodSafeData,
    FoodSafeMode,
    IntegratedProduct,
    Serving,
    SimplifiedProduct,
)
from custom_components.combustion.combustion_ble.ble_data.food_safe_state import FoodSafeState
from custom_components.combustion.combustion_ble.ble_data.hop_count import HopCount
from custom_components.combustion.combustion_ble.ble_data.prediction_mode import PredictionMode
from custom_components.combustion.combustion_ble.ble_data.probe_status import ProbeStatus
from custom_components.combustion.combustion_ble.ble_manager import BleManager
from custom_components.combustion.combustion_ble.device_manager import DeviceManager
from custom_components.combustion.combustion_ble.devices.device import Device
from custom_components.combustion.combustion_ble.devices.meat_net_node import MeatNetNode
from custom_components.combustion.combustion_ble.devices.probe import Probe
from custom_components.combustion.combustion_ble.exceptions import CommandReplyMissingError
from custom_components.combustion.combustion_ble.uart.meatnet.node_uart_message import (
    NodeUARTMessage,
)
from custom_components.combustion.combustion_ble.utilities.crc16ccitt import crc16ccitt
from custom_components.combustion.const import DOMAIN
from custom_components.combustion.sensor import SENSOR_TYPES, CombustionProbeEntity

SERIAL = b"\x78\x56\x34\x12"
SIMPLIFIED_CONFIG = b"\x08\x20" + bytes(8)
# Configuration bytes from the Booster captures in upstream PR #122.
CAPTURED_POULTRY = bytes.fromhex("010084c40fc0129c6904")
CAPTURED_GROUND_MEATS = bytes.fromhex("1100e8840ec012541404")
# Configuration reported by the probe in the user's app capture.
CAPTURED_INTACT_MEATS = bytes.fromhex("090040840ec012541404")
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


@pytest.mark.parametrize(
    ("configuration", "expected_state", "expected_attributes"),
    [
        (bytes(10), "OFF", None),
        (
            bytes.fromhex("0000c605000000000000"),
            "SAFE",
            {"mode": "SIMPLIFIED", "product": "DEFAULT", "threshold_celsius": 73.9},
        ),
        (
            CAPTURED_POULTRY,
            "SAFE",
            {"mode": "INTEGRATED", "product": "POULTRY", "target_log_reduction": 7.0},
        ),
        (
            CAPTURED_GROUND_MEATS,
            "SAFE",
            {"mode": "INTEGRATED", "product": "MEATS_GROUND", "target_log_reduction": 6.5},
        ),
        (
            b"\x19" + CAPTURED_POULTRY[1:],
            "SAFE",
            {"mode": "INTEGRATED", "product": 3},
        ),
    ],
)
async def test_safe_cook_sensor_expires_without_status(
    hass, configuration, expected_state, expected_attributes
):
    """A probe's temperature advertisements cannot keep a Safe Cook report fresh."""
    manager = DeviceManager()
    try:
        advertising = AdvertisingData.from_bleak_data(b"\x01" + SERIAL + bytes(17))
        probe = Probe(advertising, manager)
        manager.devices[probe.unique_identifier] = probe
        sensor = CombustionProbeEntity(hass, probe, {}, SENSOR_TYPES["food_safe"])
        status = ProbeStatus.from_data(BASE_STATUS + configuration + SIMPLIFIED_STATUS)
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
            assert sensor.native_value == expected_state
            if expected_attributes is None:
                assert sensor.extra_state_attributes is None
            else:
                assert sensor.extra_state_attributes["seconds_above_threshold"] == 45
                for key, value in expected_attributes.items():
                    assert sensor.extra_state_attributes[key] == value

            clock.return_value += probe.STATUS_NOTIFICATION_STALE_TIMEOUT + 1
            probe.update_with_advertising(advertising, False, -40, "AA")
            assert not sensor.available
            assert sensor.native_value is None
    finally:
        await manager.async_stop()


def test_cooked_and_chilled_cannot_reuse_a_served_immediately_preset():
    with pytest.raises(ValueError, match="No captured Safe Cook preset"):
        FoodSafeData.encode_integrated_preset(IntegratedProduct.POULTRY, Serving.COOKED_AND_CHILLED)


async def test_safe_cook_capture_logs_payload_changes(caplog):
    logger = "custom_components.combustion.combustion_ble.devices.probe.food_safe"
    manager = DeviceManager()
    try:
        advertising = AdvertisingData.from_bleak_data(b"\x01" + SERIAL + bytes(17))
        probe = Probe(advertising, manager)
        manager.devices[probe.unique_identifier] = probe
        with caplog.at_level("DEBUG", logger=logger):
            for configuration in (CAPTURED_POULTRY, CAPTURED_POULTRY, CAPTURED_GROUND_MEATS):
                report = ProbeStatus.from_data(BASE_STATUS + configuration + bytes(8))
                probe._update_food_safe_report(report)

        assert [record.getMessage() for record in caplog.records if record.name == logger] == [
            "Safe Cook configuration for probe 12345678: 010084c40fc0129c6904",
            "Safe Cook configuration for probe 12345678: 1100e8840ec012541404",
        ]
    finally:
        await manager.async_stop()


@pytest.mark.parametrize("meatnet", [False, True])
@pytest.mark.parametrize(
    ("action", "command", "parameters", "configuration", "success"),
    [
        *[
            (
                "configure_food_safe",
                7,
                {"product": product},
                configuration,
                True,
            )
            for product, configuration in (
                ("POULTRY_INTACT", CAPTURED_POULTRY),
                ("MEATS_INTACT", CAPTURED_INTACT_MEATS),
                ("MEATS_GROUND", CAPTURED_GROUND_MEATS),
                ("POULTRY_GROUND", bytes.fromhex("2100e8c40fc0129c6904")),
                ("SEAFOOD_INTACT", bytes.fromhex("6900e8c410a01319c003")),
                ("SEAFOOD_GROUND", bytes.fromhex("7100e8c410a0132cc103")),
                ("SEAFOOD_STUFFED", bytes.fromhex("8900e8c412a013a4c603")),
                ("EGGS_WHOLE", bytes.fromhex("910084a40cf811dac903")),
                ("EGGS_WHITE", bytes.fromhex("a1005824086011909c03")),
                ("EGGS_YOLK", bytes.fromhex("9900a4c4119012f5e603")),
                ("DAIRY_LOW_FAT", bytes.fromhex("7900e8c40ab013102e03")),
                ("DAIRY_CREAMS", bytes.fromhex("a90020450b8014102e03")),
                ("DAIRY_CUSTARD_ICE_CREAM_EGGNOG", bytes.fromhex("b10056c5115815102e03")),
                ("OTHER", bytes.fromhex("8100e8c412a013a4c603")),
            )
        ],
        (
            "configure_food_safe",
            7,
            {"product": "ANY_POULTRY", "serving": "SERVED_IMMEDIATELY"},
            CAPTURED_POULTRY,
            True,
        ),
        ("disable_food_safe", 7, {}, bytes(10), True),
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
            patch.object(
                BleManager.shared, "write_request", AsyncMock(side_effect=write_request)
            ) as write,
        ):
            data = {"device_id": "probe-id", **parameters}
            if success:
                await hass.services.async_call(DOMAIN, action, data, blocking=True)
            else:
                with pytest.raises(HomeAssistantError, match="rejected"):
                    await hass.services.async_call(DOMAIN, action, data, blocking=True)
            write.assert_awaited_once()
        assert not manager.message_handlers.pending_commands
    finally:
        await manager.async_stop()


@pytest.mark.parametrize(
    ("operation", "args", "command_type", "payload"),
    [
        ("set_prediction", (PredictionMode.TIME_TO_REMOVAL, 55), 5, b"\x26\x06"),
        (
            "configure_food_safe",
            (IntegratedProduct.POULTRY, Serving.SERVED_IMMEDIATELY),
            7,
            CAPTURED_POULTRY,
        ),
        ("reset_food_safe", (), 8, b""),
        ("disable_food_safe", (), 7, bytes(10)),
    ],
)
async def test_pending_command_defers_handoff_and_retries_after_disconnect(
    operation, args, command_type, payload
):
    """A queued handoff cannot interrupt a command. A dropped link allows a retry."""
    manager = DeviceManager()
    try:
        advertising = AdvertisingData.from_bleak_data(b"\x01" + SERIAL + bytes(17))
        probe = Probe(advertising, manager, rssi=-70, identifier="AA")
        node = MeatNetNode(None, manager, True, -40, "BB")
        node.update_networked_probe(probe)
        for device in (probe, node):
            device.connection_state = Device.ConnectionState.CONNECTED
            manager.devices[device.unique_identifier] = device
        manager.enable_meatnet()

        connection_manager = manager.connection_manager
        connection_manager.received_status_for(probe, direct_connection=False)
        assert probe.serial_number in connection_manager.probe_disconnect_tasks
        routes = []

        async def write_request(identifier, client, request):
            routes.append(identifier)
            assert request.data[4] == command_type
            if identifier == "AA":
                assert request.payload == payload
                connection_manager.received_status_for(probe, direct_connection=False)
                assert not connection_manager.probe_disconnect_tasks
                manager.did_disconnect_from("AA")
            else:
                assert identifier == "BB"
                assert request.data[9:] == bytes((len(payload) + 4,)) + SERIAL + payload
                body = (
                    bytes((0x80 | command_type,))
                    + request.request_id.to_bytes(4, "little")
                    + bytes(4)
                    + b"\x01\x00"
                )
                manager.handle_uart_data(identifier, uart_frame(body))

        with (
            patch.object(probe, "disconnect", AsyncMock()) as disconnect,
            patch.object(BleManager.shared, "connect_for_uart", AsyncMock(return_value=object())),
            patch.object(BleManager.shared, "write_request", AsyncMock(side_effect=write_request)),
        ):
            await getattr(manager, operation)(probe, *args)
            disconnect.assert_not_awaited()

        assert routes == ["AA", "BB"]
        assert not manager.message_handlers.pending_commands
        assert not manager.is_probe_command_in_progress(probe)
    finally:
        await manager.async_stop()


@pytest.mark.parametrize("reply_on_retry", [True, False])
async def test_missing_command_reply_retries_once(reply_on_retry):
    """A timeout on a direct link opens a fresh connection for one retry."""
    manager = DeviceManager()
    try:
        manager.COMMAND_RESPONSE_TIMEOUT = 0
        advertising = AdvertisingData.from_bleak_data(b"\x01" + SERIAL + bytes(17))
        probe = Probe(advertising, manager, identifier="AA")
        manager.devices[probe.unique_identifier] = probe
        clients = [object(), object()]
        attempts = []

        async def write_request(identifier, client, request):
            assert request.data[4:] == b"\x08\x00"
            attempts.append(client)
            if len(attempts) == 2 and reply_on_retry:
                manager.handle_uart_data(identifier, uart_frame(b"\x08\x01\x00"))

        with (
            patch.object(
                BleManager.shared, "connect_for_uart", AsyncMock(side_effect=clients)
            ),
            patch.object(BleManager.shared, "write_request", AsyncMock(side_effect=write_request)),
            patch.object(BleManager.shared, "reset_uart_connection", AsyncMock()) as reset,
        ):
            if reply_on_retry:
                await manager.reset_food_safe(probe)
                reset.assert_awaited_once_with("AA", clients[0])
            else:
                with pytest.raises(CommandReplyMissingError, match="Timed out"):
                    await manager.reset_food_safe(probe)
                assert reset.await_count == 2

        assert attempts == clients
        assert not manager.message_handlers.pending_commands
        assert not manager.is_probe_command_in_progress(probe)
    finally:
        await manager.async_stop()
