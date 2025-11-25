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
camera_stream_active = False
CAPTURE_DIR = Path("captures")
CAPTURE_DIR.mkdir(parents=True, exist_ok=True)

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
    global recording_process, current_video_file, camera_stream_active
    
    try:
        if recording_process and recording_process.poll() is None:
            emit('recording_status', {'status': 'error', 'message': 'Recording already in progress'})
            return
        
        # Stop camera stream if active (camera can only be used by one process at a time)
        if camera_stream_active:
            print("Stopping camera stream before recording...")
            camera_stream_active = False
            # Give the camera a moment to release
            time.sleep(1)
        
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        current_video_file = f"capture_{timestamp}.mp4"
        video_path = CAPTURE_DIR / current_video_file
        
        # Use libcamera-vid
        libcamera_vid = find_libcamera_command("libcamera-vid")
        if not libcamera_vid:
            emit('recording_status', {'status': 'error', 'message': 'Video recording command not found. Run: sudo apt install -y libcamera-apps'})
            return
        
        cmd = [libcamera_vid, "-t", "10000", "--width", "1280", "--height", "720", 
               "--framerate", "30", "--codec", "h264", "-o", str(video_path)]
        
        print(f"Starting video recording: {' '.join(cmd)}")
        recording_process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        time.sleep(0.5)
        
        if recording_process.poll() is not None:
            stdout, stderr = recording_process.communicate()
            error_msg = stderr or stdout or 'Recording failed'
            
            # Check for common camera busy errors
            if "Device or resource busy" in error_msg or "Pipeline handler in use" in error_msg:
                error_msg = "Camera is busy. Please stop the camera stream first, wait a moment, then try recording again."
            
            print(f"Recording failed: {error_msg}")
            emit('recording_status', {'status': 'error', 'message': error_msg})
            recording_process = None
            return
        
        emit('recording_status', {'status': 'recording', 'video_file': current_video_file})
    except FileNotFoundError:
        emit('recording_status', {'status': 'error', 'message': 'Video recording command not found. Install: sudo apt install -y libcamera-apps'})
    except Exception as e:
        emit('recording_status', {'status': 'error', 'message': str(e)})

@socketio.on('stop_video_recording')
def handle_stop_video_recording():
    global recording_process, current_video_file
    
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
            else:
                emit('recording_status', {'status': 'error', 'message': 'No video file created'})
        else:
            emit('recording_status', {'status': 'error', 'message': 'No recording in progress'})
    except Exception as e:
        emit('recording_status', {'status': 'error', 'message': str(e)})
    finally:
        recording_process = None

@socketio.on('process_video')
def handle_process_video(data):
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
            
            results_file = video_file.replace('.mp4', '_pose.json')
            results_path = CAPTURE_DIR / results_file
            
            emit('processing_status', {'status': 'processing', 'message': 'Running MediaPipe...'})
            run_pose_landmarker(video_path=video_path, results_path=results_path, model_path=DEFAULT_MODEL_PATH, max_frames=None)
            emit('processing_status', {'status': 'complete', 'video_file': str(video_path), 'results_file': str(results_path)})
        except Exception as e:
            emit('processing_status', {'status': 'error', 'message': str(e)})
    
    threading.Thread(target=process_in_background, daemon=True).start()

@app.route('/download/<filename>')
def download_file(filename):
    try:
        file_path = CAPTURE_DIR / filename
        if file_path.exists():
            return send_file(str(file_path), as_attachment=True)
        return f"File not found: {filename}", 404
    except Exception as e:
        return f"Error: {str(e)}", 500

def find_libcamera_command(cmd_name):
    """Find libcamera command in common locations"""
    # Try running directly first (most reliable)
    try:
        test_result = subprocess.run([cmd_name, "--help"], capture_output=True, timeout=2)
        # --help usually returns 0 or 1, both are fine
        if test_result.returncode in [0, 1]:
            print(f"✓ Found {cmd_name} via direct execution")
            return cmd_name
    except FileNotFoundError:
        pass
    except Exception as e:
        print(f"Direct execution test failed for {cmd_name}: {e}")
    
    # Try which
    try:
        result = subprocess.run(["which", cmd_name], capture_output=True, text=True, timeout=1)
        if result.returncode == 0 and result.stdout.strip():
            found_path = result.stdout.strip()
            print(f"✓ Found {cmd_name} via which: {found_path}")
            return found_path
    except Exception as e:
        print(f"which command failed for {cmd_name}: {e}")
    
    # Try common paths
    common_paths = ["/usr/bin/", "/usr/local/bin/", "/opt/vc/bin/"]
    for path in common_paths:
        full_path = path + cmd_name
        if Path(full_path).exists():
            print(f"✓ Found {cmd_name} at: {full_path}")
            return full_path
    
    # Try to find any libcamera command to verify package is installed
    try:
        result = subprocess.run(["dpkg", "-L", "libcamera-apps"], capture_output=True, text=True, timeout=2)
        if result.returncode == 0:
            # Package is installed, check if command exists in package files
            for line in result.stdout.split('\n'):
                if cmd_name in line and ('/bin/' in line or '/usr/bin/' in line):
                    if Path(line.strip()).exists():
                        found_path = line.strip()
                        print(f"✓ Found {cmd_name} via dpkg: {found_path}")
                        return found_path
    except Exception as e:
        print(f"dpkg check failed: {e}")
    
    print(f"✗ Could not find {cmd_name} anywhere")
    return None

@app.route('/camera_stream')
def camera_stream():
    print("=== Camera stream requested ===")
    # Use libcamera-still
    libcamera_still = find_libcamera_command("libcamera-still")
    if not libcamera_still:
        # Check if package is installed but command missing
        try:
            pkg_check = subprocess.run(["dpkg", "-l", "libcamera-apps"], capture_output=True, text=True, timeout=2)
            if "libcamera-apps" in pkg_check.stdout:
                error_msg = "libcamera-apps is installed but camera commands not found. Try: sudo apt install --reinstall libcamera-apps"
                print(f"ERROR: {error_msg}")
                return error_msg, 503
        except Exception as e:
            print(f"Error checking package: {e}")
        error_msg = "Camera commands not found. libcamera-apps may not be installed. Run: sudo apt install -y libcamera-apps"
        print(f"ERROR: {error_msg}")
        return error_msg, 503
    
    print(f"Using camera command: {libcamera_still}")
    
    def generate():
        global camera_stream_active
        print("Starting camera stream generation...")
        camera_stream_active = True
        while camera_stream_active:
            try:
                cmd = [libcamera_still, "--width", "640", "--height", "480", 
                       "--timeout", "1", "--nopreview", "--output", "-"]
                result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=1)
                if result.returncode == 0 and result.stdout:
                    yield (b'--frame\r\nContent-Type: image/jpeg\r\n\r\n' + result.stdout + b'\r\n')
                    time.sleep(0.033)
                else:
                    error_msg = result.stderr.decode() if result.stderr else "Camera capture failed"
                    print(f"Camera error: {error_msg}")
                    time.sleep(0.1)
            except FileNotFoundError:
                yield (b'--frame\r\nContent-Type: text/plain\r\n\r\nlibcamera-still not found\r\n')
                time.sleep(1)
            except subprocess.TimeoutExpired:
                time.sleep(0.1)
            except Exception as e:
                print(f"Camera stream error: {e}")
                if "Device or resource busy" in str(e) or "Pipeline handler in use" in str(e):
                    print("Camera is busy, stopping stream...")
                    camera_stream_active = False
                    break
                time.sleep(0.1)
        print("Camera stream generation stopped")
    return Response(generate(), mimetype='multipart/x-mixed-replace; boundary=frame')

@socketio.on('start_camera_stream')
def handle_start_camera_stream():
    global camera_stream_active, recording_process
    
    # Stop recording if in progress (camera can only be used by one process at a time)
    if recording_process and recording_process.poll() is None:
        print("Stopping video recording before starting camera stream...")
        recording_process.terminate()
        try:
            recording_process.communicate(timeout=2)
        except:
            recording_process.kill()
        recording_process = None
        time.sleep(1)  # Give camera time to release
    
    # Check if camera command is available
    libcamera_still = find_libcamera_command("libcamera-still")
    if not libcamera_still:
        # Check if package is installed
        try:
            pkg_check = subprocess.run(["dpkg", "-l", "libcamera-apps"], capture_output=True, text=True, timeout=2)
            if "libcamera-apps" in pkg_check.stdout:
                emit('camera_stream_status', {
                    'status': 'error', 
                    'message': 'libcamera-apps installed but camera commands not found. Try: sudo apt install --reinstall libcamera-apps'
                })
            else:
                emit('camera_stream_status', {
                    'status': 'error', 
                    'message': 'Camera commands not found. Run: sudo apt install -y libcamera-apps'
                })
        except:
            emit('camera_stream_status', {
                'status': 'error', 
                'message': 'Camera commands not found. Run: sudo apt install -y libcamera-apps'
            })
        return
    
    # Check if camera is enabled (but don't block - try anyway)
    camera_status = None
    try:
        result = subprocess.run(["vcgencmd", "get_camera"], capture_output=True, text=True, timeout=2)
        if "detected=1" in result.stdout:
            camera_status = "detected"
            print("Camera hardware detected via vcgencmd")
        elif "detected=0" in result.stdout:
            camera_status = "not_detected"
            print("Warning: vcgencmd reports camera not detected")
        else:
            print(f"vcgencmd output: {result.stdout}")
    except FileNotFoundError:
        print("vcgencmd not available - continuing anyway")
    except Exception as e:
        print(f"Warning: Could not check camera status: {e}")
    
    # Try to actually test the camera with a quick command
    if camera_status == "not_detected":
        print("Attempting to test camera with libcamera-hello...")
        try:
            test_cmd = find_libcamera_command("libcamera-hello")
            if test_cmd:
                test_result = subprocess.run([test_cmd, "--list-cameras"], capture_output=True, text=True, timeout=3)
                if test_result.returncode == 0 and test_result.stdout:
                    print(f"Camera test successful: {test_result.stdout[:100]}")
                    camera_status = "working"  # Override vcgencmd result if camera actually works
        except Exception as e:
            print(f"Camera test failed: {e}")
    
    if camera_status == "not_detected":
        emit('camera_stream_status', {
            'status': 'warning',
            'message': 'Camera hardware not detected. Trying anyway - ensure camera is connected and enabled: sudo raspi-config > Interface Options > Camera'
        })
        # Don't return - let it try anyway, sometimes vcgencmd is wrong
    
    camera_stream_active = True
    emit('camera_stream_status', {'status': 'started', 'url': '/camera_stream'})

@socketio.on('stop_camera_stream')
def handle_stop_camera_stream():
    global camera_stream_active
    camera_stream_active = False
    emit('camera_stream_status', {'status': 'stopped'})

@socketio.on('test_camera')
def handle_test_camera():
    """Test camera availability and provide diagnostics"""
    diagnostics = []
    
    # Check 1: Is camera test command installed?
    libcamera_hello = find_libcamera_command("libcamera-hello")
    if not libcamera_hello:
            # Check if package is installed
            try:
                pkg_check = subprocess.run(["dpkg", "-l", "libcamera-apps"], capture_output=True, text=True, timeout=2)
                if "libcamera-apps" in pkg_check.stdout:
                    emit('camera_test', {
                        'status': 'error', 
                        'message': 'libcamera-apps installed but commands not found',
                        'details': 'Package is installed but libcamera-hello/libcamera-still commands missing. Try: sudo apt install --reinstall libcamera-apps',
                        'diagnostics': ['❌ libcamera-hello not found', '✅ libcamera-apps package is installed']
                    })
                else:
                    emit('camera_test', {
                        'status': 'error', 
                        'message': 'libcamera-hello not found',
                        'details': 'Run: sudo apt install -y libcamera-apps',
                        'diagnostics': ['❌ libcamera-hello not found', '❌ libcamera-apps package not found']
                    })
            except:
                emit('camera_test', {
                    'status': 'error', 
                    'message': 'libcamera-hello not found',
                    'details': 'Run: sudo apt install -y libcamera-apps',
                    'diagnostics': ['❌ libcamera-hello not found']
                })
            return
    diagnostics.append(f'✅ libcamera-hello found at: {libcamera_hello}')
    
    # Check 2: Is camera hardware enabled?
    try:
        vcgencmd_result = subprocess.run(["vcgencmd", "get_camera"], capture_output=True, text=True, timeout=2)
        if "detected=1" in vcgencmd_result.stdout:
            diagnostics.append('✅ Camera hardware detected')
        elif "detected=0" in vcgencmd_result.stdout:
            diagnostics.append('❌ Camera hardware not detected - check connection')
        else:
            diagnostics.append('⚠️ Could not determine camera hardware status')
    except FileNotFoundError:
        diagnostics.append('⚠️ vcgencmd not available (may not be on Raspberry Pi)')
    except Exception as e:
        diagnostics.append(f'⚠️ Could not check camera hardware: {str(e)}')
    
    # Check 3: Can we list cameras?
    if not libcamera_hello:
        emit('camera_test', {
            'status': 'error',
            'message': 'Camera test command not found',
            'details': 'libcamera-hello not found',
            'diagnostics': diagnostics
        })
        return
    
    try:
        result = subprocess.run([libcamera_hello, "--list-cameras"], capture_output=True, text=True, timeout=5)
        if result.returncode == 0:
            output = result.stdout.strip()
            if output:
                diagnostics.append('✅ Camera detected')
                emit('camera_test', {
                    'status': 'success', 
                    'message': 'Camera detected successfully',
                    'details': output,
                    'diagnostics': diagnostics
                })
            else:
                diagnostics.append('⚠️ libcamera-hello ran but no camera info')
                emit('camera_test', {
                    'status': 'warning',
                    'message': 'Camera tools work but no camera detected',
                    'details': 'Make sure camera is connected and enabled',
                    'diagnostics': diagnostics
                })
        else:
            diagnostics.append('❌ libcamera-hello failed')
            error_output = result.stderr or result.stdout or 'Unknown error'
            emit('camera_test', {
                'status': 'error', 
                'message': 'Camera detection failed',
                'details': error_output,
                'diagnostics': diagnostics
            })
    except subprocess.TimeoutExpired:
        diagnostics.append('❌ Camera test timed out')
        emit('camera_test', {
            'status': 'error',
            'message': 'Camera test timed out - camera may not be responding',
            'diagnostics': diagnostics
        })
    except FileNotFoundError:
        emit('camera_test', {
            'status': 'error',
            'message': 'libcamera-apps not installed',
            'details': 'Run: sudo apt install -y libcamera-apps',
            'diagnostics': ['❌ libcamera-hello not found']
        })
    except Exception as e:
        diagnostics.append(f'❌ Error: {str(e)}')
        emit('camera_test', {
            'status': 'error',
            'message': f'Unexpected error: {str(e)}',
            'diagnostics': diagnostics
        })

if __name__ == '__main__':
    port = 8080
    print(f"Starting server on http://0.0.0.0:{port}")
    socketio.run(app, host='0.0.0.0', port=port, debug=False, allow_unsafe_werkzeug=True)

