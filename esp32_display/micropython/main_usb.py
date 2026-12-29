"""TrackBear Watcher — MicroPython USB OLED display v2.2 with Idle Pixel Cat for ESP32-C3.

Upload BOTH `ssd1306.py` and this file (`main.py`) to the ESP32-C3 root in Thonny.
Disconnect/close Thonny after saving so TrackBear Watcher can open the COM port!

Features:
- Writing (`stats` mode): Big bold today's word count, +pending / PAUSE / /goal,
  crisp progress bar + checkmark at 100%, brief ~3s invert celebration once per day
- Idle / Clock (`clock` mode): Small 24h clock in the top-left corner + a big cozy
  animated pixel cat filling ~80% of the screen (sitting & blinking with swishing tail,
  playing with a yarn ball, and curling up sleeping with floating zZ!)
- Gentle 1px anti-burn-in pixel shift on the clock every minute (no blank-screen timeout)
- Manual Screen On/Off and brightness controlled from TrackBear Watcher
- On PC disconnect/quit: keeps the idle cat + offline clock running if screen was ON,
  or stays OFF if you turned the screen OFF!
"""

import json
import sys
import time
import uselect
from machine import I2C, Pin

from ssd1306 import SSD1306_I2C

DISPLAY_VERSION = "2.2"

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

SHIFT_OFFSETS = ((0, 0), (1, 0), (1, 1), (0, 1))

# ── Big Pixel Cat Sprites (drawn at 2x scale = ~36x28px on 72x40 OLED!) ──────
# Sitting cat (18x14) — pointy ears, big cute eyes, whiskers, tail on left
CAT_SIT_OPEN = (
    "......##....##....",
    "......###..###....",
    "......########....",
    ".....##.####.##...",
    ".....##########...",
    "....###..##..###..",
    ".....##########...",
    ".....##########...",
    ".##...########....",
    "#....##########...",
    "#...###########...",
    ".##.###########...",
    "....####.##.###...",
    "....###..##..##...",
)

CAT_SIT_BLINK = (
    "......##....##....",
    "......###..###....",
    "......########....",
    ".....##########...",
    ".....##.####.##...",
    "....###..##..###..",
    ".....##########...",
    ".....##########...",
    "..##..########....",
    ".#...##########...",
    ".#..###########...",
    "..#.###########...",
    "....####.##.###...",
    "....###..##..##...",
)

CAT_SIT_TAIL2 = (
    "......##....##....",
    "......###..###....",
    "......########....",
    ".....##.####.##...",
    ".....##########...",
    "....###..##..###..",
    ".....##########...",
    ".#...##########...",
    "#.....########....",
    "#....##########...",
    ".#..###########...",
    "..#############...",
    "....####.##.###...",
    "....###..##..##...",
)

# Playing cat reaching left to bat a yarn ball (18x14)
CAT_PLAY_A = (
    ".......##....##...",
    ".......###..###...",
    ".......########...",
    "......##.####.##..",
    "......##########..",
    ".....###..##..###.",
    "......##########..",
    "....############..",
    "..#####.########..",
    ".####..##########.",
    ".......##########.",
    "......###########.",
    "......####.##.###.",
    "......###..##..##.",
)

CAT_PLAY_B = (
    ".......##....##...",
    ".......###..###...",
    ".......########...",
    "......##.####.##..",
    "......##########..",
    ".....###..##..###.",
    "......##########..",
    ".....###########..",
    "...####.########..",
    "....###.#########.",
    "......###########.",
    "......###########.",
    "......####.##.###.",
    "......###..##..##.",
)

# Curled up sleeping cat loaf (20x11 -> 40x22 at 2x scale)
CAT_SLEEP_A = (
    "....##...##.........",
    "....###.###.........",
    "....#######.........",
    "...#########........",
    "...##.###.##.####...",
    "...###############..",
    "..#################.",
    ".##################.",
    ".#################..",
    "..###############...",
    "...#############....",
)

CAT_SLEEP_B = (
    "....................",
    "....##...##.........",
    "....###.###.........",
    "....#######..###....",
    "...#########..###...",
    "...##.###.##.#####..",
    "..################..",
    ".##################.",
    ".#################..",
    "..###############...",
    "...#############....",
)

YARN_BALL = (
    ".##.",
    "#..#",
    "##.#",
    ".##.",
)


def draw_sprite(rows, x, y, scale=1):
    for ry, row in enumerate(rows):
        for rx, ch in enumerate(row):
            if ch == "#":
                px = x + rx * scale
                py = y + ry * scale
                if px + scale <= 0 or py + scale <= 0 or px >= WIDTH or py >= HEIGHT:
                    continue
                if scale == 1:
                    oled.pixel(px, py, 1)
                else:
                    oled.fill_rect(px, py, scale, scale, 1)


def draw_tiny_z(x, y, big=False):
    if big:
        pts = (
            (0, 0), (1, 0), (2, 0), (3, 0),
            (2, 1), (1, 2),
            (0, 3), (1, 3), (2, 3), (3, 3),
        )
    else:
        pts = ((0, 0), (1, 0), (2, 0), (1, 1), (0, 2), (1, 2), (2, 2))
    for dx, dy in pts:
        px, py = x + dx, y + dy
        if 0 <= px < WIDTH and 0 <= py < HEIGHT:
            oled.pixel(px, py, 1)


def draw_big_text(text, x, y, scale=2):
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
    pts = ((0, 2), (1, 3), (2, 4), (3, 3), (4, 2), (5, 1), (6, 0))
    for dx, dy in pts:
        oled.pixel(x + dx, y + dy, 1)


def draw_waiting():
    oled.fill(0)
    if HEIGHT <= 40:
        oled.text("Bear", 0, 4, 1)
        oled.text("wait USB", 0, 20, 1)
    else:
        oled.text("TrackBear", 4, 10, 1)
        oled.text("Waiting USB..", 4, 28, 1)
    oled.show()


def draw_stats(today, pending, goal, paused):
    """Big, clean word tracker layout (no pet while actively writing)."""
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


def draw_idle_cat_clock(time_str, today, minute_index, frame=0, paused=False):
    """Idle/Clock mode: small 24h clock in top-left corner + big cozy animated pixel cat!"""
    ox, oy = SHIFT_OFFSETS[minute_index % len(SHIFT_OFFSETS)]
    oled.fill(0)

    # Small crisp 24h clock tucked neatly in the top-left corner (40x8px)
    oled.text(time_str[:5], ox, oy, 1)

    # Cycle cat activity every ~30 seconds (50 frames @ 600ms):
    # 0 = sitting & blinking w/ swishing tail, 1 = playing w/ yarn ball, 2 = sleeping w/ zZ
    if paused:
        activity = 2
    else:
        activity = (frame // 50) % 3

    scale = 2 if HEIGHT >= 38 else 1

    if WIDTH <= 72 and HEIGHT <= 40:
        if activity == 0:
            # Big sitting cat (~36x28) filling lower-right 80%
            if frame % 9 == 0:
                sprite = CAT_SIT_BLINK
            elif frame % 4 < 2:
                sprite = CAT_SIT_OPEN
            else:
                sprite = CAT_SIT_TAIL2
            draw_sprite(sprite, 33, 11, scale=2)
            # Tiny word count tucked cleanly on the left when > 0
            if today > 0:
                wt = "{}w".format(int(today))
                if len(wt) <= 4:
                    oled.text(wt, ox, 30, 1)

        elif activity == 1:
            # Playful cat swatting a rolling yarn ball!
            swat = (frame % 2 == 0)
            draw_sprite(CAT_PLAY_A if swat else CAT_PLAY_B, 34, 11, scale=2)
            # Yarn ball rolls back and forth on the left side
            ball_x = (6, 10, 14, 18, 14, 10)[frame % 6]
            ball_y = 30 if swat else 31
            draw_sprite(YARN_BALL, ball_x, ball_y, scale=2)

        else:
            # Cozy curled-up sleeping cat (40x22) with floating z / Z
            sprite = CAT_SLEEP_A if (frame % 4 < 2) else CAT_SLEEP_B
            draw_sprite(sprite, 26, 17, scale=2)
            z_phase = frame % 3
            draw_tiny_z(52, 12 - z_phase, big=False)
            draw_tiny_z(59, 6 - z_phase, big=True)
            if today > 0:
                wt = "{}w".format(int(today))
                if len(wt) <= 3:
                    oled.text(wt, ox, 30, 1)

    elif HEIGHT <= 32:
        if activity == 2:
            draw_sprite(CAT_SLEEP_A if frame % 4 < 2 else CAT_SLEEP_B, 72, 18, scale=1)
            draw_tiny_z(96, 12 - (frame % 3), big=False)
        elif activity == 1:
            draw_sprite(CAT_PLAY_A if frame % 2 == 0 else CAT_PLAY_B, 86, 16, scale=1)
            draw_sprite(YARN_BALL, 64 + (frame % 4) * 3, 26, scale=1)
        else:
            draw_sprite(CAT_SIT_BLINK if frame % 9 == 0 else CAT_SIT_OPEN, 86, 16, scale=1)

    else:
        # 128x64 roomy layout
        if activity == 2:
            draw_sprite(CAT_SLEEP_A if frame % 4 < 2 else CAT_SLEEP_B, 44, 34, scale=2)
            draw_tiny_z(92, 24 - (frame % 3), big=False)
            draw_tiny_z(100, 16 - (frame % 3), big=True)
        elif activity == 1:
            draw_sprite(CAT_PLAY_A if frame % 2 == 0 else CAT_PLAY_B, 64, 28, scale=2)
            draw_sprite(YARN_BALL, 26 + (frame % 4) * 5, 48, scale=2)
        else:
            draw_sprite(CAT_SIT_BLINK if frame % 9 == 0 else CAT_SIT_OPEN, 58, 28, scale=2)
        if today > 0:
            oled.text("{}w".format(int(today)), ox, 54, 1)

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
    synced_sec = None
    synced_ticks_ms = time.ticks_ms()

    got_data = False
    offline_clock_active = False
    last_packet_ms = time.ticks_ms()
    last_anim_ms = time.ticks_ms()
    last_stats_key = None
    frame = 0
    buf = ""

    oled.contrast(bright)
    draw_waiting()

    while True:
        needs_redraw = False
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
                        new_screen = bool(data.get("screen", screen_on))
                        new_bright = max(10, min(255, int(data.get("bright", bright))))
                        mode = str(data.get("mode", mode))
                        time_str = str(data.get("time", time_str))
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
                                last_stats_key = None
                            else:
                                oled.poweroff()

                        if screen_on and celebrate:
                            play_celebration(today, goal)
                            last_stats_key = None

                        needs_redraw = True
                    except Exception:
                        pass
            elif ch and ch != "\r" and len(buf) < 320:
                buf += ch

        now_ms = time.ticks_ms()
        if time.ticks_diff(now_ms, last_anim_ms) >= 600:
            last_anim_ms = now_ms
            frame = (frame + 1) % 6000
            if offline_clock_active or mode == "clock":
                needs_redraw = True

        if not screen_on or not got_data:
            continue

        # Offline fallback if USB drops for > 45s while screen was ON -> show idle cat + clock!
        if time.ticks_diff(now_ms, last_packet_ms) > 45_000 and synced_sec is not None:
            offline_clock_active = True

        if not needs_redraw:
            continue

        if offline_clock_active and synced_sec is not None:
            last_stats_key = None
            off_time, off_min = format_offline_time(synced_sec, synced_ticks_ms)
            draw_idle_cat_clock(off_time, today, off_min, frame=frame, paused=False)
        elif mode == "clock":
            last_stats_key = None
            min_idx = (synced_sec // 60) if synced_sec is not None else 0
            draw_idle_cat_clock(time_str, today, min_idx, frame=frame, paused=paused)
        else:
            stats_key = (today, pending, goal, paused)
            if stats_key != last_stats_key:
                last_stats_key = stats_key
                draw_stats(today, pending, goal, paused)


main()
