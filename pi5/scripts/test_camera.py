#!/usr/bin/env python3
"""Bench test script for the LG VC23GA USB camera on Raspberry Pi 5 / Windows."""

from __future__ import annotations

import argparse
import platform
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from farmguard.camera import CameraController
from farmguard.config import load_config


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify LG VC23GA USB webcam capture.")
    parser.add_argument("--source", default=None, help="Camera index or /dev/video0 (overrides config)")
    parser.add_argument("--save", default="camera_test.jpg", help="Output snapshot filename")
    args = parser.parse_args()

    if platform.system().lower() == "linux":
        print("--- Checking V4L2 devices ---")
        subprocess.run(["v4l2-ctl", "--list-devices"], check=False)

    cfg = load_config()
    if args.source is not None:
        cfg.camera.source = int(args.source) if args.source.isdigit() else args.source

    cam = CameraController(cfg.camera)
    print(f"\nOpening camera source={cfg.camera.source} ({cfg.camera.width}x{cfg.camera.height})...")
    if not cam.open():
        print("FAILED to open camera. Verify USB cable and slide open the LG VC23GA privacy cover.")
        return 1

    frame = cam.capture_frame()
    cam.release()

    if frame is None:
        print("FAILED to capture frame.")
        return 1

    import cv2

    out_path = Path(args.save).resolve()
    cv2.imwrite(str(out_path), frame)
    print(f"SUCCESS! Captured frame {frame.shape[1]}x{frame.shape[0]} -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
