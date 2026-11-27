# Combustion Inc Integration for Home Assistant

This integration sets up a single [Combustion Inc.](https://combustion.inc) entry. It creates a device for each detected probe or MeatNet node, including Gauges. Probes have temperature, prediction, and Safe Cook sensors. Gauges have additional temperature and alarm sensors.

Sensors become unavailable when no Bluetooth advertisement or status update has been received for 60 seconds. Home Assistant's Bluetooth integration provides the scan data.

The integration uses the local Bluetooth MeatNet as needed. It prefers a direct probe connection unless a connected MeatNet repeater offers a stronger signal.

## Installation

Copy `custom_components/combustion` into your Home Assistant `custom_components` directory, restart Home Assistant, and add **Combustion Inc** under Devices & Services. Bluetooth discovery can also prompt you to add it.

### Dev Container (VS Code) with Bluetooth (Windows / WSL / Docker Desktop)

To access a host Bluetooth adapter from inside the devcontainer you need BlueZ and access to the host D-Bus system bus.

The provided `.devcontainer/devcontainer.json` now:
* Installs `bluez`, `dbus`, and `bluetooth` packages.
* Adds Linux capabilities (NET_ADMIN / NET_RAW, etc.) and USB device passthrough.
* Binds the host D-Bus socket at `/var/run/dbus` so BlueZ inside the container talks to the host bluetoothd.

Notes / Troubleshooting:
1. Windows + Docker Desktop: Enable experimental Bluetooth device sharing (currently requires Docker Desktop >= 4.27) OR use WSL and run VS Code "Dev Containers" against the WSL distro where the adapter is visible.
2. If `bluetoothd` is not running on the host, the container will not be able to interact with BLE. On most Linux hosts: `sudo systemctl status bluetooth`.
3. Verify inside the container: `bluetoothctl list` should show at least one controller. Then `bluetoothctl scan on` to see advertisements.
4. If the D-Bus mount is missing you'll see errors like `org.bluez.Error.NotReady`. Rebuild the container after ensuring the host path `/var/run/dbus/system_bus_socket` exists.
5. For USB BLE dongles ensure they are passed through: On Linux this usually works via `--device=/dev/bus/usb`; on Windows you may need to enable USB device sharing in Docker Desktop settings.

Security: The devcontainer grants additional capabilities. If you don't need BLE, you can comment out the `runArgs` and `mounts` entries to reduce privileges.

## Set a probe prediction

In **Developer Tools → Actions**, select **Combustion Inc: Set prediction** and choose a probe. Use `TIME_TO_REMOVAL` or `REMOVAL_AND_RESTING` with a target temperature, or `NONE` to clear the prediction. Omit `unit` to use the Home Assistant system temperature unit. The probe needs an active Bluetooth route, either directly or through a MeatNet node.

```yaml
action: combustion.set_prediction
data:
  device_id: YOUR_PROBE_DEVICE_ID
  mode: TIME_TO_REMOVAL
  temperature: 131
  unit: "°F"
```

## Safe Cook

In **Developer Tools → Actions**, use **Combustion Inc: Configure Safe Cook** to set an Integrated program. It offers Poultry (`ANY_POULTRY`) and Ground Meats (`GROUND_MEATS`), both with `SERVED_IMMEDIATELY`, using [presets captured from the Combustion app](https://github.com/legrego/homeassistant-combustion/pull/122). Use the Combustion app to set other programs. **Reset Safe Cook** clears progress and keeps the program. The probe can report `SAFE` again immediately if it still meets the program's conditions.

```yaml
action: combustion.configure_food_safe
data:
  device_id: YOUR_PROBE_DEVICE_ID
  product: ANY_POULTRY
  serving: SERVED_IMMEDIATELY
```

Both actions require an active Bluetooth route, either directly or through MeatNet. The **Safe Cook** sensor reads both Simplified and Integrated reports. It shows `OFF` when the probe reports the all-zero configuration, or `NOT_SAFE`, `SAFE`, or `SAFETY_IMPOSSIBLE` for an active program. For Integrated programs its attributes also include the target log reduction. The sensor is unavailable without a fresh report.

### Capture additional Safe Cook presets

With the probe awake and its Safe Cook sensor available, run this action in **Developer Tools → Actions** in YAML mode.

```yaml
action: logger.set_level
data:
  custom_components.combustion.combustion_ble.devices.probe.food_safe: debug
```

Choose a food and serving option in the Combustion app and apply it to the probe. Search **Settings → System → Logs** for `Safe Cook configuration for probe`. Copy the 20 hex characters at the end of the line and record the food and serving labels from the app. The logger writes a line on the first report and whenever the 10 configuration bytes change. To log the same preset again, apply a different preset first. Set the logger back to `warning` when finished.

## Credits
This integration uses a bundled copy of the excellent Python library [combustion_ble](https://github.com/legrego/combustion_ble).
