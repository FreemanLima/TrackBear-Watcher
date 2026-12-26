<div align="center">
  <img src="assets/bear_logo.png" alt="TrackBear Watcher Logo" width="110" />
  <h1>TrackBear Watcher</h1>
  <p><strong>Set-it-and-forget-it automatic writing tracker for <a href="https://trackbear.app">TrackBear</a>.</strong></p>
  <p>Built for thesis writers, researchers, and anyone writing in <code>.tex</code>, <code>.md</code>, or <code>.txt</code> who never wants to remember to manually log word counts again.</p>
  <p>
    <img src="https://img.shields.io/badge/version-v0.3.1-3b82f6?style=flat-square" alt="Version" />
    <img src="https://img.shields.io/badge/platform-Windows-0078d4?style=flat-square" alt="Platform" />
    <img src="https://img.shields.io/badge/python-3.11%2B-3776ab?style=flat-square" alt="Python" />
    <img src="https://img.shields.io/badge/theme-Dark%20Default-1e2128?style=flat-square" alt="Theme" />
  </p>
</div>

---

## ✨ Why TrackBear Watcher?

- **Tri-state folder tree** — Attach your LaTeX thesis repo and Obsidian vault. Check or uncheck individual files or entire folders so pasted notes and reference files never inflate your counts.
- **Smart baselines** — Enabling an existing file records its current word count as a baseline instead of logging the entire document as newly written. Includes a **Re-baseline Selected** button for pasted or imported text.
- **Clean `.tex` & `.md` word counting**
  - **LaTeX (`.tex`)**: Ignores `%` comments, preamble (before `\begin{document}`), and common commands/math (toggleable).
  - **Markdown (`.md`)**: Ignores YAML frontmatter, HTML comments, fenced code blocks, and formatting markers.
- **Hybrid save + timer logging** *(default: 10 minutes, configurable)*
  - Saves update your live **Pending** counter immediately.
  - If 10+ minutes have passed since the last log for a project, saving logs right away.
  - Otherwise, changes accumulate and automatically flush right at the 10-minute mark.
- **All TrackBear measures supported** — `word` (default), `time`, `page`, `chapter`, `scene`, and `line`.
- **Per-folder / per-file project & tag overrides** — Route thesis chapters and Obsidian notes to separate TrackBear projects or optional tags.
- **Lives in your system tray** — Closing the window hides the cute bear icon to the tray so tracking keeps running silently.
- **Optional launch on Windows startup** — Enable once in Settings to start minimized in the tray whenever you log in.
- **Optional ESP32-C3 OLED Desk Display** — Show today's live words, pending delta, and daily goal progress bar on a tiny OLED screen over **USB Serial** or **local Wi-Fi** (read-only, zero API key on the ESP). See [`esp32_display/README.md`](esp32_display/README.md).
- **Dark mode by default** — Clean, easy-on-the-eyes UI with a Light theme option and dismissible inline setup tips on every tab.
- **Privacy & safe sharing** — Your API key, tracked folders, and baselines are stored locally in `%APPDATA%\TrackBearWatcher` (never inside the app folder or repo). By default, tally notes sent to TrackBear include changed file names; you can turn this off in **Settings**.

---

## 🚀 Installation (No Python Needed)

1. Go to the [**Releases**](../../releases/latest) page and download **`TrackBearWatcher-v0.3.1-windows.zip`**.
2. Extract the zip anywhere you like (e.g. `Documents\TrackBearWatcher`).
3. Run **`TrackBearWatcher\TrackBearWatcher.exe`**.
4. Open the **Settings** tab for one-time setup:
   - Paste your TrackBear API key (TrackBear account menu → **API Keys**) and click **Test & Refresh Projects**.
   - Pick your **Default Project** (*tags are completely optional*).
   - Adjust the log interval / measures if you like, and optionally check **Launch automatically on Windows startup (starts in tray)**.
   - Click **Save Settings**.
5. Open the **Files** tab, click **+ Add Folder**, and check the files or folders you want tracked.

> **Note on Windows SmartScreen:** Because this is a free, unsigned open-source app, Windows may occasionally show an "unknown publisher" warning the first time you run it—click **More info → Run anyway** (or run from source below if you prefer).
>
> **Updating later is painless:** Extract the new zip and replace the old folder. All your settings, API key, tracked folders, and baselines stay intact in `%APPDATA%\TrackBearWatcher`.

---

## 🛠️ Running from Source

```powershell
git clone https://github.com/FreemanLima/TrackBear-Watcher.git
cd TrackBear-Watcher
pip install -r requirements.txt
python main.py
```

### Building the `.exe`

```powershell
python build_exe.py
```

Outputs a standalone executable with the bundled bear icon to `dist/TrackBearWatcher.exe`.

### Running Tests

```powershell
pytest
```

---

## 📁 Project Structure

```text
WriteTracking/
├── main.py                  # App entry point (supports --minimized)
├── build_exe.py             # PyInstaller one-file builder
├── assets/
│   ├── bear_logo.png        # App logo (README & toolbar)
│   └── bear_logo.ico        # Multi-size Windows icon
├── tracker/
│   ├── config.py            # Per-user config & baseline persistence
│   ├── counters.py          # Smart .tex / .md / .txt metric counters
│   ├── trackbear_api.py     # TrackBear REST API v1 client
│   ├── engine.py            # Save detector + hybrid interval throttle
│   ├── startup.py           # Windows login auto-start helper
│   └── ui/                  # PySide6 dark/light GUI, tray & inline tips
└── tests/                   # Unit tests for counters and engine
```

---

## 💡 License & Note

Built as an unofficial companion tool for [TrackBear](https://trackbear.app). Not affiliated with TrackBear.
