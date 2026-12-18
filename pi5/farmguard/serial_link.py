"""USB Serial communication link between Raspberry Pi 5 and ESP32."""

from __future__ import annotations

import logging
import queue
import sys
import threading
import time
from typing import List, Optional, Protocol

from .config import SerialConfig

logger = logging.getLogger(__name__)

# Common USB-to-UART bridge keywords for ESP32 dev boards (CP2102, CH340, FTDI, Espressif)
ESP32_PORT_KEYWORDS = (
    "cp210",
    "ch340",
    "ch341",
    "ch9102",
    "ftdi",
    "usb serial",
    "uart",
    "esp32",
    "silicon labs",
    "wch",
)


class SerialLinkProtocol(Protocol):
    def connect(self) -> bool: ...
    def close(self) -> None: ...
    def read_messages(self) -> List[str]: ...
    def send_command(self, cmd: str) -> bool: ...
    def set_relay(self, on: bool) -> bool: ...
    def ping(self) -> bool: ...


def detect_esp32_port() -> Optional[str]:
    """Attempt to auto-detect the ESP32 USB serial port."""
    try:
        from serial.tools import list_ports
    except ImportError:
        logger.error("pyserial is not installed. Run: pip install pyserial")
        return None

    ports = list(list_ports.comports())
    if not ports:
        return None

    # 1. Prefer ports matching common ESP32 USB-UART descriptors
    for p in ports:
        desc = f"{p.description} {p.manufacturer or ''} {p.product or ''} {p.device}".lower()
        if any(keyword in desc for keyword in ESP32_PORT_KEYWORDS):
            logger.info("Auto-detected ESP32 candidate port: %s (%s)", p.device, p.description)
            return p.device

    # 2. Fallback to ttyUSB* / ttyACM* on Linux
    for p in ports:
        if "ttyusb" in p.device.lower() or "ttyacm" in p.device.lower():
            logger.info("Auto-detected generic USB serial port: %s (%s)", p.device, p.description)
            return p.device

    return ports[0].device


class ESP32SerialLink:
    """Thread-safe USB serial link to the FarmGuard ESP32 controller."""

    def __init__(self, config: SerialConfig, skip_warmup: bool = False) -> None:
        self.config = config
        self.skip_warmup = skip_warmup
        self._serial = None
        self._lock = threading.Lock()
        self._last_connect_attempt = 0.0
        self.port_in_use: Optional[str] = None

    def connect(self) -> bool:
        try:
            import serial  # type: ignore
        except ImportError as exc:
            raise RuntimeError("pyserial is required. Install with: pip install pyserial") from exc

        now = time.monotonic()
        if now - self._last_connect_attempt < self.config.reconnect_interval_s:
            return False
        self._last_connect_attempt = now

        port = detect_esp32_port() if self.config.port.lower() == "auto" else self.config.port
        if not port:
            logger.warning("No ESP32 serial port detected. Will retry...")
            return False

        try:
            conn = serial.Serial(
                port=port,
                baudrate=self.config.baudrate,
                timeout=self.config.timeout,
                write_timeout=1.0,
            )
            # Opening serial resets many ESP32 boards; let it settle briefly.
            time.sleep(1.5)
            conn.reset_input_buffer()
            with self._lock:
                self._serial = conn
                self.port_in_use = port
            logger.info("Connected to ESP32 on %s @ %d baud", port, self.config.baudrate)
            if self.skip_warmup:
                self.send_command("SKIP_WARMUP")
            self.send_command("STATUS")
            return True
        except Exception as exc:
            logger.error("Failed to open serial port %s: %s", port, exc)
            return False

    @property
    def is_connected(self) -> bool:
        with self._lock:
            return self._serial is not None and bool(self._serial.is_open)

    def _drop_connection(self) -> None:
        with self._lock:
            if self._serial is not None:
                try:
                    self._serial.close()
                except Exception:
                    pass
                self._serial = None

    def close(self) -> None:
        if self.is_connected:
            try:
                self.set_relay(False)
            except Exception:
                pass
        self._drop_connection()
        logger.info("ESP32 serial connection closed.")

    def read_messages(self) -> List[str]:
        """Non-blocking read of all complete newline-terminated lines from ESP32."""
        if not self.is_connected:
            self.connect()
            return []

        messages: List[str] = []
        try:
            with self._lock:
                conn = self._serial
                if conn is None:
                    return []
                while conn.in_waiting > 0:
                    raw = conn.readline()
                    if not raw:
                        break
                    line = raw.decode("utf-8", errors="ignore").strip()
                    if line:
                        messages.append(line)
        except Exception as exc:
            logger.warning("Serial read error (%s). Reconnecting...", exc)
            self._drop_connection()
        return messages

    def send_command(self, cmd: str) -> bool:
        if not self.is_connected:
            logger.warning("Cannot send '%s': ESP32 not connected.", cmd)
            return False

        payload = f"{cmd.strip()}\n".encode("utf-8")
        try:
            with self._lock:
                assert self._serial is not None
                self._serial.write(payload)
                self._serial.flush()
            logger.debug("ESP32 TX -> %s", cmd.strip())
            return True
        except Exception as exc:
            logger.warning("Serial write error sending '%s' (%s).", cmd, exc)
            self._drop_connection()
            return False

    def set_relay(self, on: bool) -> bool:
        return self.send_command("LED_ON" if on else "LED_OFF")

    def ping(self) -> bool:
        return self.send_command("PING")


class SimulatedSerialLink:
    """Keyboard-driven mock ESP32 link for testing without hardware attached.

    Type:
      m  -> simulate PIR MOTION trigger
      c  -> simulate PIR CLEAR signal
      s  -> print simulated status
      q  -> stop simulation
    """

    def __init__(self, interactive: bool = True) -> None:
        self.interactive = interactive
        self.relay_on = False
        self._queue: "queue.Queue[str]" = queue.Queue()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.quit_requested = False

    def connect(self) -> bool:
        logger.info("[SIM] Simulated ESP32 serial link active.")
        if self.interactive and self._thread is None:
            print(
                "\n[SIMULATION MODE] Commands: 'm' = MOTION, 'c' = CLEAR, 's' = STATUS, 'q' = QUIT\n",
                flush=True,
            )
            self._thread = threading.Thread(target=self._stdin_reader, daemon=True)
            self._thread.start()
        return True

    def _stdin_reader(self) -> None:
        while not self._stop_event.is_set():
            try:
                line = sys.stdin.readline()
                if not line:
                    time.sleep(0.1)
                    continue
                cmd = line.strip().lower()
                if cmd in ("m", "motion"):
                    self._queue.put("MOTION")
                elif cmd in ("c", "clear"):
                    self._queue.put("CLEAR")
                elif cmd in ("s", "status"):
                    state = "ON" if self.relay_on else "OFF"
                    print(f"[SIM] Relay={state}", flush=True)
                elif cmd in ("q", "quit", "exit"):
                    self.quit_requested = True
                    break
                elif cmd:
                    print("[SIM] Unknown key. Use: m (MOTION), c (CLEAR), s (STATUS), q (QUIT)")
            except Exception:
                break

    def inject_message(self, msg: str) -> None:
        """Programmatically enqueue a message (useful for automated tests)."""
        self._queue.put(msg)

    def read_messages(self) -> List[str]:
        items: List[str] = []
        while True:
            try:
                items.append(self._queue.get_nowait())
            except queue.Empty:
                break
        return items

    def send_command(self, cmd: str) -> bool:
        logger.info("[SIM] ESP32 TX -> %s", cmd)
        if cmd == "LED_ON":
            self.relay_on = True
            self._queue.put("RELAY:ON")
        elif cmd == "LED_OFF":
            self.relay_on = False
            self._queue.put("RELAY:OFF")
        elif cmd == "PING":
            self._queue.put("PONG")
        return True

    def set_relay(self, on: bool) -> bool:
        return self.send_command("LED_ON" if on else "LED_OFF")

    def ping(self) -> bool:
        return self.send_command("PING")

    def close(self) -> None:
        self._stop_event.set()
        if self.relay_on:
            self.set_relay(False)
        logger.info("[SIM] Simulated ESP32 serial link closed.")
