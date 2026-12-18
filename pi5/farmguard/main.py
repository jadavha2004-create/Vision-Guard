"""CLI entry point for FarmGuard AI on Raspberry Pi 5 (or laptop simulation)."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from .audio import DeterrentAudioPlayer
from .camera import CameraController
from .config import load_config
from .detector import AnimalDetector
from .event_logger import EventLogger
from .notifier import AlertNotifier
from .serial_link import ESP32SerialLink, SimulatedSerialLink
from .state_machine import FarmGuardController


def setup_logging(debug: bool = False) -> None:
    level = logging.DEBUG if debug else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="FarmGuard AI — Smart Farm Animal Detection & Repellent System"
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to YAML config file (default: pi5/config/config.yaml)",
    )
    parser.add_argument(
        "--simulate",
        action="store_true",
        help="Run with keyboard-simulated ESP32 serial link (no hardware ESP32 required).",
    )
    parser.add_argument(
        "--image",
        type=Path,
        default=None,
        help="Run one-shot YOLO detection + deterrent audio test on a static image and exit.",
    )
    parser.add_argument(
        "--show",
        action="store_true",
        help="Display live OpenCV window with bounding boxes (requires GUI display).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=None,
        help="Override timeout_seconds (default from config.yaml, 30s).",
    )
    parser.add_argument(
        "--skip-warmup",
        action="store_true",
        help="Tell ESP32 to skip HC-SR501 boot warmup immediately (for bench demos).",
    )
    parser.add_argument(
        "--no-audio",
        action="store_true",
        help="Disable speaker output (useful for headless testing without speaker).",
    )
    parser.add_argument(
        "--audio-url",
        type=str,
        default=None,
        help="Optional remote laptop speaker server URL, e.g. http://10.210.84.124:5005",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable verbose debug logging.",
    )
    return parser.parse_args()


def run_image_test(image_path: Path, config, detector: AnimalDetector, audio: DeterrentAudioPlayer, logger_obj: EventLogger, show: bool) -> int:
    import cv2

    if not image_path.exists():
        logging.error("Image file not found: %s", image_path)
        return 1

    frame = cv2.imread(str(image_path))
    if frame is None:
        logging.error("OpenCV could not read image: %s", image_path)
        return 1

    detector.load()
    detections = detector.detect(frame)
    if not detections:
        logging.info("No target farm animals detected in '%s'.", image_path)
        return 0

    for d in detections:
        logging.info("DETECTED: %s (%.1f%%) bbox=%s", d.label.upper(), d.confidence * 100.0, d.bbox)

    annotated = detector.annotate_frame(frame, detections)
    snap_path = logger_obj.save_snapshot(annotated, detections[0].label)
    if snap_path:
        logging.info("Saved annotated snapshot: %s", snap_path)

    if config.audio.enabled:
        import time

        audio.play_for_animal(detections[0].label)
        time.sleep(3.0)
        audio.stop()

    if show:
        cv2.imshow("FarmGuard AI — Image Test", annotated)
        logging.info("Press any key on the image window to close...")
        cv2.waitKey(0)
        cv2.destroyAllWindows()

    audio.close()
    return 0


def main() -> int:
    args = parse_args()
    setup_logging(args.debug)

    config = load_config(args.config)
    if args.timeout is not None:
        config.system.timeout_seconds = args.timeout
    if args.skip_warmup:
        config.system.skip_esp32_warmup = True
    if args.no_audio:
        config.audio.enabled = False
    if args.audio_url:
        config.audio.remote_url = args.audio_url

    model_path = config.detector.resolved_model_path()
    sounds_dir = config.audio.resolved_sounds_dir()
    logs_dir = config.system.resolved_logs_dir()
    snapshots_dir = config.system.resolved_snapshots_dir()

    detector = AnimalDetector(config.detector, model_path=model_path)
    audio = DeterrentAudioPlayer(config.audio, sounds_dir=sounds_dir)
    event_logger = EventLogger(
        logs_dir=logs_dir,
        snapshots_dir=snapshots_dir,
        save_logs=config.system.save_logs,
        save_snapshots=config.system.save_snapshots,
        max_snapshots=config.system.max_snapshots,
    )

    if args.image:
        return run_image_test(args.image, config, detector, audio, event_logger, args.show)

    serial_link = (
        SimulatedSerialLink(interactive=True)
        if args.simulate
        else ESP32SerialLink(config.serial, skip_warmup=config.system.skip_esp32_warmup)
    )
    camera = CameraController(config.camera)

    controller = FarmGuardController(
        config=config,
        serial_link=serial_link,
        camera=camera,
        detector=detector,
        audio_player=audio,
        event_logger=event_logger,
        notifier=AlertNotifier(config.alerts, latest_alert_path=snapshots_dir / "latest_alert.jpg"),
        show_window=args.show,
    )
    controller.run_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
