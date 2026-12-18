"""CSV event logging and annotated snapshot persistence for FarmGuard AI."""

from __future__ import annotations

import csv
import logging
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from .detector import Detection

if TYPE_CHECKING:
    import numpy as np

logger = logging.getLogger(__name__)


class EventLogger:
    """Writes intrusion events to CSV and saves annotated JPEG snapshots."""

    def __init__(
        self,
        logs_dir: Path,
        snapshots_dir: Path,
        save_logs: bool = True,
        save_snapshots: bool = True,
        max_snapshots: int = 200,
    ) -> None:
        self.logs_dir = logs_dir
        self.snapshots_dir = snapshots_dir
        self.save_logs = save_logs
        self.save_snapshots = save_snapshots
        self.max_snapshots = max_snapshots
        self.csv_path = self.logs_dir / "events.csv"

        if self.save_logs:
            self.logs_dir.mkdir(parents=True, exist_ok=True)
            if not self.csv_path.exists():
                with self.csv_path.open("w", newline="", encoding="utf-8") as fh:
                    writer = csv.writer(fh)
                    writer.writerow(
                        [
                            "timestamp",
                            "event_type",
                            "animal",
                            "confidence",
                            "bbox",
                            "relay_state",
                            "audio_label",
                            "snapshot_file",
                        ]
                    )

        if self.save_snapshots:
            self.snapshots_dir.mkdir(parents=True, exist_ok=True)

    def save_snapshot(self, annotated_frame: np.ndarray, label: str) -> Optional[Path]:
        if not self.save_snapshots:
            return None

        import cv2

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
        safe_label = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in label.lower())
        out_path = self.snapshots_dir / f"{stamp}_{safe_label}.jpg"
        try:
            cv2.imwrite(str(out_path), annotated_frame)
            self._prune_snapshots()
            return out_path
        except Exception as exc:
            logger.error("Failed to save snapshot '%s': %s", out_path, exc)
            return None

    def _prune_snapshots(self) -> None:
        if self.max_snapshots <= 0:
            return
        files = sorted(self.snapshots_dir.glob("*.jpg"), key=lambda p: p.stat().st_mtime)
        excess = len(files) - self.max_snapshots
        for old_file in files[: max(0, excess)]:
            try:
                old_file.unlink()
            except Exception:
                pass

    def log_event(
        self,
        event_type: str,
        detection: Optional[Detection] = None,
        relay_state: str = "OFF",
        audio_label: str = "",
        snapshot_path: Optional[Path] = None,
    ) -> None:
        if not self.save_logs:
            return

        timestamp = datetime.now().isoformat(timespec="seconds")
        animal = detection.label if detection else ""
        conf = f"{detection.confidence:.4f}" if detection else ""
        bbox = str(detection.bbox) if detection else ""
        snap_name = snapshot_path.name if snapshot_path else ""

        try:
            with self.csv_path.open("a", newline="", encoding="utf-8") as fh:
                writer = csv.writer(fh)
                writer.writerow(
                    [timestamp, event_type, animal, conf, bbox, relay_state, audio_label, snap_name]
                )
        except Exception as exc:
            logger.error("Failed to write CSV event log: %s", exc)
