"""Alert notifier for FarmGuard AI (Telegram photo alerts + GSM SMS trigger text)."""

from __future__ import annotations

import logging
import mimetypes
import os
import shutil
import socket
import time
import urllib.request
import uuid
from pathlib import Path
from typing import Optional

from .config import AlertsConfig

logger = logging.getLogger(__name__)


def detect_local_ip() -> str:
    """Detect the Pi's active LAN IP without sending any external packets."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            ip = sock.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except OSError:
        pass
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    return ""


class AlertNotifier:
    """Sends annotated JPEG animal alerts via Telegram Bot API (stdlib only).

    Also copies the latest alert snapshot to `logs/captures/latest_alert.jpg` so
    GSM SMS alerts sent by the ESP32 can include a live photo URL.
    """

    def __init__(self, config: AlertsConfig, latest_alert_path: Path) -> None:
        self.config = config
        self.latest_alert_path = latest_alert_path
        self.bot_token = (
            config.telegram_bot_token.strip()
            or os.environ.get("FARMGUARD_TELEGRAM_TOKEN", "").strip()
        )
        self.chat_id = (
            config.telegram_chat_id.strip()
            or os.environ.get("FARMGUARD_TELEGRAM_CHAT_ID", "").strip()
        )
        self._last_sent_time: float = 0.0

    @property
    def telegram_configured(self) -> bool:
        return bool(self.config.enabled and self.bot_token and self.chat_id)

    def image_url(self) -> str:
        base = self.config.public_base_url.strip().rstrip("/")
        if not base or base.lower() == "auto":
            ip = detect_local_ip()
            return f"http://{ip}:5000/latest_alert.jpg" if ip else ""
        return f"{base}/latest_alert.jpg"

    def publish_latest_image(self, snapshot_path: Optional[Path]) -> None:
        if not snapshot_path or not snapshot_path.exists():
            return
        try:
            self.latest_alert_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(snapshot_path, self.latest_alert_path)
        except Exception as exc:
            logger.debug("Could not update latest_alert.jpg: %s", exc)

    def notify(
        self,
        animal: str,
        confidence: float,
        snapshot_path: Optional[Path] = None,
        serial_link=None,
    ) -> None:
        """Dispatch both GSM SMS alert (via ESP32) and Telegram photo alert (Wi-Fi)."""
        if not self.config.enabled:
            return

        now = time.monotonic()
        if self._last_sent_time and (now - self._last_sent_time) < self.config.cooldown_seconds:
            logger.debug("Alert skipped due to cooldown (%.1fs remaining).",
                         self.config.cooldown_seconds - (now - self._last_sent_time))
            return

        self.publish_latest_image(snapshot_path)
        conf_pct = f"{confidence * 100.0:.0f}"
        url = self.image_url()

        # 1. Trigger ESP32 GSM module SMS alert (text + photo URL)
        if self.config.send_gsm_sms and serial_link is not None:
            cmd = f"ALERT:{animal.upper()}:{conf_pct}"
            if url:
                cmd += f":{url}"
            serial_link.send_command(cmd)
            logger.info("Triggered ESP32 GSM SMS alert: %s", cmd)

        # 2. Send actual annotated JPEG image via Telegram Bot API (zero extra deps)
        if self.telegram_configured:
            caption = (
                f"FarmGuard AI ALERT!\n"
                f"Animal: {animal.upper()} ({conf_pct}%)\n"
                f"Deterrent sound & 12V LED fence lights: ON"
            )
            if snapshot_path and snapshot_path.exists():
                ok = self._send_telegram_photo(snapshot_path, caption)
            else:
                ok = self._send_telegram_text(caption)
            if ok:
                logger.info("Telegram photo alert sent for %s (%s%%).", animal.upper(), conf_pct)
        else:
            logger.debug("Telegram not configured; skipping photo push.")

        self._last_sent_time = now

    def _send_telegram_text(self, text: str) -> bool:
        import urllib.parse

        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        data = urllib.parse.urlencode({"chat_id": self.chat_id, "text": text}).encode("utf-8")
        try:
            req = urllib.request.Request(url, data=data, method="POST")
            with urllib.request.urlopen(req, timeout=8.0):
                return True
        except Exception as exc:
            logger.warning("Telegram text alert failed: %s", exc)
            return False

    def _send_telegram_photo(self, photo_path: Path, caption: str) -> bool:
        boundary = f"----FarmGuard{uuid.uuid4().hex}"
        mime = mimetypes.guess_type(photo_path.name)[0] or "image/jpeg"
        img_bytes = photo_path.read_bytes()

        parts = [
            f"--{boundary}\r\n".encode("utf-8"),
            b'Content-Disposition: form-data; name="chat_id"\r\n\r\n',
            self.chat_id.encode("utf-8"),
            b"\r\n",
            f"--{boundary}\r\n".encode("utf-8"),
            b'Content-Disposition: form-data; name="caption"\r\n\r\n',
            caption.encode("utf-8"),
            b"\r\n",
            f"--{boundary}\r\n".encode("utf-8"),
            f'Content-Disposition: form-data; name="photo"; filename="{photo_path.name}"\r\n'.encode("utf-8"),
            f"Content-Type: {mime}\r\n\r\n".encode("utf-8"),
            img_bytes,
            b"\r\n",
            f"--{boundary}--\r\n".encode("utf-8"),
        ]
        body = b"".join(parts)
        url = f"https://api.telegram.org/bot{self.bot_token}/sendPhoto"
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=12.0):
                return True
        except Exception as exc:
            logger.warning("Telegram photo alert failed: %s", exc)
            return False
