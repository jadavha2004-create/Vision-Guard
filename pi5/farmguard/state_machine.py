"""Core FarmGuard AI State Machine (Steps 01-09 of System Architecture)."""

from __future__ import annotations

import logging
import time
from enum import Enum
from typing import Callable, List, Optional

from .config import AppConfig
from .detector import Detection

logger = logging.getLogger(__name__)


class SystemState(Enum):
    MONITORING = "MONITORING"
    DETECTING = "DETECTING"
    DETERRING = "DETERRING"
    TIMEOUT_RESET = "TIMEOUT_RESET"


class FarmGuardController:
    """Coordinates ESP32 serial link, LG VC23GA camera, YOLO detector, audio & 12V LEDs."""

    def __init__(
        self,
        config: AppConfig,
        serial_link,
        camera,
        detector,
        audio_player,
        event_logger,
        notifier=None,
        show_window: bool = False,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.config = config
        self.serial = serial_link
        self.camera = camera
        self.detector = detector
        self.audio = audio_player
        self.event_logger = event_logger
        self.notifier = notifier
        self.show_window = show_window
        self._clock = clock

        self.state: SystemState = SystemState.MONITORING
        self.relay_on: bool = False
        self.active_animal: Optional[str] = None
        self.last_motion_time: float = 0.0
        self.last_recheck_time: float = 0.0
        self.last_keepalive_time: float = 0.0
        self.cooldown_until: float = 0.0
        self._running: bool = False

    def _transition(self, new_state: SystemState) -> None:
        if self.state != new_state:
            logger.info("STATE: %s -> %s", self.state.value, new_state.value)
            self.state = new_state

    def handle_serial_messages(self, messages: List[str]) -> bool:
        """Process incoming lines from ESP32. Returns True if MOTION was received."""
        saw_motion = False
        now = self._clock()
        for msg in messages:
            upper = msg.upper()
            if upper == "MOTION":
                self.last_motion_time = now
                saw_motion = True
                logger.info("ESP32 RX <- MOTION")
            elif upper == "CLEAR":
                logger.debug("ESP32 RX <- CLEAR")
            elif upper == "RELAY:ON":
                self.relay_on = True
                logger.info("ESP32 ACK <- 12V LED Relay ON")
            elif upper == "RELAY:OFF":
                self.relay_on = False
                logger.info("ESP32 ACK <- 12V LED Relay OFF")
            elif upper == "READY":
                logger.info("ESP32 RX <- READY (controller online)")
                if self.relay_on:
                    # ESP32 rebooted during deterrence: restore relay state
                    self.serial.set_relay(True)
            elif upper == "PONG":
                logger.debug("ESP32 RX <- PONG")
            else:
                logger.info("ESP32 RX <- %s", msg)
        return saw_motion

    def _activate_deterrents(self, detections: List[Detection], frame) -> None:
        primary = detections[0]
        is_new_activation = self.state != SystemState.DETERRING
        animal_changed = self.active_animal != primary.label

        # Step 08: Signal ESP32 -> Relay closes -> 12V LED Fence Strip ON
        if not self.relay_on:
            self.serial.set_relay(True)
            self.relay_on = True
            self.last_keepalive_time = self._clock()

        # Step 07: Play animal-specific deterrent audio
        if is_new_activation or animal_changed:
            self.audio.play_for_animal(primary.label)
            self.active_animal = primary.label

            annotated = self.detector.annotate_frame(frame, detections)
            snap_path = self.event_logger.save_snapshot(annotated, primary.label)
            self.event_logger.log_event(
                event_type="DETERRENT_TRIGGERED",
                detection=primary,
                relay_state="ON",
                audio_label=primary.label,
                snapshot_path=snap_path,
            )
            if self.notifier is not None:
                self.notifier.notify(
                    animal=primary.label,
                    confidence=primary.confidence,
                    snapshot_path=snap_path,
                    serial_link=self.serial,
                )
            if self.show_window:
                self._display_frame(annotated)

        self.last_motion_time = self._clock()
        self.last_recheck_time = self._clock()
        self._transition(SystemState.DETERRING)

    def _reset_to_monitoring(self) -> None:
        """Step 09: Timeout reached (default 30s) -> turn OFF speaker & 12V LEDs, reset."""
        self._transition(SystemState.TIMEOUT_RESET)
        logger.info(
            "No motion/target animal for %.0fs. Turning OFF speaker & 12V LED fence lights.",
            self.config.system.timeout_seconds,
        )

        self.audio.stop()
        if self.relay_on:
            self.serial.set_relay(False)
            self.relay_on = False
        # Put ESP32 back into low-power idle / sleep mode after 30s of no motion
        self.serial.send_command("SLEEP")

        if self.config.camera.release_on_idle:
            self.camera.release()

        self.event_logger.log_event(
            event_type="TIMEOUT_RESET",
            relay_state="OFF",
            audio_label="",
        )
        self.active_animal = None
        self._transition(SystemState.MONITORING)

    def _run_detection_burst(self, max_frames: int) -> bool:
        """Capture up to max_frames and run YOLO. Returns True if a target animal was found."""
        for attempt in range(1, max_frames + 1):
            frame = self.camera.capture_frame()
            if frame is None:
                continue

            detections = self.detector.detect(frame)
            if self.show_window:
                display = self.detector.annotate_frame(frame, detections) if detections else frame
                self._display_frame(display)

            if detections:
                top = detections[0]
                logger.info(
                    "TARGET DETECTED (frame %d/%d): %s (%.1f%%)",
                    attempt,
                    max_frames,
                    top.label.upper(),
                    top.confidence * 100.0,
                )
                self._activate_deterrents(detections, frame)
                return True

        return False

    def _display_frame(self, frame) -> None:
        try:
            import cv2

            cv2.imshow("FarmGuard AI — Live Detection", frame)
            cv2.waitKey(1)
        except Exception as exc:
            logger.debug("Display window error: %s", exc)

    def step(self) -> None:
        """Execute one non-blocking iteration of the state machine."""
        now = self._clock()
        messages = self.serial.read_messages()
        saw_motion = self.handle_serial_messages(messages)

        if self.state == SystemState.MONITORING:
            if saw_motion and now >= self.cooldown_until:
                self._transition(SystemState.DETECTING)
                found = self._run_detection_burst(self.config.detector.max_frames_per_burst)
                if not found:
                    logger.info("Motion triggered, but no target animal detected. Returning to MONITORING.")
                    # Turn off quick-lights if ESP32 switched them on for motion capture
                    if self.relay_on:
                        self.serial.set_relay(False)
                        self.relay_on = False
                    self.event_logger.log_event(event_type="NON_TARGET_MOTION", relay_state="OFF")
                    if self.config.camera.release_on_idle:
                        self.camera.release()
                    self.cooldown_until = self._clock() + self.config.system.non_target_cooldown_s
                    self._transition(SystemState.MONITORING)

        elif self.state == SystemState.DETERRING:
            # Keepalive PING prevents ESP32 hardware failsafe from dropping relay during long deterrence
            if now - self.last_keepalive_time >= self.config.serial.keepalive_interval_s:
                self.serial.ping()
                self.last_keepalive_time = now

            # Periodic YOLO re-check while deterring to track animal changes or presence
            if now - self.last_recheck_time >= self.config.detector.recheck_interval_s:
                self.last_recheck_time = now
                self._run_detection_burst(max_frames=1)

            # Check Step 09 timeout (no motion & no target animal for timeout_seconds)
            elapsed = self._clock() - self.last_motion_time
            if elapsed >= self.config.system.timeout_seconds:
                self._reset_to_monitoring()

    def run_forever(self) -> None:
        """Main loop running until KeyboardInterrupt or simulation quit."""
        logger.info("FarmGuard AI starting (timeout=%.0fs, release_camera_on_idle=%s)",
                    self.config.system.timeout_seconds,
                    self.config.camera.release_on_idle)

        # Pre-load YOLO model so first PIR trigger responds quickly
        self.detector.load()
        self.serial.connect()

        if not self.config.camera.release_on_idle:
            self.camera.open()

        self._running = True
        self._transition(SystemState.MONITORING)
        logger.info("System armed and MONITORING for PIR motion triggers...")

        try:
            while self._running:
                if getattr(self.serial, "quit_requested", False):
                    logger.info("Quit requested from simulation console.")
                    break
                self.step()
                time.sleep(0.05)
        except KeyboardInterrupt:
            logger.info("Keyboard interrupt received. Shutting down safely...")
        finally:
            self.shutdown()

    def shutdown(self) -> None:
        """Safely stop audio, turn off 12V LED relay, release camera and close serial."""
        self._running = False
        self.audio.stop()
        self.audio.close()
        self.camera.release()
        self.serial.close()
        if self.show_window:
            try:
                import cv2

                cv2.destroyAllWindows()
            except Exception:
                pass
        logger.info("FarmGuard AI shut down cleanly.")
