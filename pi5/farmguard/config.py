"""Typed configuration loader for FarmGuard AI."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Union

import yaml

BASE_DIR = Path(__file__).resolve().parent.parent


@dataclass
class SerialConfig:
    port: str = "auto"
    baudrate: int = 115200
    timeout: float = 0.2
    reconnect_interval_s: float = 3.0
    keepalive_interval_s: float = 15.0


@dataclass
class CameraConfig:
    source: Union[int, str] = 0
    width: int = 1280
    height: int = 720
    fps: int = 30
    use_mjpg: bool = True
    warmup_frames: int = 5
    release_on_idle: bool = True


@dataclass
class DetectorConfig:
    model_path: str = "yolov8n.pt"
    imgsz: int = 320
    confidence_threshold: float = 0.45
    iou_threshold: float = 0.45
    device: str = "cpu"
    max_frames_per_burst: int = 5
    recheck_interval_s: float = 2.0
    target_classes: List[str] = field(
        default_factory=lambda: [
            "person",
            "cow",
            "sheep",
            "horse",
            "dog",
            "bear",
            "elephant",
            "zebra",
            "giraffe",
            "bird",
        ]
    )

    def resolved_model_path(self, base_dir: Path = BASE_DIR) -> str:
        """Resolve local relative model paths; leave bare Ultralytics weights names untouched."""
        candidate = Path(self.model_path)
        if candidate.is_absolute():
            return str(candidate)
        if "/" in self.model_path or "\\" in self.model_path:
            return str((base_dir / candidate).resolve())
        local_candidate = base_dir / candidate
        if local_candidate.exists():
            return str(local_candidate.resolve())
        return self.model_path


@dataclass
class AudioConfig:
    enabled: bool = True
    sounds_dir: str = "sounds"
    volume: float = 1.0
    loop: bool = True
    # Optional remote speaker server (e.g. "http://10.210.84.124:5005" running laptop_audio_server.py)
    remote_url: str = ""
    class_sounds: Dict[str, str] = field(
        default_factory=lambda: {"default": "generic_alarm.wav"}
    )

    def resolved_sounds_dir(self, base_dir: Path = BASE_DIR) -> Path:
        path = Path(self.sounds_dir)
        return path if path.is_absolute() else (base_dir / path).resolve()


@dataclass
class SystemConfig:
    timeout_seconds: float = 30.0
    non_target_cooldown_s: float = 1.5
    save_logs: bool = True
    save_snapshots: bool = True
    logs_dir: str = "../logs"
    snapshots_dir: str = "../logs/captures"
    max_snapshots: int = 200
    skip_esp32_warmup: bool = False

    def resolved_logs_dir(self, base_dir: Path = BASE_DIR) -> Path:
        path = Path(self.logs_dir)
        return path if path.is_absolute() else (base_dir / path).resolve()

    def resolved_snapshots_dir(self, base_dir: Path = BASE_DIR) -> Path:
        path = Path(self.snapshots_dir)
        return path if path.is_absolute() else (base_dir / path).resolve()


@dataclass
class AlertsConfig:
    enabled: bool = True
    send_gsm_sms: bool = True
    # "auto" detects the Pi's current LAN IP at runtime (survives hotspot subnet changes).
    # Or set an explicit URL such as "http://10.210.84.43:5000".
    public_base_url: str = "auto"
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    cooldown_seconds: float = 60.0


@dataclass
class AppConfig:
    serial: SerialConfig = field(default_factory=SerialConfig)
    camera: CameraConfig = field(default_factory=CameraConfig)
    detector: DetectorConfig = field(default_factory=DetectorConfig)
    audio: AudioConfig = field(default_factory=AudioConfig)
    system: SystemConfig = field(default_factory=SystemConfig)
    alerts: AlertsConfig = field(default_factory=AlertsConfig)
    base_dir: Path = BASE_DIR


def load_config(path: Union[str, Path] | None = None) -> AppConfig:
    """Load YAML config into typed dataclasses with validation."""
    cfg_path = Path(path) if path else BASE_DIR / "config" / "config.yaml"
    if not cfg_path.exists():
        raise FileNotFoundError(f"Configuration file not found: {cfg_path}")

    with cfg_path.open("r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}

    serial_raw = raw.get("serial", {}) or {}
    camera_raw = raw.get("camera", {}) or {}
    detector_raw = raw.get("detector", {}) or {}
    audio_raw = raw.get("audio", {}) or {}
    system_raw = raw.get("system", {}) or {}
    alerts_raw = raw.get("alerts", {}) or {}

    if "target_classes" in detector_raw and detector_raw["target_classes"] is not None:
        detector_raw["target_classes"] = [
            str(c).strip().lower() for c in detector_raw["target_classes"]
        ]

    if "class_sounds" in audio_raw and audio_raw["class_sounds"] is not None:
        audio_raw["class_sounds"] = {
            str(k).strip().lower(): str(v).strip()
            for k, v in audio_raw["class_sounds"].items()
        }

    cfg = AppConfig(
        serial=SerialConfig(**serial_raw),
        camera=CameraConfig(**camera_raw),
        detector=DetectorConfig(**detector_raw),
        audio=AudioConfig(**audio_raw),
        system=SystemConfig(**system_raw),
        alerts=AlertsConfig(**alerts_raw),
        base_dir=BASE_DIR,
    )

    # Basic sanity validation
    if not (0.0 <= cfg.detector.confidence_threshold <= 1.0):
        raise ValueError("detector.confidence_threshold must be between 0.0 and 1.0")
    if not (0.0 <= cfg.audio.volume <= 1.0):
        raise ValueError("audio.volume must be between 0.0 and 1.0")
    if cfg.system.timeout_seconds <= 0:
        raise ValueError("system.timeout_seconds must be positive")
    if cfg.camera.warmup_frames < 0:
        raise ValueError("camera.warmup_frames cannot be negative")

    return cfg
