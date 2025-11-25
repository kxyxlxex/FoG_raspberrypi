# WiT IMU Bluetooth Data Visualization

A web-based real-time visualization system for WiT Motion BWT901BLE5.0 IMU devices running on Raspberry Pi.

## Features

- **Real-time Data Streaming**: Connect to WiT IMU via Bluetooth Low Energy (BLE)
- **Comprehensive Data Visualization**: Display accelerometer, gyroscope, Euler angles, magnetic field, and quaternion data
- **Interactive Web Interface**: Modern, responsive web UI with real-time charts
- **Multiple Data Streams**: Simultaneously visualize all IMU sensor data

## Hardware Requirements

- Raspberry Pi (any model with Bluetooth support)
- WiT Motion BWT901BLE5.0 IMU device
- Internet connection (for initial package installation)

## Software Requirements

- Python 3.7 or higher
- Bluetooth support enabled on Raspberry Pi
- pip (Python package manager)

## Installation

1. **Clone or download this repository** to your Raspberry Pi

2. **Install system dependencies** (if not already installed):
   ```bash
   sudo apt-get update
   sudo apt-get install -y python3-pip python3-venv bluetooth bluez
   ```

3. **Virtual environment is already set up!** The `venv/` directory contains all dependencies.

   If you need to recreate it or install dependencies manually:
   ```bash
   python3 -m venv venv
   source venv/bin/activate
   pip install -r requirements.txt
   ```

## Usage

1. **Make sure your WiT IMU device is powered on** and in range of your Raspberry Pi

2. **Activate the virtual environment and start the web server**:
   
   **Option 1: Using the run script (easiest)**:
   ```bash
   ./run.sh
   ```
   
   **Option 2: Manual activation**:
   ```bash
   source venv/bin/activate
   python3 app.py
   ```

3. **Initial setup (optional helper script)**:

   ```bash
   chmod +x setup.sh
   ./setup.sh
   # the script installs system packages, builds venv/, installs Python deps,
   # and creates captures/ + models/ directories.
   ```

   If you prefer manual steps, skip the script and follow the commands below.

4. **Open your web browser** and navigate to:
   ```
   http://<raspberry-pi-ip-address>:8080
   ```
   Or if accessing from the Raspberry Pi itself:
   ```
   http://localhost:8080
   ```
   
   **Note:** Port 8080 is used instead of 5000 to avoid conflicts with macOS AirPlay Receiver.

5. **Click "Connect to Device"** button on the web interface

6. The system will automatically scan for and connect to your WiT IMU device

7. **View real-time data** in the various charts and data displays

## Pose Capture & MediaPipe Processing

If you also want to collect video with the Pi Camera module and run MediaPipe Pose
Landmarker locally (inspired by the official sample app [1]), use the standalone
`pose_capture.py` utility:

### Prerequisites

```bash
sudo apt update
sudo apt install -y libcamera-apps ffmpeg
source venv/bin/activate
pip install -r requirements.txt  # installs mediapipe + opencv
```

### Record + Analyze in one step

```bash
python3 pose_capture.py \
  --record-duration 8 \
  --sample-name livingroom_demo
```

- Records 8 seconds of 1280x720 video via `libcamera-vid`
- Saves the clip at `captures/livingroom_demo.mp4`
- Downloads (once) the MediaPipe `pose_landmarker_lite.task` model to `models/`
- Runs pose inference frame-by-frame and writes JSON results to
  `captures/livingroom_demo_pose.json`

### Analyze an existing clip

```bash
python3 pose_capture.py --skip-record \
  --video-path /path/to/clip.mp4 \
  --results-path /tmp/clip_pose.json
```

Each JSON entry contains `frame_index`, `timestamp_ms`, and the 33 pose landmarks per
frame (x/y/z coordinates). You can limit processing time with `--max-frames 120` for
quick smoke tests.

[1]: https://github.com/google-ai-edge/mediapipe-samples/tree/main/examples/pose_landmarker/ios

## Web Interface

The web interface displays:

- **Accelerometer (g)**: X, Y, Z acceleration values
- **Gyroscope (°/s)**: Angular velocity around X, Y, Z axes
- **Euler Angles (°)**: Roll, Pitch, Yaw orientation angles
- **Magnetic Field (μT)**: X, Y, Z magnetic field strength
- **Quaternion**: W, X, Y, Z quaternion values for orientation

Each sensor has:
- A real-time line chart showing the last 50 data points
- Current numerical values displayed below the chart

## Troubleshooting

### NumPy Binary Incompatibility Error

If you see an error like:
```
ValueError: numpy.dtype size changed, may indicate binary incompatibility. 
Expected 96 from C header, got 88 from PyObject
```

This occurs when `simplejpeg` was compiled against a different numpy version than what's currently installed. To fix it:

1. **Activate your virtual environment:**
   ```bash
   source venv/bin/activate
   ```

2. **Reinstall simplejpeg to rebuild it against the current numpy:**
   ```bash
   pip uninstall -y simplejpeg
   pip install --no-cache-dir --force-reinstall simplejpeg
   ```

3. **Or run the setup script again** (which now handles this automatically):
   ```bash
   ./setup.sh
   ```

The root cause is that `simplejpeg` contains C extensions that must match the numpy version. When numpy is upgraded, these extensions need to be rebuilt.

### Device Not Found
- Ensure the WiT IMU is powered on
- Check that Bluetooth is enabled on your Raspberry Pi: `sudo systemctl status bluetooth`
- Make sure the device is within range (typically 10 meters)
- Try restarting the Bluetooth service: `sudo systemctl restart bluetooth`

### Connection Issues
- Check that no other application is using the Bluetooth device
- Ensure you have proper permissions (may need to run with `sudo` on some systems)
- Verify the device name contains "WT" or "BWT901" (check device_model.py for scanning logic)

### Web Interface Not Loading / Cannot Connect to Pi
- **Check that the Flask server is running**:
  ```bash
  ps aux | grep app.py
  ```
  If not running, start it:
  ```bash
  source venv/bin/activate
  python3 app.py
  ```

- **Verify the Raspberry Pi's IP address**:
  ```bash
  hostname -I
  ```
  Use this IP address to connect: `http://<ip-address>:8080`

- **Check firewall settings**:
  ```bash
  sudo ufw status
  ```
  If firewall is active, allow port 8080:
  ```bash
  sudo ufw allow 8080/tcp
  sudo ufw reload
  ```

- **Test local connection first** (on the Pi):
  ```bash
  curl http://localhost:8080
  ```
  If this works but external connection doesn't, it's likely a firewall or network issue.

- **Common issues**:
  - Both devices must be on the same network (WiFi or Ethernet)
  - Router AP isolation may prevent device-to-device communication
  - Your computer's firewall may be blocking the connection
  - Try connecting via Ethernet instead of WiFi for more reliable connection

## Project Structure

```
FoG_raspberrypi/
├── app.py                 # Flask web server with WebSocket support
├── device_model.py        # WiT IMU BLE device communication class
├── templates/
│   └── index.html        # Web interface with charts
├── requirements.txt      # Python dependencies
└── README.md            # This file
```

## Technical Details

- **Backend**: Flask with Flask-SocketIO for WebSocket communication
- **Frontend**: HTML5, CSS3, JavaScript with Chart.js for visualization
- **BLE Communication**: Uses `bleak` library for Bluetooth Low Energy
- **Data Protocol**: Implements WiT Motion's proprietary BLE protocol

## License

This project uses code from the [WITMOTION/WitBluetooth_BWT901BLE5_0](https://github.com/WITMOTION/WitBluetooth_BWT901BLE5_0) repository for device communication.

## References

- [WiT Motion BWT901BLE5.0 SDK](https://github.com/WITMOTION/WitBluetooth_BWT901BLE5_0)
- [Bleak Documentation](https://bleak.readthedocs.io/)
- [Flask-SocketIO Documentation](https://flask-socketio.readthedocs.io/)
