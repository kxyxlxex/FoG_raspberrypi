#!/usr/bin/env python3
"""
Flask web server for WiT IMU Bluetooth data visualization
Runs on Raspberry Pi and connects to BWT901BLE5.0 device
"""

from flask import Flask, render_template, send_file, Response
from flask_socketio import SocketIO, emit
import asyncio
import threading
import bleak
from device_model import DeviceModel
import json
import time
import subprocess
from pathlib import Path
from datetime import datetime
from pose_capture import run_pose_landmarker, DEFAULT_MODEL_PATH

app = Flask(__name__)
app.config['SECRET_KEY'] = 'wit_imu_secret_key'
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading')

# Global device instance
device = None
device_thread = None
loop = None

# Video recording state
recording_process = None
current_video_file = None
camera_stream_process = None
CAPTURE_DIR = Path("captures")
CAPTURE_DIR.mkdir(parents=True, exist_ok=True)

def device_callback(device_model):
    """Callback function when device data is received - only gyroscope"""
    # Get only gyroscope data
    data = {
        'timestamp': time.time(),
        'AsX': device_model.get('AsX'),  # Gyro X
        'AsY': device_model.get('AsY'),  # Gyro Y
        'AsZ': device_model.get('AsZ'),  # Gyro Z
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

@socketio.on('start_video_recording')
def handle_start_video_recording():
    """Start recording video from Pi camera"""
    global recording_process, current_video_file
    
    try:
        if recording_process and recording_process.poll() is None:
            emit('recording_status', {'status': 'error', 'message': 'Recording already in progress'})
            return
        
        # First, test if camera is available
        test_cmd = ["libcamera-hello", "--list-cameras"]
        try:
            test_result = subprocess.run(test_cmd, capture_output=True, text=True, timeout=5)
            if test_result.returncode != 0:
                error_msg = f"Camera not detected. Error: {test_result.stderr}"
                print(error_msg)
                emit('recording_status', {'status': 'error', 'message': error_msg})
                return
            print(f"Camera test output: {test_result.stdout}")
        except FileNotFoundError:
            error_msg = "libcamera-hello not found. Install with: sudo apt install -y libcamera-apps"
            print(error_msg)
            emit('recording_status', {'status': 'error', 'message': error_msg})
            return
        except subprocess.TimeoutExpired:
            error_msg = "Camera test timed out. Camera may not be responding."
            print(error_msg)
            emit('recording_status', {'status': 'error', 'message': error_msg})
            return
        
        # Generate unique filename
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        current_video_file = f"capture_{timestamp}.mp4"
        video_path = CAPTURE_DIR / current_video_file
        
        # Start recording with libcamera-vid (default 10 seconds, can be adjusted)
        # Camera Module v3 supports higher resolutions, but we'll use 1280x720 for compatibility
        cmd = [
            "libcamera-vid",
            "-t", "10000",  # 10 seconds
            "--width", "1280",
            "--height", "720",
            "--framerate", "30",
            "--codec", "h264",  # Explicit codec for Camera Module v3
            "-o", str(video_path)
        ]
        
        print(f"Starting video recording to {video_path}")
        recording_process = subprocess.Popen(
            cmd, 
            stdout=subprocess.PIPE, 
            stderr=subprocess.PIPE,
            text=True
        )
        
        # Check immediately if process failed to start
        time.sleep(0.5)  # Give it a moment to start
        if recording_process.poll() is not None:
            # Process already finished (error)
            stdout, stderr = recording_process.communicate()
            error_msg = f"Camera recording failed: {stderr or stdout or 'Unknown error'}"
            print(f"Camera error: {error_msg}")
            emit('recording_status', {'status': 'error', 'message': error_msg})
            recording_process = None
            return
        
        emit('recording_status', {'status': 'recording', 'video_file': current_video_file})
        
    except FileNotFoundError:
        error_msg = "libcamera-vid not found. Install with: sudo apt install -y libcamera-apps"
        print(error_msg)
        emit('recording_status', {'status': 'error', 'message': error_msg})
    except Exception as e:
        error_msg = f"Error starting recording: {str(e)}"
        print(error_msg)
        import traceback
        traceback.print_exc()
        emit('recording_status', {'status': 'error', 'message': error_msg})

@socketio.on('stop_video_recording')
def handle_stop_video_recording():
    """Stop recording video"""
    global recording_process, current_video_file
    
    try:
        if recording_process and recording_process.poll() is None:
            # Send SIGTERM to stop recording gracefully
            recording_process.terminate()
            try:
                stdout, stderr = recording_process.communicate(timeout=5)
                if stderr:
                    print(f"Camera stderr: {stderr}")
            except subprocess.TimeoutExpired:
                recording_process.kill()
                recording_process.wait()
            
            # Check if file was created
            video_path = CAPTURE_DIR / current_video_file
            if video_path.exists() and video_path.stat().st_size > 0:
                print(f"Recording stopped. Video saved: {current_video_file} ({video_path.stat().st_size} bytes)")
                emit('recording_status', {'status': 'stopped', 'video_file': current_video_file})
            else:
                error_msg = f"Recording stopped but no video file created or file is empty"
                print(error_msg)
                emit('recording_status', {'status': 'error', 'message': error_msg})
        else:
            emit('recording_status', {'status': 'error', 'message': 'No recording in progress'})
    except Exception as e:
        error_msg = f"Error stopping recording: {str(e)}"
        print(error_msg)
        import traceback
        traceback.print_exc()
        emit('recording_status', {'status': 'error', 'message': error_msg})
    finally:
        recording_process = None

@socketio.on('process_video')
def handle_process_video(data):
    """Process video with MediaPipe"""
    video_file = data.get('video_file')
    if not video_file:
        emit('processing_status', {'status': 'error', 'message': 'No video file specified'})
        return
    
    def process_in_background():
        try:
            video_path = CAPTURE_DIR / video_file
            if not video_path.exists():
                emit('processing_status', {'status': 'error', 'message': f'Video file not found: {video_file}'})
                return
            
            # Generate results filename
            results_file = video_file.replace('.mp4', '_pose.json')
            results_path = CAPTURE_DIR / results_file
            
            emit('processing_status', {'status': 'processing', 'message': 'Running MediaPipe pose detection...'})
            
            # Use pose_capture module to process video
            run_pose_landmarker(
                video_path=video_path,
                results_path=results_path,
                model_path=DEFAULT_MODEL_PATH,
                max_frames=None  # Process all frames
            )
            
            emit('processing_status', {
                'status': 'complete',
                'video_file': str(video_path),
                'results_file': str(results_path)
            })
            print(f"MediaPipe processing complete. Results saved to {results_path}")
            
        except Exception as e:
            error_msg = f"Error processing video: {str(e)}"
            print(error_msg)
            import traceback
            traceback.print_exc()
            emit('processing_status', {'status': 'error', 'message': error_msg})
    
    # Run processing in background thread
    processing_thread = threading.Thread(target=process_in_background, daemon=True)
    processing_thread.start()

@app.route('/download/<filename>')
def download_file(filename):
    """Serve files from captures directory"""
    try:
        file_path = CAPTURE_DIR / filename
        if file_path.exists():
            return send_file(str(file_path), as_attachment=True)
        else:
            return f"File not found: {filename}", 404
    except Exception as e:
        return f"Error serving file: {str(e)}", 500

@app.route('/camera_stream')
def camera_stream():
    """Stream live camera feed as MJPEG using frame-by-frame capture"""
    def generate():
        while True:
            try:
                # Capture a single JPEG frame using libcamera-still
                # This works reliably with Camera Module v3
                cmd = [
                    "libcamera-still",
                    "--width", "640",
                    "--height", "480",
                    "--timeout", "1",
                    "--nopreview",
                    "--output", "-"  # Output to stdout
                ]
                
                result = subprocess.run(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    timeout=1
                )
                
                if result.returncode == 0 and result.stdout:
                    # Yield the frame in MJPEG format
                    yield (b'--frame\r\n'
                           b'Content-Type: image/jpeg\r\n\r\n' + 
                           result.stdout + b'\r\n')
                    time.sleep(0.033)  # ~30 FPS
                else:
                    # If capture fails, wait a bit and retry
                    time.sleep(0.1)
                    
            except subprocess.TimeoutExpired:
                time.sleep(0.1)
                continue
            except Exception as e:
                print(f"Camera stream frame error: {e}")
                time.sleep(0.1)
                continue
    
    return Response(generate(), mimetype='multipart/x-mixed-replace; boundary=frame')

@socketio.on('start_camera_stream')
def handle_start_camera_stream():
    """Start camera stream"""
    print("Camera stream requested by client")
    emit('camera_stream_status', {'status': 'started', 'url': '/camera_stream'})

@socketio.on('stop_camera_stream')
def handle_stop_camera_stream():
    """Stop camera stream"""
    print("Camera stream stop requested by client")
    emit('camera_stream_status', {'status': 'stopped'})

@socketio.on('test_camera')
def handle_test_camera():
    """Test if camera is available and working"""
    try:
        # Test 1: Check if libcamera tools are installed
        try:
            result = subprocess.run(["which", "libcamera-hello"], capture_output=True, text=True)
            if result.returncode != 0:
                emit('camera_test', {'status': 'error', 'message': 'libcamera-apps not installed. Run: sudo apt install -y libcamera-apps'})
                return
        except Exception as e:
            emit('camera_test', {'status': 'error', 'message': f'Error checking libcamera: {str(e)}'})
            return
        
        # Test 2: List available cameras
        try:
            result = subprocess.run(
                ["libcamera-hello", "--list-cameras"],
                capture_output=True,
                text=True,
                timeout=5
            )
            if result.returncode == 0:
                emit('camera_test', {
                    'status': 'success',
                    'message': 'Camera detected successfully',
                    'details': result.stdout
                })
            else:
                emit('camera_test', {
                    'status': 'error',
                    'message': 'Camera not detected',
                    'details': result.stderr or result.stdout
                })
        except subprocess.TimeoutExpired:
            emit('camera_test', {'status': 'error', 'message': 'Camera test timed out - camera may not be responding'})
        except Exception as e:
            emit('camera_test', {'status': 'error', 'message': f'Error testing camera: {str(e)}'})
            
    except Exception as e:
        emit('camera_test', {'status': 'error', 'message': f'Unexpected error: {str(e)}'})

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
    print("IMU scanning will only start when you click 'Scan & Connect' button")
    print("Camera stream available at: http://0.0.0.0:{port}/camera_stream")
    
    socketio.run(app, host='0.0.0.0', port=port, debug=False, allow_unsafe_werkzeug=True)

