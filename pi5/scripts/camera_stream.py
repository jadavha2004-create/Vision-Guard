#!/usr/bin/env python3
"""Lightweight live MJPEG camera + YOLO + browser laptop-speaker preview for FarmGuard AI.

Uses only Python stdlib + OpenCV (+ existing YOLO detector when toggled on).
Open http://<pi-ip>:5000/ in any browser on the same Wi-Fi network.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2

from farmguard.camera import CameraController
from farmguard.config import load_config
from farmguard.detector import AnimalDetector, Detection

HTML_PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>FarmGuard AI — Live Camera</title>
  <style>
    body { margin: 0; font-family: system-ui, sans-serif; background: #0f172a; color: #e2e8f0; display: flex; flex-direction: column; align-items: center; min-height: 100vh; }
    header { width: 100%; max-width: 980px; padding: 14px 18px; display: flex; justify-content: space-between; align-items: center; box-sizing: border-box; flex-wrap: wrap; gap: 10px; }
    h1 { margin: 0; font-size: 18px; color: #4ade80; letter-spacing: 0.4px; }
    .controls { display: flex; gap: 8px; align-items: center; font-size: 14px; flex-wrap: wrap; }
    button { background: #1e293b; color: #e2e8f0; border: 1px solid #334155; padding: 7px 13px; border-radius: 8px; cursor: pointer; font-weight: 600; }
    button.active { background: #16a34a; border-color: #22c55e; color: #052e16; }
    button.alert { background: #dc2626; border-color: #ef4444; color: #ffffff; }
    .frame-wrap { width: 100%; max-width: 980px; padding: 0 18px 20px; box-sizing: border-box; }
    img { width: 100%; border-radius: 12px; border: 1px solid #334155; background: #020617; display: block; }
    .status { font-size: 13px; color: #94a3b8; margin-top: 8px; display: flex; justify-content: space-between; flex-wrap: wrap; gap: 8px; }
    .audio-bar { margin-top: 8px; font-size: 13px; color: #cbd5e1; padding: 8px 12px; border-radius: 8px; background: #1e293b; border: 1px solid #334155; }
    .audio-bar.playing { background: #450a0a; border-color: #ef4444; color: #fecaca; font-weight: 600; }
    .sound-panel { margin-top: 10px; display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
    .sound-panel span { font-size: 12px; color: #94a3b8; margin-right: 4px; }
    .sound-panel button { padding: 5px 10px; font-size: 12px; }
  </style>
</head>
<body>
  <header>
    <h1>FarmGuard AI — LG VC23GA Live View</h1>
    <div class="controls">
      <button id="yoloBtn" onclick="toggleYolo()">YOLO: OFF</button>
      <button id="audioBtn" onclick="toggleAudio()">Laptop Audio: OFF</button>
      <button id="stopBtn" onclick="stopSound()">Stop Sound</button>
      <a href="/snapshot.jpg" target="_blank"><button type="button">Snapshot</button></a>
    </div>
  </header>
  <div class="frame-wrap">
    <img id="stream" src="/stream.mjpg" alt="Live camera feed">
    <div class="status">
      <span id="info">Loading status...</span>
      <span>Stream: /stream.mjpg</span>
    </div>
    <div class="audio-bar" id="audioStatus">Audio: muted — click "Laptop Audio: OFF" to enable automatic animal-specific deterrent sounds.</div>
    <div class="sound-panel">
      <span>Preview sound:</span>
      <button type="button" onclick="testAnimal('person')">Human (Restricted)</button>
      <button type="button" onclick="testAnimal('cow')">Cow</button>
      <button type="button" onclick="testAnimal('giraffe')">Giraffe</button>
      <button type="button" onclick="testAnimal('elephant')">Elephant</button>
      <button type="button" onclick="testAnimal('zebra')">Zebra</button>
      <button type="button" onclick="testAnimal('sheep')">Sheep</button>
      <button type="button" onclick="testAnimal('horse')">Horse</button>
      <button type="button" onclick="testAnimal('bird')">Bird</button>
      <button type="button" onclick="testAnimal('bear')">Bear</button>
      <button type="button" onclick="testAnimal('wild_boar')">Wild Boar*</button>
      <button type="button" onclick="testAnimal('monkey')">Monkey*</button>
      <button type="button" onclick="testAnimal('nilgai')">Nilgai*</button>
      <button type="button" onclick="testAnimal('deer')">Deer*</button>
      <button type="button" onclick="testAnimal('goat')">Goat*</button>
    </div>
  </div>
  <audio id="player" loop preload="none"></audio>
  <script>
    const SOUND_DESC = {
      person: 'Caution! Restricted farm area voice warning',
      cow: 'Tiger Growling',
      buffalo: 'Tiger Growling',
      nilgai: 'Tiger Growling',
      giraffe: 'Lion / Tiger Roaring',
      wild_boar: 'Tiger Roaring',
      elephant: 'Bee Buzzing',
      zebra: 'Cheetah / Big-Cat Growling',
      monkey: 'Hyena Laughing',
      rabbit: 'Hyena Laughing',
      rat: 'Hyena Laughing',
      dog: 'Hyena Laughing',
      sheep: 'Wolf Howling',
      goat: 'Wolf Howling',
      deer: 'Wolf Howling',
      horse: 'Bear Growling',
      porcupine: 'Bear Growling',
      bear: 'Tiger Roaring',
      bird: 'Eagle / Hawk Screeching',
      default: 'Two-tone farm security alarm'
    };
    let yoloOn = false;
    let audioEnabled = false;
    let soundMap = {};
    let currentAnimal = null;
    let testingManual = false;
    let lastDetectMs = 0;
    const HOLD_MS = 5000;
    const player = document.getElementById('player');

    function soundFileFor(label) {
      return soundMap[label] || soundMap['default'] || 'generic_alarm.wav';
    }

    function setAudioBanner(text, playing = false) {
      const el = document.getElementById('audioStatus');
      el.textContent = text;
      el.className = playing ? 'audio-bar playing' : 'audio-bar';
    }

    function stopSound(msg) {
      player.pause();
      player.currentTime = 0;
      player.loop = true;
      currentAnimal = null;
      testingManual = false;
      setAudioBanner(msg || (audioEnabled ? 'Audio: armed — waiting for target animal (show Cow, Giraffe, Dog, etc.)' : 'Audio: muted — click "Laptop Audio: OFF" to enable automatic animal-specific deterrent sounds.'));
    }

    async function playAnimal(label) {
      if (!audioEnabled) return;
      if (currentAnimal === label && !player.paused) return;
      const file = soundFileFor(label);
      const desc = SOUND_DESC[label] || SOUND_DESC.default;
      player.loop = true;
      player.src = '/sounds/' + encodeURIComponent(file);
      currentAnimal = label;
      try {
        await player.play();
        setAudioBanner(`DETERRING ${label.toUpperCase()} -> ${desc} (${file})`, true);
      } catch (e) {
        setAudioBanner('Audio blocked by browser — click "Laptop Audio" or any preview button again.');
      }
    }

    function toggleAudio() {
      audioEnabled = !audioEnabled;
      const btn = document.getElementById('audioBtn');
      btn.textContent = audioEnabled ? 'Laptop Audio: ON' : 'Laptop Audio: OFF';
      btn.className = audioEnabled ? 'active' : '';
      if (audioEnabled) {
        player.src = '/sounds/' + encodeURIComponent(soundFileFor('default'));
        player.volume = 0.01;
        player.play().then(() => {
          player.pause();
          player.currentTime = 0;
          player.volume = 1.0;
          setAudioBanner('Audio: armed — waiting for target animal (show Cow, Giraffe, Dog, etc.)');
        }).catch(() => {
          player.volume = 1.0;
          setAudioBanner('Audio: armed — click any animal preview button below to test speakers.');
        });
      } else {
        stopSound();
      }
    }

    async function testAnimal(label) {
      if (!audioEnabled) toggleAudio();
      const file = soundFileFor(label);
      const desc = SOUND_DESC[label] || SOUND_DESC.default;
      testingManual = true;
      currentAnimal = label;
      player.loop = false;
      player.src = '/sounds/' + encodeURIComponent(file);
      setAudioBanner(`PREVIEW ${label.toUpperCase()} -> ${desc} (${file})`, true);
      try {
        await player.play();
        player.onended = () => {
          player.loop = true;
          testingManual = false;
          currentAnimal = null;
          setAudioBanner(audioEnabled ? 'Audio: armed — waiting for target animal (show Cow, Giraffe, Dog, etc.)' : 'Audio: muted');
        };
      } catch (e) {
        player.loop = true;
        testingManual = false;
        setAudioBanner('Browser blocked playback — click the button again.');
      }
    }

    async function refreshStatus() {
      try {
        const r = await fetch('/status.json');
        const s = await r.json();
        yoloOn = s.yolo_enabled;
        soundMap = s.sound_map || soundMap;
        const btn = document.getElementById('yoloBtn');
        btn.textContent = yoloOn ? 'YOLO: ON' : 'YOLO: OFF';
        btn.className = yoloOn ? 'active' : '';

        const dets = s.detections || [];
        const detText = dets.length ? dets.map(d => `${d.label.toUpperCase()} (${(d.confidence*100).toFixed(0)}%)`).join(', ') : 'None';
        document.getElementById('info').textContent = `FPS: ${s.fps.toFixed(1)} | Resolution: ${s.resolution} | Detected: ${detText}`;

        if (audioEnabled && !testingManual) {
          if (dets.length > 0) {
            lastDetectMs = Date.now();
            playAnimal(dets[0].label);
          } else if (currentAnimal && (Date.now() - lastDetectMs) > HOLD_MS) {
            stopSound('Audio: armed — animal left frame, sound stopped.');
          }
        }
      } catch (e) {
        document.getElementById('info').textContent = 'Connecting...';
      }
    }

    async function toggleYolo() {
      await fetch('/toggle_yolo', { method: 'POST' });
      refreshStatus();
    }

    refreshStatus();
    setInterval(refreshStatus, 800);
  </script>
</body>
</html>
"""


class StreamState:
    def __init__(
        self,
        camera: CameraController,
        detector: Optional[AnimalDetector],
        yolo_enabled: bool,
        sounds_dir: Path,
        sound_map: Dict[str, str],
        latest_alert_path: Path,
    ) -> None:
        self.camera = camera
        self.detector = detector
        self.yolo_enabled = yolo_enabled
        self.sounds_dir = sounds_dir
        self.sound_map = sound_map
        self.latest_alert_path = latest_alert_path
        self.lock = threading.Lock()
        self.latest_jpeg: Optional[bytes] = None
        self.latest_detections: List[Detection] = []
        self.fps: float = 0.0
        self.resolution: str = "unknown"
        self.running: bool = True


def capture_loop(state: StreamState, quality: int, detect_every: int) -> None:
    if not state.camera.open():
        print("ERROR: Could not open LG VC23GA camera.", file=sys.stderr, flush=True)
        state.running = False
        return

    frame_count = 0
    cached_dets: List[Detection] = []
    t_prev = time.monotonic()
    fps_smooth = 0.0

    try:
        while state.running:
            frame = state.camera.capture_frame()
            if frame is None:
                time.sleep(0.05)
                continue

            frame_count += 1
            h, w = frame.shape[:2]

            if state.yolo_enabled and state.detector is not None:
                if frame_count % detect_every == 1:
                    cached_dets = state.detector.detect(frame)
                output = state.detector.annotate_frame(frame, cached_dets) if cached_dets else frame
            else:
                cached_dets = []
                output = frame

            ok, buf = cv2.imencode(".jpg", output, [cv2.IMWRITE_JPEG_QUALITY, quality])
            if ok:
                jpg_bytes = buf.tobytes()
                if cached_dets and frame_count % detect_every == 1:
                    try:
                        state.latest_alert_path.parent.mkdir(parents=True, exist_ok=True)
                        state.latest_alert_path.write_bytes(jpg_bytes)
                    except Exception:
                        pass
                now = time.monotonic()
                dt = max(now - t_prev, 1e-4)
                t_prev = now
                fps_smooth = 0.85 * fps_smooth + 0.15 * (1.0 / dt) if fps_smooth else (1.0 / dt)
                with state.lock:
                    state.latest_jpeg = jpg_bytes
                    state.latest_detections = list(cached_dets)
                    state.fps = fps_smooth
                    state.resolution = f"{w}x{h}"
    finally:
        state.camera.release()


def make_handler(state: StreamState):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path == "/" or path == "/index.html":
                body = HTML_PAGE.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if path.startswith("/sounds/"):
                import urllib.parse

                raw_name = urllib.parse.unquote(path[len("/sounds/") :])
                safe_name = Path(raw_name).name
                sound_path = state.sounds_dir / safe_name
                ext = sound_path.suffix.lower()
                if not sound_path.exists() or ext not in (".wav", ".mp3"):
                    self.send_error(404, "Sound file not found")
                    return
                mime = "audio/mpeg" if ext == ".mp3" else "audio/wav"
                data = sound_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", mime)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Accept-Ranges", "bytes")
                self.end_headers()
                self.wfile.write(data)
                return

            if path == "/snapshot.jpg":
                with state.lock:
                    data = state.latest_jpeg
                if data is None:
                    self.send_error(503, "Camera warming up")
                    return
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

            if path == "/latest_alert.jpg":
                if not state.latest_alert_path.exists():
                    with state.lock:
                        fallback = state.latest_jpeg
                    if fallback is None:
                        self.send_error(404, "No alert image captured yet")
                        return
                    data = fallback
                else:
                    data = state.latest_alert_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

            if path == "/status.json":
                with state.lock:
                    payload = json.dumps(
                        {
                            "fps": round(state.fps, 1),
                            "resolution": state.resolution,
                            "yolo_enabled": state.yolo_enabled,
                            "sound_map": state.sound_map,
                            "detections": [
                                {"label": d.label, "confidence": round(d.confidence, 3)}
                                for d in state.latest_detections
                            ],
                        }
                    ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return

            if path == "/stream.mjpg":
                self.send_response(200)
                self.send_header("Cache-Control", "no-store, private")
                self.send_header("Pragma", "no-cache")
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.end_headers()
                try:
                    last_sent = None
                    while state.running:
                        with state.lock:
                            data = state.latest_jpeg
                        if data is None or data is last_sent:
                            time.sleep(0.02)
                            continue
                        last_sent = data
                        self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\n")
                        self.wfile.write(f"Content-Length: {len(data)}\r\n\r\n".encode("ascii"))
                        self.wfile.write(data)
                        self.wfile.write(b"\r\n")
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    return
                return

            self.send_error(404)

        def do_POST(self) -> None:
            path = self.path.split("?", 1)[0]
            if path == "/toggle_yolo":
                if state.detector is not None and not state.yolo_enabled:
                    state.detector.load()
                state.yolo_enabled = not state.yolo_enabled
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(f'{{"yolo_enabled":{str(state.yolo_enabled).lower()}}}'.encode("utf-8"))
                return
            self.send_error(404)

    return Handler


def main() -> int:
    parser = argparse.ArgumentParser(description="FarmGuard AI live MJPEG camera preview.")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--quality", type=int, default=80)
    parser.add_argument("--yolo", action="store_true", help="Start with YOLO detection enabled")
    parser.add_argument("--detect-every", type=int, default=3, help="Run YOLO every Nth frame")
    args = parser.parse_args()

    cfg = load_config()
    camera = CameraController(cfg.camera)
    detector = AnimalDetector(cfg.detector, model_path=cfg.detector.resolved_model_path())
    if args.yolo:
        detector.load()

    state = StreamState(
        camera=camera,
        detector=detector,
        yolo_enabled=args.yolo,
        sounds_dir=cfg.audio.resolved_sounds_dir(),
        sound_map=dict(cfg.audio.class_sounds),
        latest_alert_path=cfg.system.resolved_snapshots_dir() / "latest_alert.jpg",
    )
    t = threading.Thread(target=capture_loop, args=(state, args.quality, max(1, args.detect_every)), daemon=True)
    t.start()

    for _ in range(40):
        if state.latest_jpeg is not None or not state.running:
            break
        time.sleep(0.1)

    server = ThreadingHTTPServer((args.host, args.port), make_handler(state))
    print(f"Live camera preview running at http://{args.host}:{args.port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        state.running = False
        server.server_close()
        t.join(timeout=2.0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
