import warnings
import sys
import os
import time
import signal
import threading
import asyncio
import subprocess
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

from flask import Flask, render_template, Response, jsonify, request
import cv2
import numpy as np
from picamera2 import Picamera2
import bleak
from collections import deque
from datetime import datetime
from imu_handler import IMUDevice

app = Flask(__name__)

# Camera and MediaPipe
camera = None
mp_pose = mp.solutions.pose
pose = mp_pose.Pose(
    static_image_mode=False,
    model_complexity=1,
    enable_segmentation=False,
    min_detection_confidence=0.5,
    min_tracking_confidence=0.5
)
mp_drawing = mp.solutions.drawing_utils
camera_lock = threading.Lock()

# IMU device
imu_device = None
imu_data = {'accel': {'x': 0.0, 'y': 0.0, 'z': 0.0}, 'gyro': {'x': 0.0, 'y': 0.0, 'z': 0.0}}
imu_history = {
    'accel': {'x': deque(maxlen=200), 'y': deque(maxlen=200), 'z': deque(maxlen=200)},
    'gyro': {'x': deque(maxlen=200), 'y': deque(maxlen=200), 'z': deque(maxlen=200)},
    'timestamps': deque(maxlen=200)
}
loop = None
loop_thread = None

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
    
    # Check if app is already running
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
    
    try:
        # Simple initialization like the working test
        print("Initializing camera...")
        camera = Picamera2()
        
        # Try configurations in order
        configs = [
            lambda: camera.create_video_configuration(
                main={"size": (640, 480), "format": "RGB888"},
                controls={"FrameRate": 30}
            ),
            lambda: camera.create_video_configuration(
                main={"size": (640, 480), "format": "XRGB8888"},
                controls={"FrameRate": 30}
            ),
            lambda: camera.create_video_configuration(
                main={"size": (640, 480)},
                controls={"FrameRate": 30}
            ),
            lambda: camera.create_video_configuration(),
        ]
        
        for config_func in configs:
            try:
                video_config = config_func()
                camera.configure(video_config)
                camera.start()
                print("Camera initialized successfully")
                return
            except Exception as e:
                print(f"Config failed: {e}")
                continue  # Try next config
        
        # All configs failed
        print("All camera configurations failed")
        close_camera()
        camera = None
        
    except Exception as e:
        print(f"Camera initialization error: {e}")
        import traceback
        traceback.print_exc()
        close_camera()
        camera = None

def generate_frames():
    """Generate video frames with MediaPipe pose landmarks"""
    global camera, pose, mp_drawing
    
    while True:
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

def imu_callback(device):
    """Callback when IMU data is received"""
    global imu_data, imu_history
    timestamp = datetime.now().timestamp()
    
    imu_data = {
        'accel': {
            'x': device.get('AccX') or 0.0,
            'y': device.get('AccY') or 0.0,
            'z': device.get('AccZ') or 0.0
        },
        'gyro': {
            'x': device.get('AsX') or 0.0,
            'y': device.get('AsY') or 0.0,
            'z': device.get('AsZ') or 0.0
        }
    }
    
    imu_history['accel']['x'].append(imu_data['accel']['x'])
    imu_history['accel']['y'].append(imu_data['accel']['y'])
    imu_history['accel']['z'].append(imu_data['accel']['z'])
    imu_history['gyro']['x'].append(imu_data['gyro']['x'])
    imu_history['gyro']['y'].append(imu_data['gyro']['y'])
    imu_history['gyro']['z'].append(imu_data['gyro']['z'])
    imu_history['timestamps'].append(timestamp)

def run_async_loop():
    """Run asyncio event loop in separate thread"""
    global loop
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    loop.run_forever()

def start_loop():
    """Start async loop in background thread"""
    global loop_thread
    if loop_thread is None or not loop_thread.is_alive():
        loop_thread = threading.Thread(target=run_async_loop, daemon=True)
        loop_thread.start()

def is_imu_connected():
    """Check if IMU device is connected"""
    return imu_device is not None and imu_device.is_open and imu_device.is_connected

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/video_feed')
def video_feed():
    return Response(generate_frames(), mimetype='multipart/x-mixed-replace; boundary=frame')

@app.route('/api/imu-data')
def get_imu_data():
    """Get latest IMU data"""
    global imu_data, imu_history
    
    if is_imu_connected():
        return jsonify({
            'latest': imu_data,
            'history': {
                'accel': {
                    'x': list(imu_history['accel']['x']),
                    'y': list(imu_history['accel']['y']),
                    'z': list(imu_history['accel']['z'])
                },
                'gyro': {
                    'x': list(imu_history['gyro']['x']),
                    'y': list(imu_history['gyro']['y']),
                    'z': list(imu_history['gyro']['z'])
                },
                'timestamps': list(imu_history['timestamps'])
            }
        })
    else:
        return jsonify({
            'latest': {'accel': {'x': 0, 'y': 0, 'z': 0}, 'gyro': {'x': 0, 'y': 0, 'z': 0}},
            'history': {'accel': {'x': [], 'y': [], 'z': []}, 'gyro': {'x': [], 'y': [], 'z': []}, 'timestamps': []}
        })

@app.route('/api/imu/scan', methods=['GET'])
def scan_imu():
    """Scan for Bluetooth IMU devices"""
    async def _scan():
        try:
            devices = await bleak.BleakScanner.discover(timeout=10.0)
            found = []
            for d in devices:
                if d.name:
                    name_upper = d.name.upper()
                    if any(keyword in name_upper for keyword in ["WT", "WIT", "BWT", "WITMOTION"]):
                        found.append({'name': d.name, 'address': d.address})
            return found
        except Exception as e:
            print(f"Scan error: {e}")
            return []
    
    start_loop()
    devices = asyncio.run_coroutine_threadsafe(_scan(), loop).result(timeout=15)
    return jsonify({'devices': devices})

@app.route('/api/imu/connect', methods=['POST'])
def connect_imu():
    """Connect to IMU device"""
    global imu_device, loop
    
    data = request.json
    mac_address = data.get('address')
    
    if not mac_address:
        return jsonify({'error': 'MAC address required'}), 400
    
    async def _connect():
        global imu_device
        try:
            ble_device = await bleak.BleakScanner.find_device_by_address(mac_address, timeout=20)
            if ble_device:
                imu_device = IMUDevice("IMU1", ble_device, imu_callback)
                await imu_device.connect()
                
                for attempt in range(10):
                    await asyncio.sleep(0.5)
                    if is_imu_connected():
                        return {'success': True, 'message': 'Connected'}
                
                return {'success': False, 'message': 'Connection timeout'}
            else:
                return {'success': False, 'message': 'Device not found'}
        except Exception as e:
            return {'success': False, 'message': str(e)}
    
    start_loop()
    result = asyncio.run_coroutine_threadsafe(_connect(), loop).result(timeout=20)
    return jsonify(result)

@app.route('/api/imu/disconnect', methods=['POST'])
def disconnect_imu():
    """Disconnect from IMU device"""
    global imu_device, imu_history, loop
    
    if imu_device:
        async def _disconnect():
            await imu_device.disconnect()
        
        start_loop()
        asyncio.run_coroutine_threadsafe(_disconnect(), loop).result(timeout=5)
        imu_device = None
        for key in imu_history:
            if isinstance(imu_history[key], deque):
                imu_history[key].clear()
        return jsonify({'success': True, 'message': 'Disconnected'})
    else:
        return jsonify({'success': False, 'message': 'Not connected'})

@app.route('/api/imu/status', methods=['GET'])
def imu_status():
    """Get IMU connection status"""
    connected = is_imu_connected()
    return jsonify({
        'connected': connected,
        'device': imu_device.device_name if connected and imu_device else None
    })

def cleanup():
    """Cleanup resources"""
    close_camera()
    if imu_device:
        async def _disconnect():
            await imu_device.disconnect()
        if loop:
            try:
                asyncio.run_coroutine_threadsafe(_disconnect(), loop).result(timeout=5)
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
    start_loop()
    try:
        # Disable reloader to avoid termios error in some environments
        app.run(host='0.0.0.0', port=5000, debug=True, use_reloader=False)
    finally:
        cleanup()
