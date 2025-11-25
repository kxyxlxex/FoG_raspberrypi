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
  python3 python3-venv python3-pip \
  bluetooth bluez \
  libbluetooth-dev \
  libcamera-apps \
  ffmpeg

echo "== Creating/updating Python virtual environment at ${VENV_DIR} =="
python3 -m venv "${VENV_DIR}"
# shellcheck disable=SC1090
source "${VENV_DIR}/bin/activate"

echo "== Upgrading pip =="
pip install --upgrade pip

echo "== Installing Python requirements =="
pip install -r "${PROJECT_ROOT}/requirements.txt"

echo "== Creating helper directories (captures/, models/) =="
mkdir -p "${PROJECT_ROOT}/captures" "${PROJECT_ROOT}/models"

echo "== Setup complete =="
echo "Next steps:"
echo "  source venv/bin/activate"
echo "  python3 app.py            # start IMU web server"
echo "  python3 pose_capture.py   # record + pose analysis"

