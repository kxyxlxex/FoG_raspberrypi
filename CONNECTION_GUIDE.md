# How to Connect to a Real WiT IMU Device

This guide explains how to connect to your actual WiT Motion BWT901BLE5.0 IMU device.

## Prerequisites

1. **Power on your WiT IMU device** - Make sure it's charged/powered
2. **Enable Bluetooth** on your Raspberry Pi:
   ```bash
   sudo systemctl status bluetooth  # Check if running
   sudo systemctl start bluetooth   # Start if not running
   ```
3. **Ensure device is in range** - Typically within 10 meters

## Connection Methods

### Method 1: Auto-Scan and Connect (Recommended)

1. Start the web server:
   ```bash
   ./run.sh
   # or
   source venv/bin/activate
   python3 app.py
   ```

2. Open your browser to `http://localhost:8080` (or your Pi's IP address)

3. Click **"Scan & Connect"** button
   - The system will scan for BLE devices for 15 seconds
   - It will automatically detect devices with "WT", "BWT901", or "WIT" in the name
   - If found, it will automatically connect

### Method 2: Manual Device Selection

If auto-detection doesn't work:

1. Click **"Show Devices"** button to see all discovered BLE devices
2. The device list will show:
   - Device name (if available)
   - MAC address
   - Signal strength (RSSI)
3. Click on your WiT IMU device from the list
4. The system will connect to the selected device

### Method 3: Connect by MAC Address

If you know your device's MAC address:

1. You can modify the code to connect directly, or
2. Use the "Show Devices" feature to find the address first

## Finding Your Device's MAC Address

If you need to find your device's MAC address manually:

```bash
# On Raspberry Pi, scan for BLE devices
sudo hcitool lescan

# Or use bluetoothctl
bluetoothctl
scan on
# Wait for devices to appear, then:
devices
```

Look for a device with a name containing "WT" or "BWT901".

## Troubleshooting Connection Issues

### Device Not Found During Scan

**Possible causes:**
- Device is not powered on
- Device is out of range (move closer)
- Device is already connected to another device/app
- Bluetooth is disabled on Raspberry Pi

**Solutions:**
1. Power cycle the WiT IMU device
2. Move the device closer to the Raspberry Pi
3. Disconnect from other devices/apps
4. Restart Bluetooth service:
   ```bash
   sudo systemctl restart bluetooth
   ```

### Connection Fails After Detection

**Possible causes:**
- Device is already connected elsewhere
- Bluetooth permissions issue
- Device firmware issue

**Solutions:**
1. Disconnect from other devices first
2. Try running with sudo (if permissions issue):
   ```bash
   sudo -E ./run.sh
   ```
3. Power cycle the device
4. Check device firmware - ensure it's compatible with BWT901BLE5.0 protocol

### No Data Received After Connection

**Possible causes:**
- Device not sending data
- Wrong service/characteristic UUIDs
- Device needs calibration

**Solutions:**
1. Check terminal output for error messages
2. Verify device is the correct model (BWT901BLE5.0)
3. Try disconnecting and reconnecting
4. Check if device needs initialization/calibration

## Expected Device Names

WiT IMU devices typically advertise with names like:
- `WT901BLE5.0`
- `BWT901BLE5.0`
- `WT901`
- `WIT-XXXX` (where XXXX is a number)

If your device has a different name, you can still connect manually using Method 2.

## Connection Status Indicators

The web interface shows connection status:
- **Red dot**: Error or disconnected
- **Orange dot**: Scanning or connecting
- **Green dot**: Connected and receiving data

## Verifying Connection

Once connected, you should see:
1. Status indicator turns green
2. Data values start updating in real-time
3. Charts begin plotting data
4. No error messages in the browser console

## Next Steps

After successful connection:
- Data will stream automatically
- All sensor data (accelerometer, gyroscope, angles, magnetic field, quaternion) will update in real-time
- You can disconnect using the "Disconnect" button when done

## Technical Details

The system uses:
- **Service UUID**: `0000ffe5-0000-1000-8000-00805f9a34fb`
- **Read Characteristic**: `0000ffe4-0000-1000-8000-00805f9a34fb`
- **Write Characteristic**: `0000ffe9-0000-1000-8000-00805f9a34fb`

These are standard WiT Motion BLE service UUIDs for the BWT901BLE5.0 device.

