"""TrackBear Watcher — MicroPython USB OLED display v2.0 for ESP32-C3 (upload with Thonny).

Upload BOTH `ssd1306.py` and this file (saved as `main.py`) to the ESP32-C3 root in Thonny.
Disconnect/close Thonny after saving so TrackBear Watcher can open the COM port!

Features:
- Live word count, +pending / PAUSE, daily goal progress bar + checkmark at 100%
- Brief ~3s invert/sparkle celebration once per day upon reaching 100% goal
- 24-hour idle clock (HH:MM + date/words) after configured idle minutes, with gentle
  1-2px anti-burn-in pixel shift every minute (no blank-screen timeout)
- Manual Screen On/Off and brightness controlled directly from TrackBear Watcher
- On PC disconnect/quit: keeps ticking the clock offline if screen was ON, or stays OFF
  if you turned the screen OFF!
"""

import json
import sys
import time
import uselect
from machine import I2C, Pin

from ssd1306 import SSD1306_I2C

DISPLAY_VERSION = "2.0"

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

# Subtle anti-burn-in pixel shifts cycled every minute on the clock screen
SHIFT_OFFSETS = ((0, 0), (1, 0), (1, 1), (0, 1))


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


def draw_checkmark(x, y):
    """Draw a tiny 7x5 checkmark icon for 100% goal completion."""
    pts = ((0, 2), (1, 3), (2, 4), (3, 3), (4, 2), (5, 1), (6, 0))
    for dx, dy in pts:
        oled.pixel(x + dx, y + dy, 1)


def draw_waiting():
    oled.fill(0)
    if HEIGHT <= 40:
        oled.text("Bear v2", 0, 4, 1)
        oled.text("wait USB", 0, 18, 1)
    else:
        oled.text("TrackBear v2", 4, 10, 1)
        oled.text("Waiting USB..", 4, 28, 1)
    oled.show()


def draw_stats(today, pending, goal, paused):
    goal = max(1, int(goal))
    reached = today >= goal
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
        if len(big) <= 4:
            draw_big_text(big, 0, 2, scale=2)
        else:
            oled.text(big, 0, 6, 1)

        if reached:
            draw_checkmark(0, 23)
        sx = max(0, WIDTH - len(sub) * 8)
        oled.text(sub, sx, 22, 1)

        bar_y, bar_h = 32, 7
        oled.rect(0, bar_y, WIDTH, bar_h, 1)
        fill_w = int((WIDTH - 2) * frac)
        if fill_w > 0:
            oled.fill_rect(1, bar_y + 1, fill_w, bar_h - 2, 1)

    elif HEIGHT <= 32:
        draw_big_text(big, 0, 2, scale=2)
        if reached:
            draw_checkmark(WIDTH - len(sub) * 8 - 10, 10)
        oled.text(sub, max(0, WIDTH - len(sub) * 8), 8, 1)
        oled.rect(0, 23, WIDTH, 8, 1)
        fill_w = int((WIDTH - 2) * frac)
        if fill_w > 0:
            oled.fill_rect(1, 24, fill_w, 6, 1)

    else:
        oled.text("PAUSED" if paused else "TODAY", 0, 2, 1)
        if not paused and pending != 0:
            pt = "{:+d}".format(int(pending))
            oled.text(pt, WIDTH - len(pt) * 8, 2, 1)
        draw_big_text(big, 0, 18, scale=3 if len(big) <= 5 else 2)
        pct = "100%!" if reached else "{}%".format(int(frac * 100))
        oled.text(pct, WIDTH - len(pct) * 8, 40, 1)
        oled.rect(0, 52, WIDTH, 10, 1)
        fill_w = int((WIDTH - 2) * frac)
        if fill_w > 0:
            oled.fill_rect(1, 53, fill_w, 8, 1)

    oled.show()


def draw_clock(time_str, date_str, today, minute_index):
    ox, oy = SHIFT_OFFSETS[minute_index % len(SHIFT_OFFSETS)]
    oled.fill(0)

    if WIDTH <= 72 and HEIGHT <= 40:
        # 5 chars ("HH:MM") * 8px = 40px wide; draw at 1x centered-ish or custom crisp 2x digits
        # Compact 2x HH:MM without wide colon: 4 digits (4*14=56) + 6px colon = 62px fits 72px cleanly!
        parts = time_str.split(":")
        if len(parts) == 2 and len(parts[0]) == 2 and len(parts[1]) == 2:
            x = 2 + ox
            y = 4 + oy
            draw_big_text(parts[0], x, y, scale=2)
            # Crisp 2x2 colon dots
            cx = x + 32 + 1
            oled.fill_rect(cx, y + 4, 2, 2, 1)
            oled.fill_rect(cx, y + 10, 2, 2, 1)
            draw_big_text(parts[1], cx + 4, y, scale=2)
        else:
            oled.text(time_str, 14 + ox, 8 + oy, 1)

        # Bottom line: alternate date or today's word count cleanly, or compact "29Dec 420"
        short_date = date_str.replace(" ", "")[:5]
        words_txt = "{}w".format(int(today))
        # Fit both if they fit in 9 chars (72px), else show words if >0 or date
        if len(short_date) + 1 + len(words_txt) <= 9:
            footer = "{} {}".format(short_date, words_txt)
        elif today > 0:
            footer = "{} {}".format(date_str[:2], words_txt)
        else:
            footer = date_str[:9]
        fx = max(0, (WIDTH - len(footer) * 8) // 2 + ox)
        oled.text(footer[:9], min(fx, max(0, WIDTH - len(footer[:9]) * 8)), 28 + oy, 1)

    elif HEIGHT <= 32:
        draw_big_text(time_str, 4 + ox, 2 + oy, scale=2)
        footer = "{} {}w".format(date_str, int(today))
        oled.text(footer[:16], 4 + ox, 22 + oy, 1)

    else:
        draw_big_text(time_str, 6 + ox, 8 + oy, scale=3)
        footer = "{}  {} words".format(date_str, int(today))
        oled.text(footer[:16], 4 + ox, 44 + oy, 1)

    oled.show()


def play_celebration(today, goal):
    """Brief ~3s invert/sparkle flash when hitting 100% of daily goal."""
    oled.fill(0)
    if WIDTH <= 72 and HEIGHT <= 40:
        draw_big_text("GOAL", 4, 4, scale=2)
        sub = "{}/{}".format(int(today), int(goal))
        oled.text(sub[:9], max(0, (WIDTH - len(sub[:9]) * 8) // 2), 26, 1)
    else:
        draw_big_text("GOAL!", 8, 8, scale=2)
        oled.text("{}/{}".format(int(today), int(goal)), 8, 30, 1)
    oled.show()

    # 3 crisp invert pulses (~2.7s total)
    for _ in range(3):
        oled.invert(True)
        time.sleep_ms(450)
        oled.invert(False)
        time.sleep_ms(450)


def format_offline_time(base_sec, base_ticks_ms):
    elapsed_sec = time.ticks_diff(time.ticks_ms(), base_ticks_ms) // 1000
    cur_sec = (base_sec + elapsed_sec) % 86400
    hh = cur_sec // 3600
    mm = (cur_sec % 3600) // 60
    return "{:02d}:{:02d}".format(hh, mm), cur_sec // 60


def main():
    poller = uselect.poll()
    poller.register(sys.stdin, uselect.POLLIN)

    today = 0
    pending = 0
    goal = 500
    paused = False
    screen_on = True
    bright = 192
    mode = "stats"
    time_str = "00:00"
    date_str = ""
    synced_sec = None
    synced_ticks_ms = time.ticks_ms()

    got_data = False
    offline_clock_active = False
    last_packet_ms = time.ticks_ms()
    last_render_key = None
    last_offline_min = -1
    buf = ""

    oled.contrast(bright)
    draw_waiting()

    while True:
        events = poller.poll(250)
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
                        new_screen = bool(data.get("screen", screen_on))
                        new_bright = max(10, min(255, int(data.get("bright", bright))))
                        mode = str(data.get("mode", mode))
                        time_str = str(data.get("time", time_str))
                        date_str = str(data.get("date", date_str))
                        celebrate = bool(data.get("celebrate", False))
                        if "sec" in data:
                            synced_sec = int(data["sec"]) % 86400
                            synced_ticks_ms = time.ticks_ms()

                        got_data = True
                        offline_clock_active = False
                        last_packet_ms = time.ticks_ms()

                        if new_bright != bright:
                            bright = new_bright
                            oled.contrast(bright)

                        if new_screen != screen_on:
                            screen_on = new_screen
                            if screen_on:
                                oled.poweron()
                                last_render_key = None
                            else:
                                oled.poweroff()

                        if screen_on:
                            if celebrate:
                                play_celebration(today, goal)
                                last_render_key = None
                            min_idx = (synced_sec // 60) if synced_sec is not None else 0
                            render_key = (mode, today, pending, goal, paused, time_str, date_str)
                            if render_key != last_render_key:
                                last_render_key = render_key
                                if mode == "clock":
                                    draw_clock(time_str, date_str, today, min_idx)
                                else:
                                    draw_stats(today, pending, goal, paused)
                    except Exception:
                        pass
            elif ch and ch != "\r" and len(buf) < 320:
                buf += ch
        elif got_data and time.ticks_diff(time.ticks_ms(), last_packet_ms) > 45_000:
            # USB disconnected / app quit:
            # - If screen was OFF, keep it OFF until PC returns!
            # - If screen was ON and we have a synced clock, keep ticking the clock offline!
            if screen_on and synced_sec is not None:
                off_time, off_min = format_offline_time(synced_sec, synced_ticks_ms)
                if not offline_clock_active or off_min != last_offline_min:
                    offline_clock_active = True
                    last_offline_min = off_min
                    last_render_key = None
                    draw_clock(off_time, date_str, today, off_min)


main()
