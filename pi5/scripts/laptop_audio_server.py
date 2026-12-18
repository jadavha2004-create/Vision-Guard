#!/usr/bin/env python3
"""Windows Laptop Speaker Receiver for FarmGuard AI (stdlib only — zero pip deps).

Run on your Windows laptop:
    python pi5/scripts/laptop_audio_server.py

Then run FarmGuard AI on the Raspberry Pi 5 with:
    python -m farmguard.main --audio-url http://<LAPTOP_IP>:5005
"""

from __future__ import annotations

import argparse
import urllib.parse
import winsound
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SOUNDS_DIR = Path(__file__).resolve().parent.parent / "sounds"

CLASS_SOUNDS = {
    "cow": "cow_deterrent.wav",
    "sheep": "sheep_deterrent.wav",
    "goat": "goat_deterrent.wav",
    "horse": "horse_deterrent.wav",
    "dog": "dog_deterrent.wav",
    "bear": "bear_deterrent.wav",
    "elephant": "elephant_deterrent.wav",
    "zebra": "zebra_deterrent.wav",
    "giraffe": "giraffe_deterrent.wav",
    "bird": "bird_deterrent.wav",
    "wild_boar": "wild_boar_deterrent.wav",
    "default": "generic_alarm.wav",
}


def make_handler(sounds_dir: Path):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:  # noqa: A002
            print(f"[LAPTOP AUDIO] {format % args}", flush=True)

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path == "/play":
                params = urllib.parse.parse_qs(parsed.query)
                animal = (params.get("animal", ["default"])[0]).strip().lower()
                loop = params.get("loop", ["1"])[0] not in ("0", "false", "no")
                filename = CLASS_SOUNDS.get(animal, CLASS_SOUNDS["default"])
                wav_path = sounds_dir / filename
                if not wav_path.exists():
                    wav_path = sounds_dir / CLASS_SOUNDS["default"]
                if not wav_path.exists():
                    self.send_error(404, f"Missing WAV: {wav_path}")
                    return

                flags = winsound.SND_FILENAME | winsound.SND_ASYNC
                if loop:
                    flags |= winsound.SND_LOOP
                winsound.PlaySound(str(wav_path), flags)
                print(f"Playing '{animal}' -> {wav_path.name} (loop={loop})", flush=True)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"OK")
                return

            if parsed.path == "/stop":
                winsound.PlaySound(None, winsound.SND_PURGE)
                print("Stopped playback.", flush=True)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"STOPPED")
                return

            self.send_error(404)

        def do_GET(self) -> None:
            if self.path == "/health":
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"OK")
                return
            self.send_error(404)

    return Handler


def main() -> int:
    parser = argparse.ArgumentParser(description="Windows laptop speaker server for FarmGuard AI.")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=5005)
    parser.add_argument("--sounds-dir", type=Path, default=SOUNDS_DIR)
    args = parser.parse_args()

    server = ThreadingHTTPServer((args.host, args.port), make_handler(args.sounds_dir))
    print(f"FarmGuard Laptop Audio Server listening on http://{args.host}:{args.port}", flush=True)
    print(f"Serving sounds from: {args.sounds_dir}", flush=True)
    print("Press Ctrl+C to stop.\n", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        winsound.PlaySound(None, winsound.SND_PURGE)
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
