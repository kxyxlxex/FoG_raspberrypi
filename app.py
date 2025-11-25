#!/usr/bin/env python3
from flask import Flask, render_template, send_file, Response
from flask_socketio import SocketIO, emit
import asyncio
import threading
import bleak
from device_model import DeviceModel
import time
import subprocess
from pathlib import Path
from datetime import datetime
from pose_capture import run_pose_landmarker, DEFAULT_MODEL_PATH
import cv2
import numpy as np
from picamera2 import Picamera2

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
preview_process = None
recording_active = False  # Flag to pause preview during recording
CAPTURE_DIR = Path("captures")
CAPTURE_DIR.mkdir(parents=True, exist_ok=True)

# Camera for preview (using Picamera2 for fast real-time access)
camera_preview_obj = None
camera_lock = threading.Lock()

def device_callback(device_model):
    data = {
        'timestamp': time.time(),
        'AsX': device_model.get('AsX'),
        'AsY': device_model.get('AsY'),
        'AsZ': device_model.get('AsZ'),
    }
    try:
        socketio.emit('imu_data', data, namespace='/')
    except Exception as e:
        print(f"Error emitting IMU data: {e}")

def emit_socketio(event, data):
    try:
        socketio.emit(event, data, namespace='/')
    except Exception as e:
        print(f"Error emitting {event}: {e}")

async def scan_devices():
    print("Scanning for BLE devices...")
    emit_socketio('scan_progress', {'message': 'Scanning for BLE devices...'})
    
    try:
        devices = await bleak.BleakScanner.discover(timeout=15.0)
        print(f"Found {len(devices)} devices")
    except Exception as e:
        print(f"Scan error: {e}")
        emit_socketio('connection_status', {'status': 'error', 'message': f'Scan failed: {str(e)}'})
        return [], None
    
    device_list = [{'name': d.name or 'Unknown', 'address': d.address, 'rssi': getattr(d, 'rssi', None)} for d in devices]
    emit_socketio('devices_found', {'devices': device_list})
    
    target_device = None
    for d in devices:
        name_upper = (d.name or "").upper()
        if "WT" in name_upper or "BWT901" in name_upper or "WIT" in name_upper or "WITMOTION" in name_upper:
            target_device = d
            print(f"Found WiT IMU: {d.name or d.address}")
            break
    
    return devices, target_device

async def connect_to_device(device_address=None, device_name=None):
    global device, loop
    
    try:
        if device_address:
            emit_socketio('connection_status', {'status': 'connecting', 'message': f'Connecting to {device_address}...'})
            devices = await bleak.BleakScanner.discover(timeout=5.0)
            target_device = None
            for d in devices:
                if d.address.upper() == device_address.upper():
                    target_device = d
                    break
            
            if target_device is None:
                emit_socketio('connection_status', {'status': 'error', 'message': f'Device {device_address} not found'})
                return
        else:
            devices, target_device = await scan_devices()
            if target_device is None:
                emit_socketio('connection_status', {'status': 'error', 'message': 'WiT IMU device not found'})
                return
        
        def connection_status_callback(connected, message):
            status = 'connected' if connected else 'error'
            emit_socketio('connection_status', {'status': status, 'message': message})
        
        device = DeviceModel(
            deviceName=target_device.name or "WiT IMU",
            BLEDevice=target_device,
            callback_method=device_callback,
            connection_callback=connection_status_callback
        )
        
        emit_socketio('connection_status', {'status': 'connecting', 'message': f'Connecting to {target_device.name or target_device.address}...'})
        await device.openDevice()
        
    except asyncio.CancelledError:
        if device:
            device.closeDevice()
        device = None
    except Exception as e:
        print(f"Connection error: {e}")
        emit_socketio('connection_status', {'status': 'error', 'message': str(e)})
        if device:
            device.closeDevice()
        device = None

def run_async_loop(device_address=None, device_name=None):
    global loop
    try:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop.run_until_complete(connect_to_device(device_address, device_name))
    except Exception as e:
        print(f"Async loop error: {e}")
        emit_socketio('connection_status', {'status': 'error', 'message': str(e)})
    finally:
        try:
            pending = asyncio.all_tasks(loop)
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
        except:
            pass
        if loop and not loop.is_closed():
            loop.close()
        loop = None

def find_libcamera_command(cmd_name):
    """Find libcamera command in common locations"""
    try:
        test_result = subprocess.run([cmd_name, "--help"], capture_output=True, timeout=2)
        if test_result.returncode in [0, 1]:
            return cmd_name
    except FileNotFoundError:
        pass
    except Exception:
        pass
    
    try:
        result = subprocess.run(["which", cmd_name], capture_output=True, text=True, timeout=1)
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    except Exception:
        pass
    
    common_paths = ["/usr/bin/", "/usr/local/bin/", "/opt/vc/bin/"]
    for path in common_paths:
        full_path = path + cmd_name
        if Path(full_path).exists():
            return full_path
    
    return None

def process_video_automatically(video_file):
    """Automatically process video with MediaPipe after recording"""
    def process_in_background():
        try:
            video_path = CAPTURE_DIR / video_file
            if not video_path.exists():
                emit_socketio('processing_status', {'status': 'error', 'message': f'Video file not found: {video_file}'})
                return
            
            results_file = video_file.replace('.mp4', '_pose.json')
            results_path = CAPTURE_DIR / results_file
            
            emit_socketio('processing_status', {'status': 'processing', 'message': 'Processing video with MediaPipe...'})
            run_pose_landmarker(video_path=video_path, results_path=results_path, model_path=DEFAULT_MODEL_PATH, max_frames=None)
            emit_socketio('processing_status', {
                'status': 'complete', 
                'video_file': video_file, 
                'results_file': results_file,
                'message': f'Processing complete! Results saved to {results_file}'
            })
        except Exception as e:
            emit_socketio('processing_status', {'status': 'error', 'message': str(e)})
    
    threading.Thread(target=process_in_background, daemon=True).start()

@app.route('/')
def index():
    """Serve the main web page"""
    return render_template('index.html')

@socketio.on('connect')
def handle_connect():
    emit('connection_status', {'status': 'connected', 'message': 'Connected to server'})

@socketio.on('start_scan')
def handle_start_scan():
    global device_thread, device
    
    if device and hasattr(device, 'isOpen') and device.isOpen:
        emit('connection_status', {'status': 'info', 'message': 'Already connected. Disconnect first.'})
        return
    
    if device_thread is None or not device_thread.is_alive():
        device_thread = threading.Thread(target=run_async_loop, args=(None, None), daemon=True)
        device_thread.start()
        emit('connection_status', {'status': 'scanning', 'message': 'Scanning for devices...'})
    else:
        emit('connection_status', {'status': 'info', 'message': 'Scan already in progress'})

@socketio.on('connect_to_address')
def handle_connect_to_address(data):
    global device_thread
    
    device_address = data.get('address')
    if not device_address:
        emit('connection_status', {'status': 'error', 'message': 'No device address provided'})
        return
    
    if device_thread is None or not device_thread.is_alive():
        device_thread = threading.Thread(target=run_async_loop, args=(device_address, data.get('name', 'WiT IMU')), daemon=True)
        device_thread.start()
        emit('connection_status', {'status': 'connecting', 'message': f'Connecting to {device_address}...'})
    else:
        emit('connection_status', {'status': 'info', 'message': 'Connection already in progress'})

@socketio.on('disconnect_device')
def handle_disconnect_device():
    global device, device_thread, loop
    
    try:
        if device:
            device.closeDevice()
            time.sleep(0.5)
            device = None
        
        if loop and loop.is_running():
            try:
                for task in asyncio.all_tasks(loop):
                    task.cancel()
            except:
                pass
        
        if device_thread and device_thread.is_alive():
            device_thread.join(timeout=3.0)
        
        device_thread = None
        emit('connection_status', {'status': 'disconnected', 'message': 'Device disconnected'})
    except Exception as e:
        print(f"Disconnect error: {e}")
        emit('connection_status', {'status': 'error', 'message': str(e)})
        device = None
        device_thread = None

@socketio.on('start_video_recording')
def handle_start_video_recording():
    global recording_process, current_video_file, recording_active
    
    try:
        if recording_process and recording_process.poll() is None:
            emit('recording_status', {'status': 'error', 'message': 'Recording already in progress'})
            return
        
        # Pause preview to free up camera
        recording_active = True
        time.sleep(0.5)  # Give preview time to release camera
        
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        current_video_file = f"capture_{timestamp}.mp4"
        video_path = CAPTURE_DIR / current_video_file
        
        libcamera_vid = find_libcamera_command("libcamera-vid")
        if not libcamera_vid:
            recording_active = False
            emit('recording_status', {'status': 'error', 'message': 'Video recording command not found. Run: sudo apt install -y libcamera-apps'})
            return
        
        # Optimize recording: use lower latency settings
        cmd = [libcamera_vid, "-t", "10000", "--width", "1280", "--height", "720", 
               "--framerate", "30", "--codec", "h264", "--inline", "-o", str(video_path)]
        
        print(f"Starting video recording: {' '.join(cmd)}")
        
        # Capture stderr to see actual errors, but filter vcgencmd noise
        recording_process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        time.sleep(0.5)
        
        if recording_process.poll() is not None:
            stdout, stderr = recording_process.communicate()
            # Filter out vcgencmd errors but keep real errors
            if stderr:
                # Remove vcgencmd error lines
                error_lines = [line for line in stderr.split('\n') 
                              if 'vcgencmd' not in line.lower() and line.strip()]
                error_msg = '\n'.join(error_lines) if error_lines else stderr
            else:
                error_msg = stdout if stdout else 'Recording failed - check camera connection and permissions'
            
            # Check for common errors and provide helpful messages
            error_lower = error_msg.lower()
            if 'device or resource busy' in error_lower or 'pipeline handler in use' in error_lower:
                error_msg = 'Camera is busy. Please wait a moment and try again, or refresh the page to stop the preview.'
            elif 'no camera' in error_lower or 'camera not detected' in error_lower:
                error_msg = 'Camera not detected. Check camera connection and run: sudo raspi-config > Interface Options > Camera > Enable'
            elif not error_msg.strip():
                error_msg = 'Recording failed - check camera connection and permissions'
            
            # Clean up error message
            error_msg = error_msg.strip() or 'Recording failed - check camera connection and permissions'
            print(f"Recording failed: {error_msg}")
            if stderr and 'vcgencmd' in stderr.lower():
                print("(vcgencmd errors suppressed)")
            recording_active = False  # Resume preview
            emit('recording_status', {'status': 'error', 'message': error_msg[:200]})  # Limit message length
            recording_process = None
            return
        
        emit('recording_status', {'status': 'recording', 'video_file': current_video_file})
    except FileNotFoundError:
        emit('recording_status', {'status': 'error', 'message': 'Video recording command not found. Install: sudo apt install -y libcamera-apps'})
    except Exception as e:
        emit('recording_status', {'status': 'error', 'message': str(e)})

@socketio.on('stop_video_recording')
def handle_stop_video_recording():
    global recording_process, current_video_file, recording_active
    
    try:
        if recording_process and recording_process.poll() is None:
            recording_process.terminate()
            try:
                recording_process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                recording_process.kill()
                recording_process.wait()
            
            video_path = CAPTURE_DIR / current_video_file
            if video_path.exists() and video_path.stat().st_size > 0:
                emit('recording_status', {'status': 'stopped', 'video_file': current_video_file})
                # Automatically process video with MediaPipe
                process_video_automatically(current_video_file)
            else:
                emit('recording_status', {'status': 'error', 'message': 'No video file created'})
        else:
            emit('recording_status', {'status': 'error', 'message': 'No recording in progress'})
    except Exception as e:
        emit('recording_status', {'status': 'error', 'message': str(e)})
    finally:
        recording_active = False  # Resume preview
        recording_process = None

def init_camera_preview():
    """Initialize Picamera2 for fast preview"""
    global camera_preview_obj
    try:
        if camera_preview_obj is None:
            camera_preview_obj = Picamera2()
            # Try different configurations like the provided code
            configs = [
                lambda: camera_preview_obj.create_video_configuration(
                    main={"size": (640, 480), "format": "RGB888"}, 
                    controls={"FrameRate": 30}
                ),
                lambda: camera_preview_obj.create_video_configuration(
                    main={"size": (640, 480), "format": "XRGB8888"}, 
                    controls={"FrameRate": 30}
                ),
                lambda: camera_preview_obj.create_video_configuration(
                    main={"size": (640, 480)}, 
                    controls={"FrameRate": 30}
                ),
                lambda: camera_preview_obj.create_video_configuration(),
            ]
            
            for config_func in configs:
                try:
                    video_config = config_func()
                    camera_preview_obj.configure(video_config)
                    camera_preview_obj.start()
                    print("Camera preview initialized successfully")
                    return True
                except Exception as e:
                    print(f"Config failed: {e}")
                    continue
            
            print("All camera configurations failed")
            camera_preview_obj = None
            return False
    except Exception as e:
        print(f"Camera initialization error: {e}")
        camera_preview_obj = None
        return False

def close_camera_preview():
    """Close camera preview"""
    global camera_preview_obj
    if camera_preview_obj:
        try:
            camera_preview_obj.stop()
        except:
            pass
        try:
            camera_preview_obj.close()
        except:
            pass
        camera_preview_obj = None

@app.route('/camera_preview')
def camera_preview():
    """Fast real-time camera preview using Picamera2 (like provided code)"""
    global camera_preview_obj, recording_active
    
    # Initialize camera if needed
    if camera_preview_obj is None:
        if not init_camera_preview():
            return "Camera not available", 503
    
    def generate():
        global recording_active, camera_preview_obj
        while True:
            # Pause preview if recording is active
            if recording_active:
                time.sleep(0.5)
                continue
            
            try:
                with camera_lock:
                    if camera_preview_obj is None:
                        time.sleep(0.1)
                        continue
                    
                    # Direct frame capture (fast, like provided code)
                    frame = camera_preview_obj.capture_array()
                    
                    # Handle different formats
                    if len(frame.shape) == 3 and frame.shape[2] == 4:  # XRGB8888
                        frame = frame[:, :, :3]  # Convert to RGB
                    elif len(frame.shape) != 3 or frame.shape[2] != 3:
                        if len(frame.shape) == 2:  # Grayscale
                            frame = cv2.cvtColor(frame, cv2.COLOR_GRAY2RGB)
                        else:
                            time.sleep(0.033)
                            continue
                    
                    # Mirror frame horizontally
                    frame = cv2.flip(frame, 1)
                    
                    # Encode to JPEG
                    ret, buffer = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
                    if ret:
                        yield (b'--frame\r\nContent-Type: image/jpeg\r\n\r\n' + buffer.tobytes() + b'\r\n')
                    
                    time.sleep(0.033)  # ~30 fps
                    
            except Exception as e:
                print(f"Error capturing frame: {e}")
                time.sleep(0.1)
    
    return Response(generate(), mimetype='multipart/x-mixed-replace; boundary=frame')

@app.route('/download/<filename>')
def download_file(filename):
    try:
        file_path = CAPTURE_DIR / filename
        if file_path.exists():
            return send_file(str(file_path), as_attachment=True)
        return f"File not found: {filename}", 404
    except Exception as e:
        return f"Error: {str(e)}", 500

if __name__ == '__main__':
    import signal
    import sys
    
    def signal_handler(sig, frame):
        """Handle shutdown signals gracefully"""
        print("Shutting down...")
        close_camera_preview()
        if device:
            device.closeDevice()
        sys.exit(0)
    
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    port = 8080
    print(f"Starting server on http://0.0.0.0:{port}")
    try:
        socketio.run(app, host='0.0.0.0', port=port, debug=False, allow_unsafe_werkzeug=True)
    finally:
        close_camera_preview()
