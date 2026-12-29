"""Optional USB Serial sender for an ESP32-C3 OLED desk display.

Lazy-imports `pyserial` so colleagues without a display need zero extra packages.
"""

from __future__ import annotations

import json
import time
from datetime import datetime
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


def brightness_pct_to_contrast(pct: int) -> int:
    """Convert user-friendly 10..100% brightness into SSD1306 contrast (25..255)."""
    clamped = max(10, min(100, int(pct)))
    return int(round(clamped * 255 / 100))


def build_display_payload(
    *,
    today_words: int,
    pending_words: int,
    daily_goal: int,
    paused: bool,
    screen_on: bool = True,
    brightness_pct: int = 75,
    mode: str = "stats",
    celebrate: bool = False,
    now_dt: Optional[datetime] = None,
) -> str:
    """Serialize a compact single-line JSON packet for the ESP32-C3 OLED."""
    dt = now_dt or datetime.now()
    # Local wall-clock seconds since midnight so the ESP can tick accurately offline
    local_sec = dt.hour * 3600 + dt.minute * 60 + dt.second
    data = {
        "today": max(0, int(today_words)),
        "pending": int(pending_words),
        "goal": max(1, int(daily_goal)),
        "paused": bool(paused),
        "screen": bool(screen_on),
        "bright": brightness_pct_to_contrast(brightness_pct),
        "mode": "clock" if mode == "clock" else "stats",
        "time": dt.strftime("%H:%M"),
        "date": dt.strftime("%d %b"),
        "sec": local_sec,
        "celebrate": bool(celebrate),
    }
    return json.dumps(data, separators=(",", ":")) + "\n"


class SerialDisplaySender:
    """Maintains an optional non-blocking USB serial link to the ESP32-C3 OLED."""

    def __init__(self, baudrate: int = 115200, on_log=None) -> None:
        self.baudrate = baudrate
        self._on_log = on_log
        self._ser = None
        self._port: str = ""
        self._last_state_key: str = ""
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

            # dtr=False / rts=False avoids accidentally resetting ESP32-C3 on connect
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
            self._last_state_key = ""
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
        screen_on: bool = True,
        brightness_pct: int = 75,
        mode: str = "stats",
        celebrate: bool = False,
        force: bool = False,
        now: Optional[float] = None,
        now_dt: Optional[datetime] = None,
    ) -> bool:
        """Send update on any state/minute change, force, or every 15s keepalive. Never raises."""
        if not enabled or not port:
            if self._ser is not None:
                self.close()
            return False

        ts = now if now is not None else time.time()
        dt = now_dt or datetime.now()
        state_key = (
            f"{today_words}|{pending_words}|{daily_goal}|{paused}|"
            f"{screen_on}|{brightness_pct}|{mode}|{celebrate}|{dt.strftime('%H:%M|%d %b')}"
        )
        if (
            not force
            and not celebrate
            and state_key == self._last_state_key
            and (ts - self._last_send_ts) < 15.0
            and self._ser is not None
        ):
            return False

        if not self._ensure_open(port, ts):
            return False

        payload = build_display_payload(
            today_words=today_words,
            pending_words=pending_words,
            daily_goal=daily_goal,
            paused=paused,
            screen_on=screen_on,
            brightness_pct=brightness_pct,
            mode=mode,
            celebrate=celebrate,
            now_dt=dt,
        )
        try:
            self._ser.write(payload.encode("ascii"))
            self._last_state_key = state_key
            self._last_send_ts = ts
            return True
        except Exception:
            self.close()
            return False
