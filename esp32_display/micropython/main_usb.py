"""TrackBear Watcher — MicroPython OLED display for ESP32-C3 (upload with Thonny).

Upload BOTH `ssd1306.py` and `main.py` to the ESP32-C3 root in Thonny.
Disconnect Thonny after saving so TrackBear Watcher can open the COM port!
"""

import json
import sys
import time
import uselect
from machine import I2C, Pin

from ssd1306 import SSD1306_I2C

# ── Configure your OLED here ─────────────────────────────────────────────────
# Default: tiny 0.42" ESP32-C3 OLED (72x40, column offset 28, SDA=5, SCL=6)
WIDTH = 72
HEIGHT = 40
COL_OFFSET = 28
SDA_PIN = 5
SCL_PIN = 6
I2C_ADDR = 0x3C

# For 0.91" 128x32 OLED, use: WIDTH=128, HEIGHT=32, COL_OFFSET=0
# For 0.96" 128x64 OLED, use: WIDTH=128, HEIGHT=64, COL_OFFSET=0

i2c = I2C(0, sda=Pin(SDA_PIN), scl=Pin(SCL_PIN), freq=400_000)
oled = SSD1306_I2C(WIDTH, HEIGHT, i2c, addr=I2C_ADDR, col_offset=COL_OFFSET)


def draw_big_text(text, x, y, scale=2):
    """Draw scaled 8x8 bitmap text using the built-in framebuffer font."""
    import framebuf

    tw = len(text) * 8
    buf = bytearray(tw)
    fb = framebuf.FrameBuffer(buf, tw, 8, framebuf.MONO_VLSB)
    fb.text(text, 0, 0, 1)
    for px in range(tw):
        for py in range(8):
            if fb.pixel(px, py):
                oled.fill_rect(x + px * scale, y + py * scale, scale, scale, 1)


def draw_waiting():
    oled.fill(0)
    if HEIGHT <= 40:
        oled.text("Bear", 0, 4, 1)
        oled.text("wait USB", 0, 18, 1)
    else:
        oled.text("TrackBear", 4, 10, 1)
        oled.text("Waiting USB..", 4, 28, 1)
    oled.show()


def draw_stats(today, pending, goal, paused):
    goal = max(1, int(goal))
    frac = max(0.0, min(1.0, float(today) / float(goal)))
    big = str(int(today))

    if paused:
        sub = "PAUSE"
    elif pending > 0:
        sub = "+{}".format(int(pending))
    elif pending < 0:
        sub = str(int(pending))
    else:
        sub = "/{}".format(goal)

    oled.fill(0)

    if WIDTH <= 72 and HEIGHT <= 40:
        # Compact 72x40 layout (fits up to 4 large digits, shrinks gracefully at 10000+)
        if len(big) <= 4:
            draw_big_text(big, 0, 2, scale=2)
        else:
            oled.text(big, 0, 6, 1)

        sx = max(0, WIDTH - len(sub) * 8)
        oled.text(sub, sx, 22, 1)

        bar_y, bar_h = 32, 7
        oled.rect(0, bar_y, WIDTH, bar_h, 1)
        fill_w = int((WIDTH - 2) * frac)
        if fill_w > 0:
            oled.fill_rect(1, bar_y + 1, fill_w, bar_h - 2, 1)

    elif HEIGHT <= 32:
        # Wide 128x32 layout
        draw_big_text(big, 0, 2, scale=2)
        oled.text(sub, max(0, WIDTH - len(sub) * 8), 8, 1)
        oled.rect(0, 23, WIDTH, 8, 1)
        fill_w = int((WIDTH - 2) * frac)
        if fill_w > 0:
            oled.fill_rect(1, 24, fill_w, 6, 1)

    else:
        # Roomy 128x64 layout
        oled.text("PAUSED" if paused else "TODAY", 0, 2, 1)
        if not paused and pending != 0:
            pt = "{:+d}".format(int(pending))
            oled.text(pt, WIDTH - len(pt) * 8, 2, 1)
        draw_big_text(big, 0, 18, scale=3 if len(big) <= 5 else 2)
        pct = "{}%".format(int(frac * 100))
        oled.text(pct, WIDTH - len(pct) * 8, 40, 1)
        oled.rect(0, 52, WIDTH, 10, 1)
        fill_w = int((WIDTH - 2) * frac)
        if fill_w > 0:
            oled.fill_rect(1, 53, fill_w, 8, 1)

    oled.show()


def main():
    poller = uselect.poll()
    poller.register(sys.stdin, uselect.POLLIN)

    today = 0
    pending = 0
    goal = 500
    paused = False
    got_data = False
    last_payload = None
    screen_off = False
    oled_sleep_ms = 3600 * 1000  # Turn OLED off after 1 hour of no change
    last_packet_ms = time.ticks_ms()
    last_activity_ms = time.ticks_ms()
    buf = ""

    draw_waiting()

    while True:
        events = poller.poll(200)
        if events:
            ch = sys.stdin.read(1)
            if ch == "\n":
                line = buf.strip()
                buf = ""
                if line.startswith("{"):
                    try:
                        data = json.loads(line)
                        today = int(data.get("today", today))
                        pending = int(data.get("pending", pending))
                        goal = max(1, int(data.get("goal", goal)))
                        paused = bool(data.get("paused", paused))
                        cur = (today, pending, goal, paused)
                        got_data = True
                        last_packet_ms = time.ticks_ms()
                        if cur != last_payload:
                            last_payload = cur
                            last_activity_ms = time.ticks_ms()
                            if screen_off:
                                oled.poweron()
                                screen_off = False
                            draw_stats(today, pending, goal, paused)
                    except Exception:
                        pass
            elif ch and ch != "\r" and len(buf) < 200:
                buf += ch
        elif got_data and time.ticks_diff(time.ticks_ms(), last_packet_ms) > 45_000:
            got_data = False
            last_payload = None
            if not screen_off:
                draw_waiting()

        if not screen_off and time.ticks_diff(time.ticks_ms(), last_activity_ms) >= oled_sleep_ms:
            oled.poweroff()
            screen_off = True


main()
