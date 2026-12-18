"""Unit tests for FarmGuard AI state machine, timeout, and config validation."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from farmguard.config import load_config
from farmguard.detector import Detection
from farmguard.serial_link import SimulatedSerialLink
from farmguard.state_machine import FarmGuardController, SystemState


class FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.t = start

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


class TestFarmGuardStateMachine(unittest.TestCase):
    def _build_controller(self, detections_seq):
        cfg = load_config()
        cfg.system.timeout_seconds = 30.0
        cfg.detector.recheck_interval_s = 5.0
        cfg.detector.max_frames_per_burst = 2
        cfg.camera.release_on_idle = True
        cfg.system.save_logs = False
        cfg.system.save_snapshots = False

        clock = FakeClock()
        serial = SimulatedSerialLink(interactive=False)

        camera = MagicMock()
        camera.capture_frame.return_value = object()

        detector = MagicMock()
        detector.detect.side_effect = detections_seq
        detector.annotate_frame.side_effect = lambda frame, _dets: frame

        audio = MagicMock()
        event_logger = MagicMock()
        event_logger.save_snapshot.return_value = None

        controller = FarmGuardController(
            config=cfg,
            serial_link=serial,
            camera=camera,
            detector=detector,
            audio_player=audio,
            event_logger=event_logger,
            show_window=False,
            clock=clock,
        )
        return controller, clock, serial, camera, detector, audio, event_logger

    def test_non_target_motion_returns_to_monitoring(self) -> None:
        ctrl, _clock, serial, camera, _det, audio, logger = self._build_controller([[], []])

        serial.inject_message("MOTION")
        ctrl.step()

        self.assertEqual(ctrl.state, SystemState.MONITORING)
        self.assertFalse(ctrl.relay_on)
        self.assertFalse(serial.relay_on)
        audio.play_for_animal.assert_not_called()
        camera.release.assert_called_once()
        logger.log_event.assert_called_with(event_type="NON_TARGET_MOTION", relay_state="OFF")

    def test_cow_detection_triggers_deterrents_and_30s_timeout_resets(self) -> None:
        cow = Detection(label="cow", confidence=0.94, bbox=(10, 20, 200, 300))
        ctrl, clock, serial, camera, _det, audio, _logger = self._build_controller(
            [[cow], [], []]  # First burst sees cow; subsequent rechecks see nothing
        )

        # Step 02-08: Motion triggers detection -> LED ON + cow audio ON
        serial.inject_message("MOTION")
        ctrl.step()

        self.assertEqual(ctrl.state, SystemState.DETERRING)
        self.assertTrue(ctrl.relay_on)
        self.assertTrue(serial.relay_on)
        self.assertEqual(ctrl.active_animal, "cow")
        audio.play_for_animal.assert_called_once_with("cow")

        # 20s later: still inside 30s timeout -> stay DETERRING
        clock.advance(20.0)
        ctrl.step()
        self.assertEqual(ctrl.state, SystemState.DETERRING)
        self.assertTrue(ctrl.relay_on)

        # 10.5s later (30.5s total since last motion/detection) -> Step 09 reset!
        clock.advance(10.5)
        ctrl.step()
        self.assertEqual(ctrl.state, SystemState.MONITORING)
        self.assertFalse(ctrl.relay_on)
        self.assertFalse(serial.relay_on)
        self.assertIsNone(ctrl.active_animal)
        audio.stop.assert_called_once()
        camera.release.assert_called_once()

    def test_continuous_motion_resets_30s_timeout(self) -> None:
        goat = Detection(label="sheep", confidence=0.91, bbox=(5, 5, 100, 120))
        ctrl, clock, serial, _camera, _det, audio, _logger = self._build_controller(
            [[goat], [], [], []]
        )

        serial.inject_message("MOTION")
        ctrl.step()
        self.assertEqual(ctrl.state, SystemState.DETERRING)

        # After 25s, another MOTION arrives from ESP32 -> timer resets
        clock.advance(25.0)
        serial.inject_message("MOTION")
        ctrl.step()
        self.assertEqual(ctrl.state, SystemState.DETERRING)

        # 20s after that (45s total, only 20s since last MOTION) -> still ON
        clock.advance(20.0)
        ctrl.step()
        self.assertEqual(ctrl.state, SystemState.DETERRING)
        self.assertTrue(ctrl.relay_on)

        # 11s more (31s since last MOTION) -> resets cleanly
        clock.advance(11.0)
        ctrl.step()
        self.assertEqual(ctrl.state, SystemState.MONITORING)
        self.assertFalse(ctrl.relay_on)
        audio.stop.assert_called_once()

    def test_animal_change_switches_deterrent_sound(self) -> None:
        cow = Detection(label="cow", confidence=0.92, bbox=(0, 0, 50, 50))
        dog = Detection(label="dog", confidence=0.89, bbox=(0, 0, 60, 60))
        ctrl, clock, serial, _camera, _det, audio, _logger = self._build_controller(
            [[cow], [dog]]
        )

        serial.inject_message("MOTION")
        ctrl.step()
        self.assertEqual(ctrl.active_animal, "cow")

        clock.advance(6.0)
        ctrl.step()
        self.assertEqual(ctrl.active_animal, "dog")
        self.assertEqual(audio.play_for_animal.call_count, 2)
        audio.play_for_animal.assert_called_with("dog")

    def test_esp32_reboot_during_deterrence_restores_relay(self) -> None:
        cow = Detection(label="cow", confidence=0.95, bbox=(1, 2, 30, 40))
        ctrl, _clock, serial, _camera, _det, _audio, _logger = self._build_controller([[cow]])

        serial.inject_message("MOTION")
        ctrl.step()
        self.assertTrue(ctrl.relay_on)

        # Simulate ESP32 rebooting and sending READY
        serial.relay_on = False
        serial.inject_message("READY")
        ctrl.step()
        self.assertTrue(serial.relay_on)

    def test_config_loads_cleanly(self) -> None:
        cfg = load_config()
        self.assertEqual(cfg.serial.baudrate, 115200)
        self.assertEqual(cfg.system.timeout_seconds, 30.0)
        self.assertIn("cow", cfg.detector.target_classes)
        self.assertIn("cow", cfg.audio.class_sounds)


if __name__ == "__main__":
    unittest.main()
