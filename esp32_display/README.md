# ESP32-C3 OLED Desk Display

A tiny USB- or Wi-Fi-powered desk companion for **TrackBear Watcher** that displays:
- **Today's total words** (logged + pending)
- **Pending unsent delta** (`+35`) or **`PAUSE`**
- A crisp **daily goal progress bar**

---

## Option 1: USB Serial (MicroPython + Thonny)

1. Install MicroPython on your ESP32-C3 in **Thonny** (*Tools → Options → Interpreter → MicroPython (ESP32) → Install or update MicroPython*).
2. Upload [ssd1306.py](micropython/ssd1306.py) and `main_usb.py` *(renamed to **`main.py`** on the board)*.
   - Default config matches the tiny **0.42" 72×40** ESP32-C3 OLED (`COL_OFFSET=28, SDA=5, SCL=6`).
   - Edit `WIDTH` / `HEIGHT` / `COL_OFFSET` at the top if yours is `128x32` or `128x64`.
3. Close/disconnect Thonny so TrackBear Watcher can open the COM port.
4. Open **TrackBear Watcher → Settings → Desk Display**, check **Send today's words & goal over USB Serial**, pick your **COM Port**, set your **Daily goal**, and save!

---

## Option 2: Wireless Wi-Fi (MicroPython + Thonny — zero extra desk cables!)

1. In **TrackBear Watcher → Settings → Desk Display**:
   - Check **Serve read-only stats over local Wi-Fi (no API key exposed)** and click **Save Settings**.
   - Copy the **Endpoint URL** shown (e.g. `http://192.168.1.42:8765/stats`).
2. Copy [micropython/main_wifi.example.py](micropython/main_wifi.example.py) to `main.py` and fill in your `WIFI_NETWORKS` `(ssid, password, stats_url)`.
   - *Tip:* If your desk router is far away, **Windows Mobile Hotspot** works great and always uses `http://192.168.137.1:8765/stats`. Remember to turn **Power saving** off in Mobile Hotspot settings.
3. Upload [ssd1306.py](micropython/ssd1306.py) and your `main.py` via Thonny.
4. Power the ESP32-C3 from any 5V USB port (monitor, wall adapter, or battery)!

> `esp32_display/micropython/main.py` is listed in `.gitignore` so personal Wi-Fi credentials are never accidentally committed.
>
> **Network note:** The local Wi-Fi endpoint (`GET /stats`) is read-only and shares only `today`, `pending`, `goal`, and `paused` (no API key or filenames), but anyone on the same Wi-Fi network can read those four numbers—turn it off on untrusted public Wi-Fi. Windows Firewall may prompt once to allow Python on Private networks for port `8765`.

---

## Option 3: Arduino Sketch (C++ / PlatformIO)

Also included at [trackbear_oled/trackbear_oled.ino](trackbear_oled/trackbear_oled.ino) (requires **U8g2**, board **ESP32C3 Dev Module**, **USB CDC On Boot: Enabled**).
