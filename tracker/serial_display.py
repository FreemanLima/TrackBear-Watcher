"""Optional USB Serial sender for an ESP32-C3 OLED desk display.

Lazy-imports `pyserial` so colleagues without a display need zero extra packages.
"""

from __future__ import annotations

import json
import time
from typing import List, Optional, Tuple


def pyserial_available() -> bool:
    try:
        import serial

        return hasattr(serial, "Serial")
    except ImportError:
        return False


def list_serial_ports() -> List[Tuple[str, str]]:
    """Return list of (port_device, description) for connected USB serial devices."""
    if not pyserial_available():
        return []
    try:
        from serial.tools import list_ports

        return [
            (p.device, p.description or p.device)
            for p in sorted(list_ports.comports(), key=lambda x: x.device)
        ]
    except Exception:
        return []


def build_display_payload(
    *,
    today_words: int,
    pending_words: int,
    daily_goal: int,
    paused: bool,
) -> str:
    """Serialize a compact single-line JSON packet for the ESP32-C3 OLED."""
    data = {
        "today": max(0, int(today_words)),
        "pending": int(pending_words),
        "goal": max(1, int(daily_goal)),
        "paused": bool(paused),
    }
    return json.dumps(data, separators=(",", ":")) + "\n"


class SerialDisplaySender:
    """Maintains an optional non-blocking USB serial link to the ESP32-C3 OLED."""

    def __init__(self, baudrate: int = 115200, on_log=None) -> None:
        self.baudrate = baudrate
        self._on_log = on_log
        self._ser = None
        self._port: str = ""
        self._last_payload: str = ""
        self._last_send_ts: float = 0.0
        self._last_retry_ts: float = 0.0
        self._logged_error_port: str = ""

    def _emit(self, level: str, message: str) -> None:
        if self._on_log is not None:
            self._on_log(level, message)

    def close(self) -> None:
        if self._ser is not None:
            try:
                self._ser.close()
            except Exception:
                pass
            self._ser = None
        self._port = ""

    def _ensure_open(self, port: str, now: float) -> bool:
        if not port or not pyserial_available():
            return False
        if self._ser is not None and self._port == port and getattr(self._ser, "is_open", False):
            return True
        if (now - self._last_retry_ts) < 5.0:
            return False
        self._last_retry_ts = now
        self.close()
        try:
            import serial

            # dsrdtr=False / rtscts=False avoids accidentally resetting ESP32-C3 on connect
            ser = serial.Serial()
            ser.port = port
            ser.baudrate = self.baudrate
            ser.timeout = 0.1
            ser.write_timeout = 0.2
            ser.dtr = False
            ser.rts = False
            ser.open()
            self._ser = ser
            self._port = port
            self._last_payload = ""
            if self._logged_error_port == port:
                self._emit("info", f"USB display connected on {port}.")
                self._logged_error_port = ""
            return True
        except Exception as exc:
            self._ser = None
            self._port = ""
            if self._logged_error_port != port:
                self._logged_error_port = port
                self._emit("warn", f"USB display could not open {port}: {exc}")
            return False

    def send(
        self,
        *,
        enabled: bool,
        port: str,
        today_words: int,
        pending_words: int,
        daily_goal: int,
        paused: bool,
        now: Optional[float] = None,
    ) -> bool:
        """Send update when values change or every 10s as a keepalive. Never raises."""
        if not enabled or not port:
            if self._ser is not None:
                self.close()
            return False

        ts = now if now is not None else time.time()
        payload = build_display_payload(
            today_words=today_words,
            pending_words=pending_words,
            daily_goal=daily_goal,
            paused=paused,
        )
        if payload == self._last_payload and (ts - self._last_send_ts) < 10.0 and self._ser is not None:
            return False

        if not self._ensure_open(port, ts):
            return False

        try:
            self._ser.write(payload.encode("ascii"))
            self._last_payload = payload
            self._last_send_ts = ts
            return True
        except Exception:
            # Unplugged or busy -> close and retry quietly in 5s
            self.close()
            return False
