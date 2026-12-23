#!/usr/bin/env python3
"""Unified FarmGuard AI Controller + Web Dashboard (True Motion-Triggered Sleep/Wake).

Behavior:
  1. RESTING (Default & Boot):
       - LG VC23GA camera is CLOSED / released (camera LED off, ~0% CPU).
       - 12V LED fence lights (relay) are OFF.
       - Deterrent audio is OFF.
       - Web UI stays reachable at http://<pi-ip>:5000/ showing standby status,
         last alert photo, live serial/PIR state, and Laptop Audio controls.
  2. MOTION DETECTED (from ESP32 HC-SR501 PIR over USB Serial):
       - ESP32 snaps 12V Quick Lights ON immediately & sends "MOTION".
       - Pi 5 wakes LG VC23GA camera & runs live YOLOv8n detection.
       - If target animal verified:
           * Keeps 12V LED fence lights ON
           * Saves annotated snapshot -> logs/captures/latest_alert.jpg & events.csv
           * Sends ALERT:<ANIMAL>:<CONF>:<URL> to ESP32 (GSM SMS) & Telegram photo push
           * Plays animal-specific fear sound (browser laptop speakers + local audio if present)
           * Resets 30s sleep timer while motion or animal persists
  3. NO MOTION FOR 30 SECONDS (or 10s if no animal verified):
       - Stops deterrent audio
       - Sends LED_OFF + SLEEP to ESP32 (12V LED fence lights OFF)
       - Releases LG VC23GA camera (camera LED OFF)
       - Returns cleanly to RESTING mode
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2

from farmguard.audio import DeterrentAudioPlayer
from farmguard.camera import CameraController
from farmguard.config import load_config
from farmguard.detector import AnimalDetector, Detection
from farmguard.event_logger import EventLogger
from farmguard.notifier import AlertNotifier
from farmguard.serial_link import ESP32SerialLink

logger = logging.getLogger("farmguard.unified")

HTML_PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>FarmGuard AI — Motion-Triggered System</title>
  <style>
    body { margin: 0; font-family: system-ui, sans-serif; background: #0f172a; color: #e2e8f0; display: flex; flex-direction: column; align-items: center; min-height: 100vh; }
    header { width: 100%; max-width: 1000px; padding: 14px 18px; display: flex; justify-content: space-between; align-items: center; box-sizing: border-box; flex-wrap: wrap; gap: 10px; }
    h1 { margin: 0; font-size: 18px; color: #4ade80; letter-spacing: 0.4px; }
    .controls { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
    button { background: #1e293b; color: #e2e8f0; border: 1px solid #334155; padding: 7px 13px; border-radius: 8px; cursor: pointer; font-weight: 600; font-size: 13px; }
    button.active { background: #16a34a; border-color: #22c55e; color: #052e16; }
    button.warn { background: #b45309; border-color: #f59e0b; color: #fff; }
    button.danger { background: #dc2626; border-color: #ef4444; color: #fff; }
    .wrap { width: 100%; max-width: 1000px; padding: 0 18px 24px; box-sizing: border-box; }
    .badges { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 8px; margin-bottom: 12px; }
    .badge { background: #1e293b; border: 1px solid #334155; border-radius: 10px; padding: 10px 12px; }
    .badge .k { font-size: 11px; text-transform: uppercase; color: #94a3b8; letter-spacing: 0.5px; }
    .badge .v { font-size: 15px; font-weight: 700; margin-top: 3px; }
    .v.rest { color: #94a3b8; }
    .v.awake { color: #facc15; }
    .v.alert { color: #f87171; }
    .v.ok { color: #4ade80; }
    .stage { position: relative; width: 100%; aspect-ratio: 16 / 9; border-radius: 12px; border: 1px solid #334155; background: #020617; overflow: hidden; display: flex; align-items: center; justify-content: center; }
    .stage img { width: 100%; height: 100%; object-fit: contain; display: block; }
    .sleep-overlay { text-align: center; padding: 24px; color: #94a3b8; }
    .sleep-overlay h2 { margin: 0 0 8px; font-size: 22px; color: #cbd5e1; }
    .sleep-overlay p { margin: 4px 0; font-size: 14px; }
    .audio-bar { margin-top: 10px; font-size: 13px; color: #cbd5e1; padding: 9px 12px; border-radius: 8px; background: #1e293b; border: 1px solid #334155; }
    .audio-bar.playing { background: #450a0a; border-color: #ef4444; color: #fecaca; font-weight: 600; }
    .sound-panel { margin-top: 10px; display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
    .sound-panel span { font-size: 12px; color: #94a3b8; margin-right: 4px; }
    .sound-panel button { padding: 5px 10px; font-size: 12px; }
    .last-alert { margin-top: 14px; background: #1e293b; border: 1px solid #334155; border-radius: 10px; padding: 12px; display: flex; gap: 14px; align-items: center; flex-wrap: wrap; }
    .last-alert img { width: 220px; border-radius: 8px; border: 1px solid #475569; }
    .last-alert .meta { font-size: 13px; color: #cbd5e1; }
  </style>
</head>
<body>
  <header>
    <h1>FarmGuard AI — Motion-Triggered Protection</h1>
    <div class="controls">
      <button id="audioBtn" onclick="toggleAudio()">Laptop Audio: OFF</button>
      <button type="button" class="warn" onclick="triggerWake()">Simulate Motion</button>
      <button type="button" class="danger" onclick="forceSleep()">Sleep Now</button>
      <button type="button" onclick="stopSound()">Stop Sound</button>
    </div>
  </header>
  <div class="wrap">
    <div class="badges">
      <div class="badge"><div class="k">System Mode</div><div class="v rest" id="bMode">RESTING</div></div>
      <div class="badge"><div class="k">LG VC23GA Camera</div><div class="v rest" id="bCam">OFF (Sleeping)</div></div>
      <div class="badge"><div class="k">12V LED Lights</div><div class="v rest" id="bRelay">OFF</div></div>
      <div class="badge"><div class="k">ESP32 / PIR</div><div class="v" id="bEsp">Connecting...</div></div>
      <div class="badge"><div class="k">Sleep Countdown</div><div class="v" id="bTimer">—</div></div>
    </div>

    <div class="stage">
      <img id="stream" src="/stream.mjpg" alt="Live camera feed" style="display:none;">
      <div class="sleep-overlay" id="sleepBox">
        <h2>System in REST / SLEEP Mode</h2>
        <p>Camera, 12V LED fence lights, and speaker are <strong>OFF</strong>.</p>
        <p>Waiting for HC-SR501 PIR motion trigger (or click <strong>Simulate Motion</strong> to test).</p>
      </div>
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

    <div class="last-alert" id="lastAlertBox" style="display:none;">
      <img id="lastAlertImg" src="/latest_alert.jpg" alt="Last alert">
      <div class="meta" id="lastAlertMeta"></div>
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
    let audioEnabled = false;
    let soundMap = {};
    let currentAnimal = null;
    let testingManual = false;
    let lastAlertTs = '';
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
      setAudioBanner(msg || (audioEnabled ? 'Audio: armed — plays automatically when an animal is detected.' : 'Audio: muted — click "Laptop Audio: OFF" to enable automatic animal-specific deterrent sounds.'));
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
        setAudioBanner('Browser blocked playback — click "Laptop Audio" or any preview button again.');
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
          setAudioBanner('Audio: armed — plays automatically when an animal is detected.');
        }).catch(() => {
          player.volume = 1.0;
          setAudioBanner('Audio: armed — click any preview button once to unlock speakers.');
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
          setAudioBanner(audioEnabled ? 'Audio: armed — plays automatically when an animal is detected.' : 'Audio: muted');
        };
      } catch (e) {
        player.loop = true;
        testingManual = false;
      }
    }

    async function triggerWake() {
      await fetch('/trigger_motion', { method: 'POST' });
      refreshStatus();
    }

    async function forceSleep() {
      await fetch('/force_sleep', { method: 'POST' });
      refreshStatus();
    }

    async function refreshStatus() {
      try {
        const r = await fetch('/status.json');
        const s = await r.json();
        soundMap = s.sound_map || soundMap;

        const bMode = document.getElementById('bMode');
        bMode.textContent = s.mode;
        bMode.className = 'v ' + (s.mode === 'DETERRING' ? 'alert' : (s.mode === 'RESTING' ? 'rest' : 'awake'));

        const bCam = document.getElementById('bCam');
        bCam.textContent = s.camera_open ? `ON (${s.resolution}, ${s.fps.toFixed(1)} FPS)` : 'OFF (Sleeping)';
        bCam.className = 'v ' + (s.camera_open ? 'ok' : 'rest');

        const bRelay = document.getElementById('bRelay');
        bRelay.textContent = s.relay_on ? 'ON' : 'OFF';
        bRelay.className = 'v ' + (s.relay_on ? 'awake' : 'rest');

        const bEsp = document.getElementById('bEsp');
        bEsp.textContent = s.esp32_connected ? `Connected (GSM: ${s.gsm_ready ? 'OK' : 'NO'})` : 'Disconnected';
        bEsp.className = 'v ' + (s.esp32_connected ? 'ok' : 'alert');

        document.getElementById('bTimer').textContent = s.mode === 'RESTING' ? '—' : `${Math.max(0, Math.ceil(s.sleep_in_s))}s`;

        const img = document.getElementById('stream');
        const box = document.getElementById('sleepBox');
        if (s.camera_open) {
          if (img.style.display === 'none') {
            img.src = '/stream.mjpg?t=' + Date.now();
          }
          img.style.display = 'block';
          box.style.display = 'none';
        } else {
          img.style.display = 'none';
          box.style.display = 'block';
        }

        if (s.last_alert && s.last_alert.time) {
          document.getElementById('lastAlertBox').style.display = 'flex';
          if (s.last_alert.time !== lastAlertTs) {
            lastAlertTs = s.last_alert.time;
            document.getElementById('lastAlertImg').src = '/latest_alert.jpg?t=' + Date.now();
          }
          document.getElementById('lastAlertMeta').innerHTML =
            `<strong>Last Alert:</strong> ${s.last_alert.animal.toUpperCase()} (${s.last_alert.confidence}%)<br>` +
            `<strong>Time:</strong> ${s.last_alert.time}<br>` +
            `<strong>Photo Link:</strong> <a style="color:#4ade80" href="/latest_alert.jpg" target="_blank">/latest_alert.jpg</a>`;
        }

        if (audioEnabled && !testingManual) {
          if (s.mode === 'DETERRING' && s.active_animal) {
            playAnimal(s.active_animal);
          } else if (s.mode === 'RESTING' && currentAnimal) {
            stopSound('Audio: armed — no motion, system returned to REST.');
          } else if (s.mode !== 'DETERRING' && currentAnimal) {
            stopSound('Audio: armed — waiting for target animal.');
          }
        }
      } catch (e) {
        document.getElementById('bEsp').textContent = 'Offline';
      }
    }

    refreshStatus();
    setInterval(refreshStatus, 600);
  </script>
</body>
</html>
"""


class UnifiedSystem:
    """Single controller coordinating ESP32, LG VC23GA, YOLO, Audio, Alerts, and Web UI."""

    def __init__(self, port: int, no_motion_sleep_s: float) -> None:
        self.cfg = load_config()
        self.http_port = port
        self.deter_timeout_s = float(self.cfg.system.timeout_seconds)  # 30s
        self.no_animal_timeout_s = float(no_motion_sleep_s)             # e.g. 12s or 30s

        self.serial = ESP32SerialLink(
            self.cfg.serial,
            skip_warmup=self.cfg.system.skip_esp32_warmup,
        )
        self.camera = CameraController(self.cfg.camera)
        self.detector = AnimalDetector(
            self.cfg.detector,
            model_path=self.cfg.detector.resolved_model_path(),
        )
        self.audio = DeterrentAudioPlayer(
            self.cfg.audio,
            sounds_dir=self.cfg.audio.resolved_sounds_dir(),
        )
        self.snapshots_dir = self.cfg.system.resolved_snapshots_dir()
        self.latest_alert_path = self.snapshots_dir / "latest_alert.jpg"
        self.event_logger = EventLogger(
            logs_dir=self.cfg.system.resolved_logs_dir(),
            snapshots_dir=self.snapshots_dir,
            save_logs=self.cfg.system.save_logs,
            save_snapshots=self.cfg.system.save_snapshots,
            max_snapshots=self.cfg.system.max_snapshots,
        )
        self.notifier = AlertNotifier(
            self.cfg.alerts,
            latest_alert_path=self.latest_alert_path,
        )

        self.lock = threading.Lock()
        self.mode: str = "RESTING"  # RESTING | ACTIVE | DETERRING
        self.relay_on: bool = False
        self.gsm_ready: bool = False
        self.active_animal: Optional[str] = None
        self.last_motion_ts: float = 0.0
        self.last_keepalive_ts: float = 0.0
        self.last_alert_info: Dict[str, str] = {}
        self.latest_jpeg: Optional[bytes] = None
        self.latest_detections: List[Detection] = []
        self.fps: float = 0.0
        self.resolution: str = "—"
        self.running: bool = True

        # Wake / sleep commands from web UI buttons
        self._manual_wake = threading.Event()
        self._manual_sleep = threading.Event()

    def _wake_system(self, reason: str) -> None:
        now = time.monotonic()
        with self.lock:
            self.last_motion_ts = now
            was_resting = self.mode == "RESTING"
            if was_resting:
                self.mode = "ACTIVE"

        if was_resting:
            logger.info("WAKE (%s): Turning 12V LED lights ON & starting LG VC23GA camera...", reason)
            if not self.relay_on:
                self.serial.set_relay(True)
                self.relay_on = True
                self.last_keepalive_ts = now
            if not self.camera.is_open:
                self.camera.open()

    def _sleep_system(self, reason: str) -> None:
        logger.info("SLEEP (%s): Stopping audio, turning 12V LEDs OFF & releasing camera.", reason)
        self.audio.stop()
        if self.relay_on:
            self.serial.set_relay(False)
            self.relay_on = False
        self.serial.send_command("SLEEP")
        self.camera.release()
        self.event_logger.log_event(event_type="TIMEOUT_RESET", relay_state="OFF")

        with self.lock:
            self.mode = "RESTING"
            self.active_animal = None
            self.latest_detections = []
            self.latest_jpeg = None
            self.fps = 0.0
            self.resolution = "—"

    def _poll_serial(self) -> None:
        messages = self.serial.read_messages()
        for msg in messages:
            upper = msg.upper()
            if upper == "MOTION":
                self._wake_system("PIR")
            elif upper == "RELAY:ON":
                self.relay_on = True
            elif upper == "RELAY:OFF":
                self.relay_on = False
            elif upper.startswith("STATUS:"):
                if "GSM=1" in upper:
                    self.gsm_ready = True
                elif "GSM=0" in upper:
                    self.gsm_ready = False
                if "RELAY=ON" in upper:
                    self.relay_on = True
                elif "RELAY=OFF" in upper:
                    self.relay_on = False
            elif upper == "INFO:GSM_READY":
                self.gsm_ready = True
                logger.info("GSM module READY!")
            elif upper == "INFO:GSM_NO_RESPONSE":
                self.gsm_ready = False
                logger.warning("ESP32 reported GSM_NO_RESPONSE.")
            elif upper in ("READY", "PONG", "CLEAR"):
                pass
            else:
                logger.info("ESP32 <- %s", msg)

    def _handle_detections(self, frame, detections: List[Detection]) -> None:
        now = time.monotonic()
        top = detections[0]
        with self.lock:
            is_new = self.mode != "DETERRING" or self.active_animal != top.label
            self.mode = "DETERRING"
            self.active_animal = top.label
            self.last_motion_ts = now

        if not self.relay_on:
            self.serial.set_relay(True)
            self.relay_on = True
            self.last_keepalive_ts = now

        if is_new:
            logger.info("ANIMAL DETECTED: %s (%.1f%%)", top.label.upper(), top.confidence * 100.0)
            # Play local Pi audio if Bluetooth/USB speaker exists (browser plays automatically too)
            self.audio.play_for_animal(top.label)

            annotated = self.detector.annotate_frame(frame, detections)
            snap_path = self.event_logger.save_snapshot(annotated, top.label)
            self.event_logger.log_event(
                event_type="DETERRENT_TRIGGERED",
                detection=top,
                relay_state="ON",
                audio_label=top.label,
                snapshot_path=snap_path,
            )
            self.notifier.notify(
                animal=top.label,
                confidence=top.confidence,
                snapshot_path=snap_path,
                serial_link=self.serial,
            )
            with self.lock:
                self.last_alert_info = {
                    "animal": top.label,
                    "confidence": f"{top.confidence * 100.0:.0f}",
                    "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                }

    def run_loop(self) -> None:
        # Pre-load YOLO model once so waking on motion is instant!
        self.detector.load()
        self.serial.connect()
        logger.info("System armed in RESTING mode (camera OFF, lights OFF, waiting for PIR MOTION).")

        frame_count = 0
        cached_dets: List[Detection] = []
        t_prev = time.monotonic()
        fps_smooth = 0.0

        try:
            while self.running:
                self._poll_serial()

                if self._manual_sleep.is_set():
                    self._manual_sleep.clear()
                    if self.mode != "RESTING":
                        self._sleep_system("MANUAL")
                    continue

                if self._manual_wake.is_set():
                    self._manual_wake.clear()
                    self._wake_system("MANUAL")

                if self.mode == "RESTING":
                    # Keep camera completely released & CPU idle!
                    time.sleep(0.08)
                    continue

                now = time.monotonic()
                # Keep ESP32 60s failsafe alive while relay is ON
                if self.relay_on and (now - self.last_keepalive_ts >= self.cfg.serial.keepalive_interval_s):
                    self.serial.ping()
                    self.last_keepalive_ts = now

                timeout_s = self.deter_timeout_s if self.mode == "DETERRING" else self.no_animal_timeout_s
                if (now - self.last_motion_ts) >= timeout_s:
                    self._sleep_system(f"NO_MOTION_{int(timeout_s)}S")
                    cached_dets = []
                    frame_count = 0
                    continue

                frame = self.camera.capture_frame()
                if frame is None:
                    time.sleep(0.05)
                    continue

                frame_count += 1
                h, w = frame.shape[:2]

                # Run YOLO every 3rd frame for smooth video & responsive animal detection
                if frame_count % 3 == 1:
                    cached_dets = self.detector.detect(frame)
                    if cached_dets:
                        self._handle_detections(frame, cached_dets)

                output = self.detector.annotate_frame(frame, cached_dets) if cached_dets else frame
                ok, buf = cv2.imencode(".jpg", output, [cv2.IMWRITE_JPEG_QUALITY, 80])
                if ok:
                    t_now = time.monotonic()
                    dt = max(t_now - t_prev, 1e-4)
                    t_prev = t_now
                    fps_smooth = 0.85 * fps_smooth + 0.15 * (1.0 / dt) if fps_smooth else (1.0 / dt)
                    with self.lock:
                        self.latest_jpeg = buf.tobytes()
                        self.latest_detections = list(cached_dets)
                        self.fps = fps_smooth
                        self.resolution = f"{w}x{h}"
        finally:
            self._sleep_system("SHUTDOWN")
            self.audio.close()
            self.serial.close()

    def status_dict(self) -> dict:
        now = time.monotonic()
        with self.lock:
            timeout_s = self.deter_timeout_s if self.mode == "DETERRING" else self.no_animal_timeout_s
            sleep_in = max(0.0, timeout_s - (now - self.last_motion_ts)) if self.mode != "RESTING" else 0.0
            return {
                "mode": self.mode,
                "camera_open": self.camera.is_open,
                "relay_on": self.relay_on,
                "esp32_connected": self.serial.is_connected,
                "gsm_ready": self.gsm_ready,
                "active_animal": self.active_animal,
                "sleep_in_s": round(sleep_in, 1),
                "fps": round(self.fps, 1),
                "resolution": self.resolution,
                "sound_map": dict(self.cfg.audio.class_sounds),
                "detections": [
                    {"label": d.label, "confidence": round(d.confidence, 3)}
                    for d in self.latest_detections
                ],
                "last_alert": dict(self.last_alert_info),
            }


def make_handler(system: UnifiedSystem):
    sounds_dir = system.cfg.audio.resolved_sounds_dir()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html"):
                body = HTML_PAGE.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if path == "/status.json":
                payload = json.dumps(system.status_dict()).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return

            if path.startswith("/sounds/"):
                raw_name = urllib.parse.unquote(path[len("/sounds/") :])
                safe_name = Path(raw_name).name
                sound_path = sounds_dir / safe_name
                ext = sound_path.suffix.lower()
                if not sound_path.exists() or ext not in (".wav", ".mp3"):
                    self.send_error(404)
                    return
                mime = "audio/mpeg" if ext == ".mp3" else "audio/wav"
                data = sound_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", mime)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

            if path == "/latest_alert.jpg":
                if not system.latest_alert_path.exists():
                    self.send_error(404, "No alert image yet")
                    return
                data = system.latest_alert_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

            if path == "/snapshot.jpg":
                with system.lock:
                    data = system.latest_jpeg
                if data is None:
                    self.send_error(503, "Camera is sleeping")
                    return
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

            if path == "/stream.mjpg":
                self.send_response(200)
                self.send_header("Cache-Control", "no-store, private")
                self.send_header("Pragma", "no-cache")
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.end_headers()
                try:
                    last_sent = None
                    while system.running:
                        with system.lock:
                            data = system.latest_jpeg
                        if data is None or data is last_sent:
                            time.sleep(0.05)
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
            if path == "/trigger_motion":
                system._manual_wake.set()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"OK")
                return
            if path == "/force_sleep":
                system._manual_sleep.set()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"OK")
                return
            self.send_error(404)

    return Handler


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    parser = argparse.ArgumentParser(description="FarmGuard AI unified motion-triggered controller.")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--no-animal-sleep", type=float, default=30.0,
                        help="Seconds with no motion to return to rest when no animal was verified.")
    args = parser.parse_args()

    system = UnifiedSystem(port=args.port, no_motion_sleep_s=args.no_animal_sleep)
    worker = threading.Thread(target=system.run_loop, daemon=True)
    worker.start()

    server = ThreadingHTTPServer((args.host, args.port), make_handler(system))
    logger.info("Unified FarmGuard AI dashboard running at http://%s:%d/", args.host, args.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        system.running = False
        server.server_close()
        worker.join(timeout=3.0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
