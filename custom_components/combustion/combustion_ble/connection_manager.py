import asyncio
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Optional

from .ble_manager import BleManager
from .devices.device import Device
from .logger import LOGGER
from .utilities.asyncio_utils import ensure_future

if TYPE_CHECKING:
    from .device_manager import DeviceManager
    from .devices.meat_net_node import MeatNetNode
    from .devices.probe import Probe


class ConnectionManager:
    def __init__(self, device_manager: "DeviceManager"):
        self.meat_net_enabled = False
        self.dfu_mode_enabled = False
        self.connection_timers: dict[str, asyncio.Task] = {}
        self.last_status_update: dict[str, datetime] = {}
        self.PROBE_STATUS_STALE_TIMEOUT = 10.0
        self.STALE_CONNECTION_TIMEOUT_SECONDS = 30.0
        self._probe_connected_at: dict[str, datetime] = {}
        self.probe_disconnect_tasks: dict[int, asyncio.Task] = {}
        # Cooldown windows to avoid hammering the BLE stack on repeated failures.
        self._probe_connect_backoff_until: dict[str, datetime] = {}
        self._node_connect_backoff_until: dict[str, datetime] = {}
        self.CONNECT_FAILURE_BACKOFF_SECONDS = 5.0
        self.device_manager = device_manager

    def _in_backoff(self, backoff_map: dict[str, datetime], key: str) -> bool:
        until = backoff_map.get(key)
        return bool(until and datetime.now() < until)

    def note_connect_failed(self, device: Device) -> None:
        until = datetime.now() + timedelta(seconds=self.CONNECT_FAILURE_BACKOFF_SECONDS)

        if hasattr(device, "serial_number_string"):
            serial = getattr(device, "serial_number_string")
            if isinstance(serial, str):
                self._probe_connect_backoff_until[serial] = until
                LOGGER.debug(
                    "Backoff probe connect (%s) for %ss",
                    serial,
                    self.CONNECT_FAILURE_BACKOFF_SECONDS,
                )
                return

        # Fallback: use BLE identifier / unique identifier for nodes
        key = device.ble_identifier or device.unique_identifier
        self._node_connect_backoff_until[key] = until
        LOGGER.debug(
            "Backoff node connect (%s) for %ss",
            key,
            self.CONNECT_FAILURE_BACKOFF_SECONDS,
        )

    def note_connect_succeeded(self, device: Device) -> None:
        if hasattr(device, "serial_number_string"):
            serial = getattr(device, "serial_number_string")
            if isinstance(serial, str):
                self._probe_connected_at[serial] = datetime.now()
                self._probe_connect_backoff_until.pop(serial, None)
                return

        key = device.ble_identifier or device.unique_identifier
        if key in self._node_connect_backoff_until:
            del self._node_connect_backoff_until[key]

    def received_probe_advertising(self, probe: Optional["Probe"]):
        if probe is None or not probe.is_connectable:
            return

        serial = probe.serial_number_string
        if probe.connection_state == Device.ConnectionState.CONNECTED and not self.dfu_mode_enabled:
            last_activity = max(
                self._probe_connected_at.get(serial, datetime.min),
                self.last_status_update.get(serial, datetime.min),
            )
            if (
                last_activity != datetime.min
                and (datetime.now() - last_activity).total_seconds()
                > self.STALE_CONNECTION_TIMEOUT_SECONDS
            ):
                self._schedule_probe_disconnect(probe, "after stale status notifications")
            return

        # Avoid repeated connect storms if the probe (or the host) is currently refusing connects.
        if self._in_backoff(self._probe_connect_backoff_until, serial):
            return

        probe_status_stale = True

        if probe.serial_number_string in self.last_status_update:
            last_update_time = self.last_status_update[probe.serial_number_string]
            probe_status_stale = (
                datetime.now() - last_update_time
            ).total_seconds() > self.PROBE_STATUS_STALE_TIMEOUT

        if self.dfu_mode_enabled:
            ensure_future(probe.connect(), "probe.connect[dfu]")
        elif (
            self.meat_net_enabled
            and probe_status_stale
            and probe.connection_state not in (
                Device.ConnectionState.CONNECTED,
                Device.ConnectionState.CONNECTING,
            )
            and probe.serial_number_string not in self.connection_timers
        ):
            self.connection_timers[probe.serial_number_string] = asyncio.create_task(
                self.connect_probe_after_delay(probe)
            )

    def _schedule_probe_disconnect(self, probe: "Probe", reason: str) -> None:
        serial = probe.serial_number
        if (
            serial not in self.probe_disconnect_tasks
            and not self.device_manager.is_probe_command_in_progress(probe)
        ):
            self.probe_disconnect_tasks[serial] = asyncio.create_task(
                self._disconnect_probe(probe, reason)
            )

    async def _disconnect_probe(self, probe: "Probe", reason: str) -> None:
        """Release the direct link when a probe command isn't using it."""
        # A command may have started since this task was queued.
        if self.device_manager.is_probe_command_in_progress(probe):
            self.probe_disconnect_tasks.pop(probe.serial_number, None)
            return

        serial = probe.serial_number_string
        identifier = probe.ble_identifier
        try:
            LOGGER.debug("Disconnecting probe %s %s", serial, reason)
            await probe.disconnect()
            if identifier and probe.connection_state == Device.ConnectionState.CONNECTED:
                if BleManager.shared.get_connected_peripheral(identifier) is None:
                    self.device_manager.did_disconnect_from(identifier)
        except Exception:
            LOGGER.exception("Failed to release probe connection for %s", serial)
        finally:
            # Give a failed disconnect time to settle before trying again.
            self._probe_connected_at[serial] = datetime.now()
            self.probe_disconnect_tasks.pop(probe.serial_number, None)

    def clear_handlers_for_probe(self, probe: "Probe", msg: str = "None"):
        """Clear all handlers for the given probe."""
        if probe.serial_number_string in self.connection_timers:
            self.connection_timers[probe.serial_number_string].cancel(msg)
            del self.connection_timers[probe.serial_number_string]

    async def connect_probe_after_delay(self, probe: "Probe"):
        try:
            await asyncio.sleep(3)
            updated_probe = self.get_probe_with_serial(probe.serial_number_string)
            if updated_probe:
                await updated_probe.connect()
        finally:
            self.connection_timers.pop(probe.serial_number_string, None)

    def received_probe_advertising_from_node(self, probe: Optional["Probe"], node: "MeatNetNode"):
        if self.meat_net_enabled and node.is_connectable and node.connection_state not in (
            Device.ConnectionState.CONNECTED,
            Device.ConnectionState.CONNECTING,
        ):
            node_key = node.ble_identifier or node.unique_identifier
            if self._in_backoff(self._node_connect_backoff_until, node_key):
                return
            ensure_future(node.connect(), "probe.connect[meatnet]")

    def received_status_for(self, probe: "Probe", direct_connection: bool):
        self.last_status_update[probe.serial_number_string] = datetime.now()

        if not direct_connection and self.meat_net_enabled and not self.dfu_mode_enabled:
            updated_probe = self.get_probe_with_serial(probe.serial_number_string)
            node = self.device_manager._get_best_node_for_probe(probe.serial_number)
            if (
                updated_probe
                and updated_probe.connection_state == Device.ConnectionState.CONNECTED
                and node is not None
                and node.rssi > updated_probe.rssi
            ):
                self._schedule_probe_disconnect(updated_probe, "to use the stronger MeatNet route")

    def get_probe_with_serial(self, serial: str) -> Optional["Probe"]:
        probes = self.device_manager.get_probes()
        return next((probe for probe in probes if probe.serial_number_string == serial), None)
