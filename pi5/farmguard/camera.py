"""USB Camera controller tuned for the LG VC23GA (1080p UVC) on Raspberry Pi 5."""

from __future__ import annotations

import logging
import platform
from typing import TYPE_CHECKING, Optional

from .config import CameraConfig

if TYPE_CHECKING:
    import numpy as np

logger = logging.getLogger(__name__)


class CameraController:
    """Manages waking, warming up, capturing frames, and releasing the LG VC23GA."""

    def __init__(self, config: CameraConfig) -> None:
        self.config = config
        self._cap = None

    @property
    def is_open(self) -> bool:
        return self._cap is not None and bool(self._cap.isOpened())

    def open(self) -> bool:
        """Open the USB camera stream using V4L2 on Linux (Raspberry Pi 5)."""
        if self.is_open:
            return True

        import cv2

        source = self.config.source
        system_name = platform.system().lower()
        if system_name == "linux":
            cap = cv2.VideoCapture(source, cv2.CAP_V4L2)
        elif system_name == "windows":
            cap = cv2.VideoCapture(source, cv2.CAP_DSHOW)
        else:
            cap = cv2.VideoCapture(source)

        if not cap.isOpened():
            logger.warning("Preferred backend failed for camera '%s'; retrying default backend.", source)
            cap.release()
            cap = cv2.VideoCapture(source)

        if not cap.isOpened():
            logger.error(
                "Could not open camera '%s'. Check USB connection and make sure "
                "the LG VC23GA privacy cover is slid open.",
                source,
            )
            cap.release()
            return False

        if self.config.use_mjpg and system_name == "linux":
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))

        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.config.width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.config.height)
        cap.set(cv2.CAP_PROP_FPS, self.config.fps)
        # Keep buffer small so captured frames are always fresh after a PIR trigger
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

        self._cap = cap

        actual_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        actual_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        logger.info("Camera opened: source=%s, resolution=%dx%d", source, actual_w, actual_h)

        # Discard initial frames so auto-exposure and white balance settle
        for _ in range(self.config.warmup_frames):
            cap.read()

        return True

    def capture_frame(self) -> Optional[np.ndarray]:
        """Capture a single fresh BGR frame (waking camera automatically if closed)."""
        if not self.is_open and not self.open():
            return None

        assert self._cap is not None
        ok, frame = self._cap.read()
        if not ok or frame is None or frame.size == 0:
            logger.warning("Failed to capture frame from camera.")
            return None
        return frame

    def release(self) -> None:
        if self._cap is not None:
            try:
                self._cap.release()
            except Exception:
                pass
            self._cap = None
            logger.info("Camera released (idle/sleep mode).")
