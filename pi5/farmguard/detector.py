"""YOLO + OpenCV animal object detector for FarmGuard AI."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, List, Set, Tuple

from .config import DetectorConfig

if TYPE_CHECKING:
    import numpy as np

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Detection:
    label: str
    confidence: float
    bbox: Tuple[int, int, int, int]  # (x1, y1, x2, y2)


class AnimalDetector:
    """Wraps Ultralytics YOLO for target farm-animal detection."""

    def __init__(self, config: DetectorConfig, model_path: str) -> None:
        self.config = config
        self.model_path = model_path
        self.target_classes: Set[str] = {c.lower() for c in config.target_classes}
        self._model = None

    def load(self) -> None:
        """Load the YOLO model once into memory."""
        if self._model is not None:
            return
        try:
            from ultralytics import YOLO
        except ImportError as exc:
            raise RuntimeError(
                "ultralytics is required. Install with: pip install ultralytics"
            ) from exc

        logger.info("Loading YOLO model: %s (device=%s, imgsz=%d)", self.model_path, self.config.device, self.config.imgsz)
        self._model = YOLO(self.model_path)

        names = getattr(self._model, "names", {})
        if isinstance(names, dict):
            available = {str(v).lower() for v in names.values()}
            missing = sorted(self.target_classes - available)
            if missing:
                logger.warning(
                    "Target classes not in model '%s': %s. "
                    "(Expected for custom classes like 'goat' when using default COCO yolov8n.pt.)",
                    self.model_path,
                    ", ".join(missing),
                )
        logger.info("YOLO model ready. Active target classes: %s", sorted(self.target_classes))

    def detect(self, frame: np.ndarray) -> List[Detection]:
        """Run inference on a single BGR frame and return matching target animal detections."""
        if self._model is None:
            self.load()

        results = self._model.predict(
            source=frame,
            imgsz=self.config.imgsz,
            conf=self.config.confidence_threshold,
            iou=self.config.iou_threshold,
            device=self.config.device,
            verbose=False,
        )

        detections: List[Detection] = []
        if not results:
            return detections

        res = results[0]
        names = res.names or {}
        boxes = res.boxes
        if boxes is None:
            return detections

        for box in boxes:
            cls_id = int(box.cls[0].item())
            label = str(names.get(cls_id, cls_id)).strip().lower()
            if label not in self.target_classes:
                continue
            conf = float(box.conf[0].item())
            x1, y1, x2, y2 = (int(v) for v in box.xyxy[0].tolist())
            detections.append(Detection(label=label, confidence=conf, bbox=(x1, y1, x2, y2)))

        # Sort highest confidence first
        detections.sort(key=lambda d: d.confidence, reverse=True)
        return detections

    @staticmethod
    def annotate_frame(frame: np.ndarray, detections: List[Detection]) -> np.ndarray:
        """Return a copy of the frame with bounding boxes and labels drawn."""
        import cv2

        annotated = frame.copy()
        for det in detections:
            x1, y1, x2, y2 = det.bbox
            color = (0, 200, 0)
            cv2.rectangle(annotated, (x1, y1), (x2, y2), color, 2)
            text = f"{det.label.upper()} {det.confidence * 100:.1f}%"
            (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.65, 2)
            top = max(y1 - th - 10, 0)
            cv2.rectangle(annotated, (x1, top), (x1 + tw + 8, top + th + 8), color, -1)
            cv2.putText(
                annotated,
                text,
                (x1 + 4, top + th + 4),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.65,
                (0, 0, 0),
                2,
                cv2.LINE_AA,
            )
        return annotated
