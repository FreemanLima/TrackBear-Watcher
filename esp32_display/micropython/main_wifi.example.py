"""TrackBear Watcher — Wireless Wi-Fi MicroPython OLED display for ESP32-C3.

1. Copy this file to `main.py` on your ESP32-C3 root in Thonny.
2. Upload `ssd1306.py` alongside it.
3. Fill in your own Wi-Fi credentials and Endpoint URL from TrackBear Watcher
   (Settings -> Desk Display). Never commit your personal `main.py` with passwords!
"""

import gc
import time
import network
import urequests
from machine import I2C, Pin

from ssd1306 import SSD1306_I2C

DISPLAY_VERSION = "1.5"
OLED_SLEEP_SECONDS = 3600  # Turn OLED off after 1 hour of no change (prevents burn-in)
last_payload = None

# ── Wi-Fi & TrackBear Watcher URL ────────────────────────────────────────────
# Tried in order: (ssid, password, stats_url)
# Tip: Windows Mobile Hotspot always uses http://192.168.137.1:8765/stats
WIFI_NETWORKS = (
    ("YOUR_WIFI_NAME", "YOUR_WIFI_PASSWORD", "http://192.168.1.100:8765/stats"),
    # Optional fallback network (e.g. Windows Mobile Hotspot):
    # ("YOUR_HOTSPOT_NAME", "YOUR_HOTSPOT_PASSWORD", "http://192.168.137.1:8765/stats"),
)
STATS_URL = "http://192.168.1.100:8765/stats"
# 5s feels snappy on monitor/USB 5V power; bump to 15-30s on battery
POLL_SECONDS = 5

# ── Configure your OLED here ─────────────────────────────────────────────────
# Default: tiny 0.42" ESP32-C3 OLED (72x40, column offset 28, SDA=5, SCL=6)
WIDTH = 72
HEIGHT = 40
COL_OFFSET = 28
SDA_PIN = 5
SCL_PIN = 6
I2C_ADDR = 0x3C

# For 0.91" 128x32 OLED: WIDTH=128, HEIGHT=32, COL_OFFSET=0
# For 0.96" 128x64 OLED: WIDTH=128, HEIGHT=64, COL_OFFSET=0

i2c = I2C(0, sda=Pin(SDA_PIN), scl=Pin(SCL_PIN), freq=400_000)
oled = SSD1306_I2C(WIDTH, HEIGHT, i2c, addr=I2C_ADDR, col_offset=COL_OFFSET)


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


def draw_status(line1, line2):
    global last_payload
    # U2: clear last_payload so the display always redraws when the app returns
    last_payload = None
    oled.fill(0)
    if HEIGHT <= 40:
        oled.text(line1[:9], 0, 6, 1)
        oled.text(line2[:9], 0, 20, 1)
    else:
        oled.text(line1, 4, 12, 1)
        oled.text(line2, 4, 28, 1)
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
        if len(big) <= 4:
            draw_big_text(big, 0, 2, scale=2)
        else:
            oled.text(big, 0, 6, 1)
        oled.text(sub, max(0, WIDTH - len(sub) * 8), 22, 1)
        oled.rect(0, 32, WIDTH, 7, 1)
        fill_w = int((WIDTH - 2) * frac)
        if fill_w > 0:
            oled.fill_rect(1, 33, fill_w, 5, 1)
    elif HEIGHT <= 32:
        draw_big_text(big, 0, 2, scale=2)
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
        pct = "{}%".format(int(frac * 100))
        oled.text(pct, WIDTH - len(pct) * 8, 40, 1)
        oled.rect(0, 52, WIDTH, 10, 1)
        fill_w = int((WIDTH - 2) * frac)
        if fill_w > 0:
            oled.fill_rect(1, 53, fill_w, 8, 1)
    oled.show()


def _try_connect(wlan, ssid, password, txpower=None):
    print("Trying SSID:", repr(ssid), "txpower:", txpower)
    try:
        wlan.disconnect()
    except Exception:
        pass
    wlan.active(False)
    time.sleep(0.3)
    wlan.active(True)
    time.sleep(0.2)
    try:
        wlan.config(pm=0)
    except Exception:
        pass
    if txpower is not None:
        try:
            wlan.config(txpower=txpower)
        except Exception:
            pass
    wlan.connect(ssid, password)
    for i in range(24):
        st = wlan.status()
        if wlan.isconnected():
            print("Wi-Fi connected to", repr(ssid), "IP:", wlan.ifconfig()[0])
            return True
        if st in (201, 202, 203, 204) and i >= 10:
            print("WiFi status:", st, "after", i + 1, "ticks")
            return False
        time.sleep(0.5)
    print("Timed out. Final status:", wlan.status())
    return False


def url_for(wlan, default):
    # U3: look up the URL matching the active SSID after soft reboot / reconnect
    try:
        joined = wlan.config("ssid")
    except Exception:
        return default
    for entry in WIFI_NETWORKS:
        if entry[0] == joined and len(entry) > 2:
            return entry[2]
    return default


def connect_wifi(current_url=STATS_URL):
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    if wlan.isconnected():
        return wlan, url_for(wlan, current_url)
    draw_status("WiFi", "joining")

    candidates = list(WIFI_NETWORKS)
    wanted = {entry[0] for entry in candidates}

    seen = {}
    try:
        for net in wlan.scan():
            name = net[0].decode("utf-8", "ignore")
            seen[name] = (net[2], net[3], net[4])
            if name in wanted:
                print("Found", repr(name), "ch:", net[2], "rssi:", net[3], "auth:", net[4])
    except Exception as exc:
        print("Scan error:", exc)

    for entry in candidates:
        ssid, password = entry[0], entry[1]
        url = entry[2] if len(entry) > 2 else STATS_URL
        if seen and ssid not in seen:
            continue
        for txp in (None, 11.0, 8.5):
            if _try_connect(wlan, ssid, password, txpower=txp):
                return wlan, url

    print("Wi-Fi failed. Final status:", wlan.status())
    return wlan, STATS_URL


def main():
    global last_payload
    print("TrackBear OLED v" + DISPLAY_VERSION)
    active_url = STATS_URL
    fail_count = 0
    screen_off = False
    last_activity_ms = time.ticks_ms()
    oled_sleep_ms = OLED_SLEEP_SECONDS * 1000

    while True:
        wlan, active_url = connect_wifi(active_url)
        if not wlan.isconnected():
            if not screen_off:
                draw_status("WiFi err", "s=" + str(wlan.status()))
            time.sleep(5)
            continue

        resp = None
        try:
            resp = urequests.get(active_url, headers={"Connection": "close"}, timeout=6)
            if resp.status_code == 200:
                data = resp.json()
                cur = (
                    int(data.get("today", 0)),
                    int(data.get("pending", 0)),
                    int(data.get("goal", 500)),
                    bool(data.get("paused", False)),
                )
                fail_count = 0
                if cur != last_payload:
                    last_payload = cur
                    last_activity_ms = time.ticks_ms()
                    if screen_off:
                        oled.poweron()
                        screen_off = False
                        print("OLED waking up")
                    print("Updated stats:", cur)
                    draw_stats(*cur)
            else:
                fail_count += 1
                print("HTTP error:", resp.status_code)
                if fail_count >= 3 and not screen_off:
                    draw_status("App", "HTTP {}".format(resp.status_code))
        except Exception as exc:
            fail_count += 1
            print("Fetch error ({}/3):".format(fail_count), exc)
            if fail_count >= 3 and not screen_off:
                draw_status("Bear", "no app")
        finally:
            if resp is not None:
                try:
                    resp.close()
                except Exception:
                    pass
            gc.collect()

        if not screen_off and time.ticks_diff(time.ticks_ms(), last_activity_ms) >= oled_sleep_ms:
            oled.poweroff()
            screen_off = True
            print("OLED sleeping (idle 1h)")

        time.sleep(POLL_SECONDS)


main()
