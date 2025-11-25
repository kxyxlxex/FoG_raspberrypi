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

echo "== Creating/updating Python virtual environment at ${VENV_DIR} =="
# Note: We use command-line tools (libcamera-still, libcamera-vid) via subprocess,
# not Python libcamera bindings, so --system-site-packages is not needed.
# If you want to use system Python packages (like python3-opencv), uncomment:
# python3 -m venv --system-site-packages "${VENV_DIR}"
python3 -m venv "${VENV_DIR}"
# shellcheck disable=SC1090
source "${VENV_DIR}/bin/activate"

echo "== Upgrading pip =="
pip install --upgrade pip

echo "== Installing Python requirements =="
pip install -r "${PROJECT_ROOT}/requirements.txt"

echo "== Creating helper directories (captures/, models/) =="
mkdir -p "${PROJECT_ROOT}/captures" "${PROJECT_ROOT}/models"

echo ""
echo "== Verifying installation =="
echo "Checking Python version..."
python3 --version

echo "Checking installed packages..."
pip list | grep -E "(Flask|bleak|mediapipe|opencv)" || echo "Some packages may need to be installed"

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
echo "Note: If you encounter camera issues, ensure the camera is enabled:"
echo "  sudo raspi-config"
echo "  # Navigate to Interface Options > Camera > Enable"

