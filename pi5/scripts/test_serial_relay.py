#!/usr/bin/env python3
"""Interactive bench test for ESP32 <-> Pi 5 USB Serial, HC-SR501 PIR & 12V LED Relay."""

from __future__ import annotations

import argparse
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from farmguard.config import load_config
from farmguard.serial_link import ESP32SerialLink


def main() -> int:
    parser = argparse.ArgumentParser(description="Test ESP32 serial link, PIR trigger, and relay.")
    parser.add_argument("--port", default=None, help="Explicit port, e.g. /dev/ttyUSB0 or COM3")
    parser.add_argument("--skip-warmup", action="store_true", help="Skip PIR 30s warmup")
    args = parser.parse_args()

    cfg = load_config()
    if args.port:
        cfg.serial.port = args.port

    link = ESP32SerialLink(cfg.serial, skip_warmup=args.skip_warmup)
    if not link.connect():
        print("Could not connect to ESP32. Check USB DATA cable and port permissions.")
        return 1

    print(f"Connected to ESP32 on {link.port_in_use} @ {cfg.serial.baudrate} baud.")
    print("Commands: on | off | status | ping | skip | quit")
    print("Incoming ESP32 messages (e.g. MOTION / CLEAR / RELAY:ON) will print live:\n")

    stop = threading.Event()

    def reader() -> None:
        while not stop.is_set():
            for msg in link.read_messages():
                print(f"  [ESP32 -> Pi] {msg}", flush=True)
            time.sleep(0.05)

    t = threading.Thread(target=reader, daemon=True)
    t.start()

    try:
        while True:
            cmd = input("cmd> ").strip().lower()
            if cmd in ("quit", "q", "exit"):
                break
            if cmd == "on":
                link.set_relay(True)
            elif cmd == "off":
                link.set_relay(False)
            elif cmd == "status":
                link.send_command("STATUS")
            elif cmd == "ping":
                link.ping()
            elif cmd == "skip":
                link.send_command("SKIP_WARMUP")
            elif cmd:
                print("Use: on | off | status | ping | skip | quit")
    except (KeyboardInterrupt, EOFError):
        pass
    finally:
        stop.set()
        link.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
