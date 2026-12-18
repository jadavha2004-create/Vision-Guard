#!/usr/bin/env bash
# FarmGuard AI — Automated Raspberry Pi 5 Setup Script
# Run from the repository root or pi5/ directory:
#   chmod +x pi5/scripts/setup_pi5.sh
#   ./pi5/scripts/setup_pi5.sh

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PI5_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

echo "=== FarmGuard AI — Raspberry Pi 5 Setup ==="
echo "Target directory: $PI5_DIR"

echo "[1/5] Installing system packages..."
sudo apt-get update
sudo apt-get install -y \
  python3-venv \
  python3-pip \
  v4l-utils \
  alsa-utils \
  libgl1 \
  libglib2.0-0 \
  libsdl2-mixer-2.0-0 \
  libsdl2-2.0-0

echo "[2/5] Granting current user serial & video group permissions..."
sudo usermod -aG dialout,video,audio "$USER"

echo "[3/5] Creating Python virtual environment & installing dependencies..."
cd "$PI5_DIR"
if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

echo "[4/5] Generating starter deterrent WAV audio files..."
python scripts/generate_deterrent_sounds.py

echo "[5/5] Verifying connected USB camera & serial devices..."
echo "--- USB devices ---"
lsusb || true
echo "--- Video nodes ---"
ls -l /dev/video* 2>/dev/null || echo "No /dev/video* detected (plug in LG VC23GA & open privacy cover)"
echo "--- Serial ports ---"
ls -l /dev/ttyUSB* /dev/ttyACM* 2>/dev/null || echo "No ESP32 serial port detected yet"

echo ""
echo "Setup complete!"
echo "IMPORTANT: Log out and log back in (or reboot) once so dialout/video/audio groups apply."
echo ""
echo "Quick test commands:"
echo "  cd \"$PI5_DIR\" && source .venv/bin/activate"
echo "  python scripts/test_camera.py"
echo "  python scripts/test_serial_relay.py"
echo "  python scripts/test_audio.py"
echo "  python -m farmguard.main --skip-warmup"
