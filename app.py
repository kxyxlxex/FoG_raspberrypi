#!/usr/bin/env python3
import warnings
import sys
import os
import time
import signal
import threading
import asyncio
import subprocess
from pathlib import Path
from datetime import datetime
from io import StringIO

# Suppress cpuinfo warnings (harmless ARM CPU feature detection errors)
warnings.filterwarnings('ignore', category=RuntimeWarning)
warnings.filterwarnings('ignore', message='.*cpuinfo.*')
warnings.filterwarnings('ignore', message='.*prctl.*')

# Suppress stderr from cpuinfo during MediaPipe import
_original_stderr = sys.stderr
try:
    _stderr_buffer = StringIO()
    sys.stderr = _stderr_buffer
    import mediapipe as mp
    sys.stderr = _original_stderr
    stderr_content = _stderr_buffer.getvalue()
    if stderr_content and 'cpuinfo' not in stderr_content.lower() and 'prctl' not in stderr_content.lower():
        print(stderr_content, file=_original_stderr, end='')
except Exception:
    sys.stderr = _original_stderr
    import mediapipe as mp

from flask import Flask, render_template, Response, jsonify, request, send_file
from flask_socketio import SocketIO, emit
import cv2
import numpy as np
from picamera2 import Picamera2
import bleak
from device_model import DeviceModel
from pose_capture import run_pose_landmarker, DEFAULT_MODEL_PATH

app = Flask(__name__)
app.config['SECRET_KEY'] = 'wit_imu_secret_key'
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading')

# Camera
camera = None
camera_lock = threading.Lock()
recording_active = False
recording_file = None
recording_process = None
CAPTURE_DIR = Path("captures")
CAPTURE_DIR.mkdir(parents=True, exist_ok=True)

# MediaPipe for preview
mp_pose = mp.solutions.pose
pose = mp_pose.Pose(
    static_image_mode=False,
    model_complexity=1,
    enable_segmentation=False,
    min_detection_confidence=0.5,
    min_tracking_confidence=0.5
)
mp_drawing = mp.solutions.drawing_utils

# IMU device
device = None
device_thread = None
loop = None

def device_callback(device_model):
    """Callback when IMU data is received"""
    data = {
        'timestamp': time.time(),
        'AsX': device_model.get('AsX') or 0.0,
        'AsY': device_model.get('AsY') or 0.0,
        'AsZ': device_model.get('AsZ') or 0.0,
    }
    try:
        socketio.emit('imu_data', data, namespace='/')
    except Exception as e:
        print(f"Error emitting IMU data: {e}")

def close_camera():
    """Safely close camera"""
    global camera
    if camera:
        try:
            camera.stop()
        except:
            pass
        try:
            camera.close()
        except:
            pass
        camera = None

def init_camera():
    """Initialize Raspberry Pi Camera Module"""
    global camera
    close_camera()
    time.sleep(1.0)
    
    # Check if app is already running and kill other instances
    try:
        result = subprocess.run(['pgrep', '-f', 'python.*app.py'], 
                              capture_output=True, timeout=2)
        pids = [pid for pid in result.stdout.decode().strip().split('\n') if pid]
        current_pid = str(os.getpid())
        other_pids = [pid for pid in pids if pid != current_pid]
        if other_pids:
            print(f"WARNING: Found other app.py processes: {other_pids}")
            print("Killing other instances...")
            for pid in other_pids:
                try:
                    subprocess.run(['kill', '-9', pid], timeout=1)
                except:
                    pass
            time.sleep(2)
    except:
        pass
    
    # Check what's using camera right before initialization
    try:
        result = subprocess.run(['lsof', '/dev/media*', '/dev/video*'], 
                              capture_output=True, timeout=2)
        if result.stdout:
            print("Processes using camera devices:")
            print(result.stdout.decode())
        else:
            print("No processes found using camera devices")
    except:
        pass
    
    # Suppress stderr during camera initialization to filter pipeline errors
    _original_stderr = sys.stderr
    try:
        print("Initializing camera...")
        camera = Picamera2()
        
        # Try configurations in order - start with simpler ones
        configs = [
            # Try simplest configuration first (no format specified)
            lambda: camera.create_video_configuration(
                main={"size": (640, 480)},
                controls={"FrameRate": 30}
            ),
            # Try with XRGB8888 format
            lambda: camera.create_video_configuration(
                main={"size": (640, 480), "format": "XRGB8888"},
                controls={"FrameRate": 30}
            ),
            # Try with RGB888 format
            lambda: camera.create_video_configuration(
                main={"size": (640, 480), "format": "RGB888"},
                controls={"FrameRate": 30}
            ),
            # Try default configuration
            lambda: camera.create_video_configuration(),
            # Try lower resolution as fallback
            lambda: camera.create_video_configuration(
                main={"size": (320, 240)},
                controls={"FrameRate": 30}
            ),
        ]
        
        for i, config_func in enumerate(configs):
            try:
                # Suppress stderr for pipeline errors during configuration
                _stderr_buffer = StringIO()
                sys.stderr = _stderr_buffer
                
                video_config = config_func()
                camera.configure(video_config)
                camera.start()
                
                # Restore stderr
                sys.stderr = _original_stderr
                
                # Check if there were non-fatal pipeline errors
                stderr_content = _stderr_buffer.getvalue()
                if stderr_content:
                    # Filter out known non-fatal pipeline errors
                    filtered_errors = []
                    for line in stderr_content.split('\n'):
                        if line and not any(err in line for err in [
                            'Unexpected target reported',
                            'Unable to load pipeline configuration',
                            'Failed to register camera',
                            'pisp.cpp',
                            'pipeline_base.cpp'
                        ]):
                            filtered_errors.append(line)
                    
                    if filtered_errors:
                        print("Camera warnings (non-fatal):")
                        for err in filtered_errors:
                            print(f"  {err}")
                
                print(f"Camera initialized successfully with config {i+1}")
                return
                
            except Exception as e:
                sys.stderr = _original_stderr
                error_msg = str(e)
                # Check if it's a pipeline error that might be non-fatal
                if any(err in error_msg for err in ['pisp', 'pipeline', 'bcm2835', 'imx708']):
                    print(f"Config {i+1} failed with pipeline error (trying next): {error_msg}")
                else:
                    print(f"Config {i+1} failed: {error_msg}")
                continue  # Try next config
        
        # All configs failed
        print("All camera configurations failed")
        close_camera()
        camera = None
        
    except Exception as e:
        sys.stderr = _original_stderr
        error_msg = str(e)
        print(f"Camera initialization error: {error_msg}")
        # Only print full traceback if it's not a known pipeline error
        if not any(err in error_msg for err in ['pisp', 'pipeline', 'bcm2835', 'imx708']):
            import traceback
            traceback.print_exc()
        close_camera()
        camera = None

def generate_frames():
    """Generate video frames with MediaPipe pose landmarks"""
    global camera, pose, mp_drawing, recording_active
    
    while True:
        if recording_active:
            time.sleep(0.1)
            continue
            
        with camera_lock:
            frame = None
            
            if camera:
                try:
                    frame = camera.capture_array()
                    if frame.shape[2] == 4:  # XRGB8888 format
                        frame = frame[:, :, :3]
                    elif len(frame.shape) != 3 or frame.shape[2] != 3:
                        if len(frame.shape) == 2:
                            frame = cv2.cvtColor(frame, cv2.COLOR_GRAY2RGB)
                except Exception as e:
                    print(f"Error capturing frame: {e}")
                    frame = None
            
            if frame is None:
                frame = np.zeros((480, 640, 3), dtype=np.uint8)
                cv2.putText(frame, "Camera not available", (150, 240),
                           cv2.FONT_HERSHEY_SIMPLEX, 1, (255, 255, 255), 2)
            else:
                frame = cv2.flip(frame, 1)  # Mirror effect
                results = pose.process(frame)
                
                if results.pose_landmarks:
                    mp_drawing.draw_landmarks(
                        frame, results.pose_landmarks, mp_pose.POSE_CONNECTIONS,
                        mp_drawing.DrawingSpec(color=(0, 255, 0), thickness=2, circle_radius=2),
                        mp_drawing.DrawingSpec(color=(0, 0, 255), thickness=2)
                    )
            
            ret, buffer = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
            if ret:
                yield (b'--frame\r\n'
                       b'Content-Type: image/jpeg\r\n\r\n' + buffer.tobytes() + b'\r\n')
        
        time.sleep(0.033)

async def scan_devices():
    """Scan for BLE devices"""
    try:
        devices = await bleak.BleakScanner.discover(timeout=15.0)
        device_list = [{'name': d.name or 'Unknown', 'address': d.address} for d in devices]
        
        target_device = None
        for d in devices:
            name_upper = (d.name or "").upper()
            if any(keyword in name_upper for keyword in ["WT", "BWT901", "WIT", "WITMOTION"]):
                target_device = d
                break
        
        return device_list, target_device
    except Exception as e:
        print(f"Scan error: {e}")
        return [], None
    
async def connect_to_device(device_address=None):
    """Connect to IMU device"""
    global device, loop
    
    try:
        if device_address:
            devices = await bleak.BleakScanner.discover(timeout=5.0)
            target_device = None
            for d in devices:
                if d.address.upper() == device_address.upper():
                    target_device = d
                    break
            if target_device is None:
                return
        else:
            _, target_device = await scan_devices()
            if target_device is None:
                return
        
        def connection_callback(connected, message):
            status = 'connected' if connected else 'error'
            emit_socketio('connection_status', {'status': status, 'message': message})
        
        device = DeviceModel(
            deviceName=target_device.name or "WiT IMU",
            BLEDevice=target_device,
            callback_method=device_callback,
            connection_callback=connection_callback
        )
        
        await device.openDevice()
    except Exception as e:
        print(f"Connection error: {e}")
        device = None

def run_async_loop(device_address=None):
    """Run asyncio event loop in separate thread"""
    global loop
    try:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop.run_until_complete(connect_to_device(device_address))
    except Exception as e:
        print(f"Async loop error: {e}")
    finally:
        if loop and not loop.is_closed():
            loop.close()
        loop = None

def emit_socketio(event, data):
    """Emit socketio event"""
    try:
        socketio.emit(event, data, namespace='/')
    except Exception as e:
        print(f"Error emitting {event}: {e}")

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
    return render_template('index.html')

@app.route('/video_feed')
def video_feed():
    return Response(generate_frames(), mimetype='multipart/x-mixed-replace; boundary=frame')

@socketio.on('connect')
def handle_connect():
    emit('connection_status', {'status': 'connected', 'message': 'Connected to server'})

@socketio.on('start_scan')
def handle_start_scan():
    global device_thread
    if device_thread is None or not device_thread.is_alive():
        device_thread = threading.Thread(target=run_async_loop, args=(None,), daemon=True)
        device_thread.start()
        emit('connection_status', {'status': 'scanning', 'message': 'Scanning for devices...'})

@socketio.on('connect_to_address')
def handle_connect_to_address(data):
    global device_thread
    device_address = data.get('address')
    if device_address and (device_thread is None or not device_thread.is_alive()):
        device_thread = threading.Thread(target=run_async_loop, args=(device_address,), daemon=True)
        device_thread.start()
        emit('connection_status', {'status': 'connecting', 'message': f'Connecting to {device_address}...'})

@socketio.on('disconnect_device')
def handle_disconnect_device():
    global device
    if device:
        device.closeDevice()
        device = None
    emit('connection_status', {'status': 'disconnected', 'message': 'Device disconnected'})

@socketio.on('start_recording')
def handle_start_recording():
    """Start video recording using Picamera2"""
    global recording_active, recording_file, camera, recording_process
    
    if recording_active:
        emit('recording_status', {'status': 'error', 'message': 'Recording already in progress'})
        return
    
    if camera is None:
        emit('recording_status', {'status': 'error', 'message': 'Camera not initialized'})
        return
    
    try:
        recording_active = True
        
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        recording_file = f"capture_{timestamp}.mp4"
        video_path = CAPTURE_DIR / recording_file
        
        # Stop preview and reconfigure camera for recording
        with camera_lock:
            camera.stop()
            time.sleep(0.3)
            
            # Configure for recording (higher resolution)
            video_config = camera.create_video_configuration(
                main={"size": (1280, 720)},
                controls={"FrameRate": 30}
            )
            camera.configure(video_config)
            camera.start()
            
            # Start recording - Picamera2 records to file directly
            from picamera2.encoders import H264Encoder
            encoder = H264Encoder()
            camera.start_recording(encoder, str(video_path))
        
        recording_process = encoder
        emit('recording_status', {'status': 'recording', 'video_file': recording_file})
    except Exception as e:
        recording_active = False
        emit('recording_status', {'status': 'error', 'message': str(e)})

@socketio.on('stop_recording')
def handle_stop_recording():
    """Stop recording and automatically process with MediaPipe"""
    global recording_active, recording_file, camera, recording_process
    
    try:
        if recording_process:
            with camera_lock:
                camera.stop_encoder()
                time.sleep(0.3)
                
                # Reconfigure back to preview mode
                preview_config = camera.create_video_configuration(
                    main={"size": (640, 480)},
                    controls={"FrameRate": 30}
                )
                camera.configure(preview_config)
                camera.start()
            
            recording_process = None
        
        recording_active = False
        
        video_path = CAPTURE_DIR / recording_file
        if video_path.exists() and video_path.stat().st_size > 0:
            emit('recording_status', {'status': 'stopped', 'video_file': recording_file})
            # Automatically process with MediaPipe
            process_video_automatically(recording_file)
        else:
            emit('recording_status', {'status': 'error', 'message': 'No video file created'})
    except Exception as e:
        recording_active = False
        emit('recording_status', {'status': 'error', 'message': str(e)})

@app.route('/download/<filename>')
def download_file(filename):
    try:
        file_path = CAPTURE_DIR / filename
        if file_path.exists():
            return send_file(str(file_path), as_attachment=True)
        return f"File not found: {filename}", 404
    except Exception as e:
        return f"Error: {str(e)}", 500

def cleanup():
    """Cleanup resources"""
    close_camera()
    if device:
        try:
            device.closeDevice()
        except:
            pass
    # Clean up async loop if running
    global loop
    if loop and not loop.is_closed():
        try:
            loop.call_soon_threadsafe(loop.stop)
        except:
            pass

if __name__ == '__main__':
    def signal_handler(sig, frame):
        """Handle shutdown signals gracefully"""
        print("\nShutting down...")
        cleanup()
        sys.exit(0)
    
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    init_camera()
    port = 8080
    print(f"Starting server on http://0.0.0.0:{port}")
    try:
        socketio.run(app, host='0.0.0.0', port=port, debug=False, allow_unsafe_werkzeug=True)
    finally:
        cleanup()
