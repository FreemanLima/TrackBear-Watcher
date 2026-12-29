# ESP32-C3 OLED Desk Display Guide

A tiny USB- or Wi-Fi-powered desk companion for **TrackBear Watcher** that displays:
- **Today's total words** (automatic + Quick Log + pending)
- **Pending unsent delta** (`+35`) or **`PAUSE`**
- A crisp **daily goal progress bar** + **100% goal celebration** (~3s invert flash once per day + checkmark)
- **Idle pixel cat + corner clock** — After 15 minutes of no writing (configurable), switches to a small top-left `HH:MM` clock (with 1px anti-burn-in shift) and a big animated pixel cat (sitting & blinking, batting a yarn ball, or curled up sleeping with `zZ`)!
- **Toolbar controls** — **OLED: On/Off** and **Mode: Auto / Stats / Clock** right in TrackBear Watcher's top bar and tray menu (if turned off, stays off even when the PC shuts down/disconnects!).

No API keys or file names are ever sent to or stored on the ESP32-C3.

---

## What You Need

- An **ESP32-C3 OLED** board (default config matches the tiny **`0.42"` 72×40** board with `COL_OFFSET=28, SDA=5, SCL=6`, with presets included for `0.91"` 128×32 and `0.96"` 128×64).
- A **data-capable USB-C cable** for initial flashing (and for USB Serial mode).
- **[Thonny](https://thonny.org/)** *(recommended — seamless MicroPython workflow, zero compiling)*.

---

## Option 1: Wireless Wi-Fi (Zero extra desk cables!)

### 1. Enable the local Wi-Fi endpoint in TrackBear Watcher
1. Open **TrackBear Watcher → Settings → Desk Display**.
2. Check **Serve read-only stats over local Wi-Fi (no API key exposed)**.
3. Set your **Daily goal** (default `500` words).
4. Copy the **Endpoint URL** shown (e.g. `http://192.168.1.42:8765/stats`).
5. Click **Save Settings**.
   - *Windows Firewall:* Click **Allow** on **Private** networks for port `8765` if prompted.
   - *Privacy:* Anyone on the same Wi-Fi network can read those 4 numbers (`today`, `pending`, `goal`, `paused`). Turn this off on untrusted public Wi-Fi.

### 2. Flash MicroPython & upload files in Thonny
1. Connect the ESP32-C3 via USB-C.
2. In Thonny: **Tools → Options → Interpreter → MicroPython (ESP32) → Install or update MicroPython** (select the latest **ESP32-C3** build).
3. Copy [micropython/main_wifi.example.py](micropython/main_wifi.example.py) to a local `main.py` and edit:
   - `WIFI_NETWORKS` — `(ssid, password, stats_url)` tuples tried in order.
   - `OLED_SLEEP_SECONDS` — default `3600` (1 hour).
   - `POLL_SECONDS` — default `5` on USB/monitor power (bump to `15–30` on battery).
   - `WIDTH` / `HEIGHT` / `COL_OFFSET` / `SDA_PIN` / `SCL_PIN` if your OLED isn't the `0.42"` 72×40 board.
4. Save **both** [micropython/ssd1306.py](micropython/ssd1306.py) and your `main.py` to the root of the **MicroPython device** in Thonny.
5. Unplug the ESP32-C3 and power it from any **5V USB port** (monitor USB port, spare phone charger, or LiPo battery)!

### Tip: Using Windows 11 Mobile Hotspot (stronger signal!)
If your main router is far from your desk (weak signal, e.g. `rssi < -82 dBm` on the tiny ceramic antenna), **Windows Mobile Hotspot** puts a strong 2.4 GHz network right at your desk:
- Windows Mobile Hotspot **always** uses **`http://192.168.137.1:8765/stats`**.
- Turn **Power saving** *Off* in *Settings → Network & internet → Mobile hotspot*.
- To start Mobile Hotspot **automatically on login** (without opening Settings), use [`start_hotspot.ps1`](start_hotspot.ps1) in Task Scheduler (`taskschd.msc`):
  - **Trigger:** At log on, delayed **30 seconds**
  - **Action:** `powershell.exe`
  - **Arguments:** `-WindowStyle Hidden -ExecutionPolicy Bypass -File "C:\path\to\esp32_display\start_hotspot.ps1"`

*(Note: `esp32_display/micropython/main*.py` is gitignored so personal Wi-Fi passwords are never accidentally committed!)*

---

## Option 2: USB Serial (Simplest, no Wi-Fi!)

1. Install MicroPython on the ESP32-C3 in Thonny (same as Step 2 above).
2. Upload [micropython/ssd1306.py](micropython/ssd1306.py) and [micropython/main_usb.py](micropython/main_usb.py) (saved as **`main.py`** on the board).
3. **Close/disconnect Thonny** so it releases the COM port.
4. In **TrackBear Watcher → Settings → Desk Display**:
   - Check **Send today's words & goal over USB Serial**.
   - Pick the ESP32-C3's **COM Port** (click **Refresh** if needed).
   - Set your **Daily goal**, **Brightness (%)**, and **Idle clock after (minutes)**, then click **Save Settings**.
5. Use the **OLED: On/Off** button in the top bar (or tray right-click menu) anytime to toggle the display!

*(When your PC shuts down or TrackBear Watcher quits: if the screen was ON, it keeps ticking the 24h clock offline using the ESP's internal timer; if you turned the screen OFF, it stays dark until the PC returns!)*

---

## Option 3: Arduino Sketch (C++ / PlatformIO)

If you prefer C++, use [trackbear_oled/trackbear_oled.ino](trackbear_oled/trackbear_oled.ino):
- Install **U8g2** via Arduino Library Manager.
- Select board **ESP32C3 Dev Module** and **USB CDC On Boot: Enabled**.
- Uncomment your matching OLED preset (`OLED_72X40`, `OLED_128X32`, or `OLED_128X64`).

---

## Battery Runtime Estimates (if building a mini tower)

| Power source | Mode | Estimated runtime |
|---|---|---|
| **5V USB (monitor / charger)** | Any | Always on (no charging) |
| **1000 mAh LiPo** | Wi-Fi polling every 5s | ~10–14 hours (~1 workday) |
| **1000 mAh LiPo** | Wi-Fi polling every 15–30s (`txpower=8.5`) | ~1.5–2 days |
| **2× CR2032 coin cells** | Wi-Fi | ❌ Won't boot (TX spikes brown them out) |

---

## Troubleshooting

| Symptom | Likely cause & fix |
|---|---|
| **No power / doesn't show up in Windows** | Try a different USB-C cable (many cables are power-only or faulty!). |
| **USB Serial stays on `Bear wait USB`** | Close Thonny (it locks the COM port), check **Activity** tab for port errors, and confirm the right COM port is selected in Settings. |
| **Wi-Fi status `202` even with right password** | Either weak signal (`rssi < -82 dBm` — try moving away from metal or using Windows Mobile Hotspot) or check 2.4 GHz vs 5 GHz (ESP32-C3 is **2.4 GHz only**). |
| **`OSError: Wifi Internal State Error`** | Soft-reboot quirk in Thonny — our `main_wifi.example.py` resets the STA interface automatically. |
| **`Bear no app` on OLED** | Confirm TrackBear Watcher is running, Wi-Fi server is enabled, and Windows Firewall allows port `8765` on Private networks. Test the URL in your phone's browser on the same Wi-Fi. |
| **Edits didn't take effect in Thonny** | Close the tab in Thonny and re-open the file from disk before saving to the ESP32-C3 (Thonny can keep an old copy open). |
| **Windows 11 Mobile Hotspot stuck / slow** | Run `Restart-Service icssvc -Force` as Admin (or reboot Windows) to clear a hung Mobile Hotspot service. |
| **Blank or shifted OLED image** | Verify `WIDTH`, `HEIGHT`, `COL_OFFSET` (`28` for `72x40`, `0` for `128x32`/`128x64`), `SDA_PIN`, and `SCL_PIN`. |
| **Screen went dark after 1 hour** | That's the **OLED auto-sleep** working! It wakes up instantly on the next word/pending/goal/pause change. |
