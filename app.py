#!/usr/bin/env python3
"""
Flask web server for WiT IMU Bluetooth data visualization
Runs on Raspberry Pi and connects to BWT901BLE5.0 device
"""

from flask import Flask, render_template
from flask_socketio import SocketIO, emit
import asyncio
import threading
import bleak
from device_model import DeviceModel
import json
import time

app = Flask(__name__)
app.config['SECRET_KEY'] = 'wit_imu_secret_key'
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading')

# Global device instance
device = None
device_thread = None
loop = None

def device_callback(device_model):
    """Callback function when device data is received"""
    # Get all device data
    data = {
        'timestamp': time.time(),
        'AccX': device_model.get('AccX'),
        'AccY': device_model.get('AccY'),
        'AccZ': device_model.get('AccZ'),
        'AsX': device_model.get('AsX'),  # Gyro X
        'AsY': device_model.get('AsY'),  # Gyro Y
        'AsZ': device_model.get('AsZ'),  # Gyro Z
        'AngX': device_model.get('AngX'),  # Angle X
        'AngY': device_model.get('AngY'),  # Angle Y
        'AngZ': device_model.get('AngZ'),  # Angle Z
        'HX': device_model.get('HX'),  # Magnetic X
        'HY': device_model.get('HY'),  # Magnetic Y
        'HZ': device_model.get('HZ'),  # Magnetic Z
        'Q0': device_model.get('Q0'),  # Quaternion W
        'Q1': device_model.get('Q1'),  # Quaternion X
        'Q2': device_model.get('Q2'),  # Quaternion Y
        'Q3': device_model.get('Q3'),  # Quaternion Z
    }
    
    # Emit data to all connected clients via WebSocket (thread-safe)
    try:
        socketio.emit('imu_data', data, namespace='/')
    except Exception as e:
        print(f"Error emitting IMU data: {e}")

def emit_socketio(event, data):
    """Thread-safe socketio emit"""
    try:
        socketio.emit(event, data, namespace='/')
    except Exception as e:
        print(f"Error emitting {event}: {e}")

async def scan_devices():
    """Scan for BLE devices and return list"""
    print("Scanning for BLE devices...")
    emit_socketio('scan_progress', {'message': 'Scanning for BLE devices...'})
    
    try:
        devices = await bleak.BleakScanner.discover(timeout=15.0)
        print(f"Scan complete. Found {len(devices)} devices")
    except Exception as e:
        print(f"Error during scan: {e}")
        import traceback
        traceback.print_exc()
        emit_socketio('connection_status', {'status': 'error', 'message': f'Scan failed: {str(e)}'})
        return [], None
    
    device_list = []
    for d in devices:
        device_info = {
            'name': d.name or 'Unknown',
            'address': d.address,
            'rssi': getattr(d, 'rssi', None)
        }
        device_list.append(device_info)
        print(f"Found device: {device_info['name']} - {device_info['address']}")
    
    # Emit list of all devices found
    emit_socketio('devices_found', {'devices': device_list})
    
    # Look for WiT IMU device (usually starts with "WT" or contains "BWT901")
    target_device = None
    for d in devices:
        name_upper = (d.name or "").upper()
        # Check device name for WiT IMU patterns
        if "WT" in name_upper or "BWT901" in name_upper or "WIT" in name_upper or "WITMOTION" in name_upper:
            target_device = d
            print(f"Auto-detected WiT IMU device: {d.name or d.address}")
            break
    
    # If no device found by name, try to connect to any device and check services
    # (This is a fallback - most WiT devices should have identifiable names)
    if target_device is None and len(devices) > 0:
        print("No device found by name pattern. You may need to connect manually.")
        print("Available devices:")
        for d in devices:
            print(f"  - {d.name or 'Unknown'} ({d.address})")
    
    return devices, target_device

async def connect_to_device(device_address=None, device_name=None):
    """Connect to a specific BLE device"""
    global device, loop
    
    try:
        if device_address:
            # Connect by address
            print(f"Connecting to device at address: {device_address}")
            emit_socketio('connection_status', {'status': 'connecting', 'message': f'Connecting to {device_address}...'})
            
            # Scan briefly to get the device object
            print("Scanning for device by address...")
            devices = await bleak.BleakScanner.discover(timeout=5.0)
            target_device = None
            for d in devices:
                if d.address.upper() == device_address.upper():
                    target_device = d
                    print(f"Found device at {device_address}: {d.name or 'Unknown'}")
                    break
            
            if target_device is None:
                error_msg = f"Device at address {device_address} not found. Make sure it's powered on and in range."
                print(error_msg)
                emit_socketio('connection_status', {'status': 'error', 'message': error_msg})
                return
        else:
            # Scan and auto-connect
            print("Starting auto-scan and connect...")
            devices, target_device = await scan_devices()
            
            if target_device is None:
                error_msg = "WiT IMU device not found. Please ensure the device is powered on, in range, and try connecting manually by address."
                print(error_msg)
                emit_socketio('connection_status', {'status': 'error', 'message': error_msg})
                return
        
        # Connection status callback
        def connection_status_callback(connected, message):
            if connected:
                emit_socketio('connection_status', {'status': 'connected', 'message': message})
            else:
                emit_socketio('connection_status', {'status': 'error', 'message': message})
        
        # Create device model - update global device variable
        device = DeviceModel(
            deviceName=target_device.name or "WiT IMU",
            BLEDevice=target_device,
            callback_method=device_callback,
            connection_callback=connection_status_callback
        )
        
        print(f"Attempting to connect to: {target_device.name or target_device.address}")
        emit_socketio('connection_status', {'status': 'connecting', 'message': f'Connecting to {target_device.name or target_device.address}...'})
        
        # Run the device connection in the event loop
        # Note: openDevice() will run indefinitely until device is closed
        await device.openDevice()
        
    except asyncio.CancelledError:
        print("Connection task cancelled (normal during disconnect)")
        if device:
            device.closeDevice()
        device = None
    except Exception as e:
        error_msg = f"Error connecting to device: {str(e)}"
        print(error_msg)
        import traceback
        traceback.print_exc()
        emit_socketio('connection_status', {'status': 'error', 'message': error_msg})
        if device:
            device.closeDevice()
        device = None
    finally:
        print("Exiting connect_to_device coroutine")

def run_async_loop(device_address=None, device_name=None):
    """Run the asyncio event loop in a separate thread"""
    global loop
    try:
        print(f"Creating new event loop for {'address: ' + device_address if device_address else 'auto-scan'}")
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop.run_until_complete(connect_to_device(device_address, device_name))
        print("Connection coroutine finished, event loop will close")
    except asyncio.CancelledError:
        print("Async tasks cancelled (normal during disconnect)")
    except Exception as e:
        print(f"Error in async loop: {e}")
        import traceback
        traceback.print_exc()
        emit_socketio('connection_status', {'status': 'error', 'message': f'Connection error: {str(e)}'})
    finally:
        # Clean up the loop
        try:
            # Cancel any remaining tasks
            pending = asyncio.all_tasks(loop)
            for task in pending:
                task.cancel()
            
            # Give tasks a chance to clean up
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
        except Exception as e:
            print(f"Error during loop cleanup: {e}")
        
        # Close the loop
        if loop and not loop.is_closed():
            loop.close()
            print("Event loop closed")
        loop = None

@app.route('/')
def index():
    """Serve the main web page"""
    return render_template('index.html')

@socketio.on('connect')
def handle_connect():
    """Handle client connection"""
    print('Client connected')
    emit('connection_status', {'status': 'connected', 'message': 'Connected to server'})

@socketio.on('disconnect')
def handle_disconnect():
    """Handle client disconnection"""
    print('Client disconnected')

@socketio.on('start_scan')
def handle_start_scan():
    """Start scanning for BLE devices and auto-connect"""
    global device_thread
    
    print("=" * 50)
    print("Received start_scan request from client")
    print("=" * 50)
    
    # Check if there's already a device connected
    global device
    if device and hasattr(device, 'isOpen') and device.isOpen:
        print("Device already connected, cannot start new scan")
        emit('connection_status', {'status': 'info', 'message': 'Already connected to a device. Disconnect first.'})
        return
    
    if device_thread is None or not device_thread.is_alive():
        print("Starting BLE device scan and auto-connect...")
        print("This will:")
        print("  1. Scan for BLE devices (15 seconds)")
        print("  2. Look for devices with 'WT', 'BWT901', or 'WIT' in name")
        print("  3. Auto-connect to the first WiT IMU found")
        print("  4. Start receiving real-time IMU data")
        print("-" * 50)
        device_thread = threading.Thread(target=run_async_loop, args=(None, None), daemon=True)
        device_thread.start()
        emit('connection_status', {'status': 'scanning', 'message': 'Scanning for devices (this may take 15 seconds)...'})
        print("Scan thread started successfully")
    else:
        print("Scan already in progress, ignoring duplicate request")
        emit('connection_status', {'status': 'info', 'message': 'Scan already in progress'})

@socketio.on('connect_to_address')
def handle_connect_to_address(data):
    """Connect to a specific device by address"""
    global device_thread
    
    device_address = data.get('address')
    device_name = data.get('name', 'WiT IMU')
    
    if not device_address:
        emit('connection_status', {'status': 'error', 'message': 'No device address provided'})
        return
    
    if device_thread is None or not device_thread.is_alive():
        print(f"Connecting to device at address: {device_address}")
        device_thread = threading.Thread(target=run_async_loop, args=(device_address, device_name), daemon=True)
        device_thread.start()
        emit('connection_status', {'status': 'connecting', 'message': f'Connecting to {device_address}...'})
    else:
        emit('connection_status', {'status': 'info', 'message': 'Connection already in progress'})

@socketio.on('disconnect_device')
def handle_disconnect_device():
    """Disconnect from the device"""
    global device, device_thread, loop
    
    print("Disconnect request received")
    
    try:
        if device:
            print(f"Closing device connection...")
            device.closeDevice()
            # Wait a moment for the async loop to react to isOpen = False
            time.sleep(0.5)
            device = None
            print("Device closed")
        
        # Cancel tasks in the event loop if it exists and is running
        if loop and loop.is_running():
            print("Cancelling tasks in event loop...")
            try:
                # Get all tasks from the loop
                tasks = asyncio.all_tasks(loop)
                for task in tasks:
                    task.cancel()
                print(f"Cancelled {len(tasks)} tasks")
            except Exception as e:
                print(f"Error cancelling tasks: {e}")
        
        # Wait for thread to finish if it exists (but don't block too long)
        if device_thread and device_thread.is_alive():
            print("Waiting for device thread to finish...")
            device_thread.join(timeout=3.0)
            if device_thread.is_alive():
                print("Warning: Thread did not finish in timeout, but continuing...")
        
        # Clean up thread reference
        device_thread = None
        # Don't set loop = None here, let it be cleaned up naturally
        
        emit('connection_status', {'status': 'disconnected', 'message': 'Device disconnected successfully'})
        print("Disconnect complete - Flask server continues running")
    except Exception as e:
        error_msg = f"Error disconnecting: {str(e)}"
        print(error_msg)
        import traceback
        traceback.print_exc()
        emit('connection_status', {'status': 'error', 'message': error_msg})
        # Force cleanup
        device = None
        device_thread = None
        # Don't crash the app - just log the error
        print("Error during disconnect, but Flask server continues running")

def auto_connect_on_startup():
    """Automatically scan and connect to IMU device when server starts"""
    global device_thread
    
    # Wait a moment for the server to fully start
    time.sleep(2)
    
    print("=" * 60)
    print("AUTO-CONNECT: Starting automatic scan and connection...")
    print("=" * 60)
    
    if device_thread is None or not device_thread.is_alive():
        print("Starting automatic BLE device scan and auto-connect...")
        print("This will:")
        print("  1. Scan for BLE devices (15 seconds)")
        print("  2. Look for devices with 'WT', 'BWT901', or 'WIT' in name")
        print("  3. Auto-connect to the first WiT IMU found")
        print("  4. Start receiving real-time IMU data")
        print("-" * 60)
        device_thread = threading.Thread(target=run_async_loop, args=(None, None), daemon=True)
        device_thread.start()
        emit_socketio('connection_status', {'status': 'scanning', 'message': 'Auto-scanning for IMU device (this may take 15 seconds)...'})
        print("Auto-connect thread started successfully")
    else:
        print("Connection already in progress, skipping auto-connect")

if __name__ == '__main__':
    # Use port 8080 to avoid conflict with macOS AirPlay Receiver on port 5000
    port = 8080
    print("Starting WiT IMU Web Server...")
    print(f"Open your browser and navigate to: http://0.0.0.0:{port}")
    print("Make sure your WiT IMU device is powered on and nearby")
    print("The server will automatically scan and connect to your IMU device...")
    
    # Start auto-connect in a background thread
    auto_connect_thread = threading.Thread(target=auto_connect_on_startup, daemon=True)
    auto_connect_thread.start()
    
    socketio.run(app, host='0.0.0.0', port=port, debug=False, allow_unsafe_werkzeug=True)

