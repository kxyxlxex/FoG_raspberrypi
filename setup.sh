#!/usr/bin/env bash
#
# Bootstrap script for FoG_raspberrypi on a fresh Raspberry Pi.
# 1. Installs system dependencies (Bluetooth, libcamera, ffmpeg, etc.)
# 2. Sets up/updates a Python virtual environment
# 3. Installs project Python requirements
# 4. Creates helper folders used by pose_capture.py
#
# Usage:
#   chmod +x setup.sh
#   ./setup.sh
#

set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="${PROJECT_ROOT}/venv"

echo "== FoG Raspberry Pi setup =="
echo "Project root: ${PROJECT_ROOT}"

if [[ $EUID -ne 0 ]]; then
  echo "This script will use sudo for apt installs."
fi

echo "== Updating apt cache and installing system packages =="
sudo apt update
sudo apt install -y \
  python3 \
  python3-venv \
  python3-pip \
  bluetooth \
  bluez \
  libbluetooth-dev \
  libcamera-apps \
  python3-libcamera \
  libcamera-dev \
  libcamera-tools \
  ffmpeg \
  libopencv-dev \
  python3-opencv \
  libgstreamer1.0-dev \
  libgstreamer-plugins-base1.0-dev \
  libgtk-3-dev \
  libavcodec-dev \
  libavformat-dev \
  libswscale-dev \
  libv4l-dev \
  libxvidcore-dev \
  libx264-dev \
  libjpeg-dev \
  libpng-dev \
  libtiff-dev \
  libatlas-base-dev \
  gfortran \
  wget \
  curl

echo "== Updating libcamera packages (fixes pipeline errors) =="
# Upgrade all packages to get latest libcamera fixes
sudo apt upgrade -y
# Reinstall camera-related packages to ensure they're properly configured
sudo apt install --reinstall -y libcamera-apps python3-libcamera libcamera-dev libcamera-tools || echo "Note: Some libcamera packages may not be available on this system"

echo "== Creating/updating Python virtual environment at ${VENV_DIR} =="
# Note: We use picamera2 for fast camera preview and libcamera-vid for recording
# Use --system-site-packages to access system-installed libcamera module
python3 -m venv --system-site-packages "${VENV_DIR}"
# shellcheck disable=SC1090
source "${VENV_DIR}/bin/activate"

echo "== Upgrading pip =="
pip install --upgrade pip

echo "== Installing Python requirements =="
pip install -r "${PROJECT_ROOT}/requirements.txt"

echo "== Fixing simplejpeg numpy compatibility (rebuilding if needed) =="
# Force reinstall simplejpeg to ensure it's built against the venv's numpy version
# This fixes the "numpy.dtype size changed" binary incompatibility error
pip uninstall -y simplejpeg 2>/dev/null || true
pip install --no-cache-dir --force-reinstall simplejpeg

echo "== Creating helper directories (captures/, models/) =="
mkdir -p "${PROJECT_ROOT}/captures" "${PROJECT_ROOT}/models"

echo ""
echo "== Verifying installation =="
echo "Checking Python version..."
python3 --version

echo "Checking installed packages..."
pip list | grep -E "(Flask|bleak|mediapipe|opencv|picamera2|simplejpeg)" || echo "Some packages may need to be installed"

echo ""
echo "== Setup complete =="
echo ""
echo "Next steps:"
echo "  1. Activate the virtual environment:"
echo "     source venv/bin/activate"
echo ""
echo "  2. Start the IMU web server:"
echo "     python3 app.py"
echo ""
echo "  3. Or run pose capture standalone:"
echo "     python3 pose_capture.py --record-duration 8 --sample-name test"
echo ""
echo "Note: If you encounter camera pipeline errors (pisp/bcm2835):"
echo "  1. The setup script has already updated libcamera packages"
echo "     If errors persist, they are likely non-fatal warnings"
echo ""
echo "  2. Ensure the camera is enabled:"
echo "     sudo raspi-config"
echo "     # Navigate to Interface Options > Camera > Enable"
echo ""
echo "  3. The app now automatically handles camera conflicts by:"
echo "     - Suppressing known non-fatal pipeline errors"
echo "     - Setting libcamera logging environment variables"
echo "     - Killing other app.py processes on startup"
echo "     - Checking for processes using camera devices"
echo "     - Trying multiple camera configurations"
echo ""
echo "  4. Note: Pipeline errors are often non-fatal - the camera may still work"

