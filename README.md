<div align="center">
  <img src="assets/bear_logo.png" alt="TrackBear Watcher Logo" width="110" />
  <h1>TrackBear Watcher</h1>
  <p><strong>Set-it-and-forget-it automatic writing tracker for <a href="https://trackbear.app">TrackBear</a>.</strong></p>
  <p>Built for thesis writers, researchers, and anyone writing in <code>.tex</code>, <code>.md</code>, or <code>.txt</code> who wants accurate progress logged automatically—without ever opening the web app.</p>
  <p>
    <a href="https://github.com/FreemanLima/TrackBear-Watcher/releases/latest"><img src="https://img.shields.io/badge/version-v0.4.0-3b82f6?style=flat-square" alt="Version" /></a>
    <img src="https://img.shields.io/badge/platform-Windows-0078d4?style=flat-square" alt="Platform" />
    <img src="https://img.shields.io/badge/python-3.11%2B-3776ab?style=flat-square" alt="Python" />
    <img src="https://img.shields.io/badge/theme-Dark%20Default-1e2128?style=flat-square" alt="Theme" />
    <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-6ee7b7?style=flat-square" alt="License" /></a>
  </p>
</div>

---

## Table of Contents

- [Features](#-features)
- [Quick Start (Windows `.exe`)](#-quick-start-windows-exe)
- [One-Time Setup Walkthrough](#-one-time-setup-walkthrough)
- [How Tracking Works](#-how-tracking-works)
- [Word Counting Rules (`.tex`, `.md`, `.txt`)](#-word-counting-rules-tex-md-txt)
- [All TrackBear Measures](#-all-trackbear-measures)
- [System Tray, Startup & Daily Use](#-system-tray-startup--daily-use)
- [Optional ESP32-C3 OLED Desk Display](#-optional-esp32-c3-oled-desk-display)
- [Privacy, Security & Reliability](#-privacy-security--reliability)
- [Updating & Troubleshooting](#-updating--troubleshooting)
- [Running from Source & Building](#-running-from-source--building)
- [Project Structure](#-project-structure)

---

## ✨ Features

- **Tri-state folder tree** — Attach your LaTeX thesis repository, paper folders, and Obsidian vault. Check or uncheck individual files or entire folders so pasted notes and reference files never inflate your counts.
- **Smart baselines & new-file prompts** — Enabling an existing file records its current word count instead of logging the whole document as newly written. Newly created non-empty files inside tracked folders trigger a single batch confirmation dialog.
- **Clean `.tex` & `.md` counting** — Strips LaTeX comments, preambles, citations, math environments, code/TikZ listings, Markdown frontmatter, Obsidian comments/embeds, and fenced code blocks. Supports UTF-8, UTF-8 BOM, UTF-16, and Windows-1252/Latin-1.
- **Hybrid save + timer logging** — Changes show up immediately under **Pending** in the top bar and auto-log once your configured interval (default **10 min**) has elapsed.
- **All TrackBear measures supported** — `word` (default), `time`, `page`, `chapter`, `scene`, and `line`.
- **Per-folder / per-file project & tag overrides** — Route thesis chapters, papers, and Obsidian notes to different TrackBear projects or optional tags.
- **Lives in your system tray + optional Windows startup** — Closing the window hides the bear icon to the tray so tracking runs silently in the background. Starts minimized on login when enabled.
- **Crash-safe & duplicate-proof** — Persists inflight tallies with unique `[tbw:<id>]` markers *before* sending and verifies via `GET /tally` after ambiguous failures (read timeouts, dropped connections, 5xx responses).
- **Optional ESP32-C3 OLED Desk Display** — Show today's live words, pending delta, daily goal progress bar with a 100% celebration flash, and a 24-hour idle clock (with gentle anti-burn-in pixel shift) over **USB Serial** or **local Wi-Fi**, plus a quick **OLED On/Off** toggle in the top bar and tray.
- **Dark mode by default** — Clean, low-clutter UI with a Light theme toggle and dismissible inline **`? Tips`** banners on every tab.

---

## 🚀 Quick Start (Windows `.exe`)

No Python installation required:

1. Go to the [**Releases**](https://github.com/FreemanLima/TrackBear-Watcher/releases/latest) page and download **`TrackBearWatcher-v0.4.0-windows.zip`**.
   - *(Optional)* Verify the download against the attached `.sha256` file:
     ```powershell
     Get-FileHash TrackBearWatcher-v0.4.0-windows.zip -Algorithm SHA256
     ```
2. Extract the zip to a **permanent folder** (for example `C:\Users\<You>\Apps\TrackBearWatcher\`).
3. Run **`TrackBearWatcher\TrackBearWatcher.exe`**.

> **Windows SmartScreen note:** Because this is a free, unsigned open-source app, Windows may show an "unknown publisher" warning on first launch. Click **More info → Run anyway** (or run from source below if you prefer).

---

## ⚙️ One-Time Setup Walkthrough

### Step 1: Connect TrackBear (**Settings** tab)
1. In your TrackBear web account, open your user menu → **API Keys** and create a key.
2. Paste it into **API Key** in TrackBear Watcher and click **Test & Refresh Projects**.
   - Your key is saved immediately into **Windows Credential Manager** (via `keyring`).
3. Select your **Default Project**.
4. *(Optional)* Add comma-separated **Default Tags** (e.g. `thesis, auto`). Leaving tags blank is completely fine.

### Step 2: Customize logging (**Settings** tab)
- **Log interval** *(default: `10 minutes`)* — Controls how often pending saves are automatically flushed to TrackBear.
- **Minimize to system tray when closing window** *(default: on)* — Hides the app to the bear tray icon when you click **X**.
- **Launch automatically on Windows startup** — Registers `TrackBearWatcher.exe --minimized` under your user account (no admin rights needed) so it starts silently in the tray at login.
- **Automatically log pending changes when exiting** — Performs a final safe scan and flush when you click **Quit**.
- **What to Track** — Check any combination of TrackBear measures (`Words` is recommended for most writing).
- **Files & Parsing** — Customize tracked extensions (default `.tex, .md, .txt`), ignore patterns (`.git`, `.obsidian`, `build`, `*.aux`, `*.log`, etc.), LaTeX stripping toggles, and whether file names appear in TrackBear tally notes.
- **Theme** — `Dark (default)` or `Light`.

Click **Save Settings**.

### Step 3: Choose your folders & files (**Files** tab)
1. Click **+ Add Folder** and pick your thesis folder, paper directory, or Obsidian vault.
2. Use the **tri-state checkboxes** to enable or ignore entire folders or individual files.
3. *(Optional)* Select any folder or file to use the right-hand **Selection** inspector:
   - Override its **Project** or **Tags** (otherwise it inherits from its parent folder or Default Project).
   - Click **Apply Rule** to save.
   - Click **Re-baseline Selected** anytime you paste, import, or reorganize text you didn't write today.

---

## 🔄 How Tracking Works

### Smart Baselines (preventing false word counts)
- **Existing files:** Checking a file for the first time records its current word count as its **baseline**—nothing old gets logged.
- **New files in ticked or mostly-ticked folders:** TrackBear Watcher checks attached folders every 10 seconds (respecting unticked subfolders!). When a brand-new file appears in a ticked or mostly-ticked (`> 50%`) folder, it is ticked automatically: empty new notes (like Obsidian `Ctrl+N`) start at baseline `0` with no popup, while pre-filled/pasted files start safely at their current count and show **one batch dialog** asking whether to count their existing words.
- **Re-baseline anytime:** Re-baselining updates the stored baseline *and* clears any unsent pending/inflight words for that file so pasted text never sneaks into TrackBear.
- **Pause & Resume:** Pausing stops tracking and persists across restarts. When you resume, any files edited while paused are automatically re-baselined.

### Hybrid Save + Timer Logging
- When you save a tracked file, TrackBear Watcher waits one 2-second tick for `(mtime, size)` to stabilize (preventing half-written reads).
- Deltas accumulate per **file, save date, and measure** right away and show under **Pending** in the top bar (so crossing midnight keeps words dated on the day you wrote them!).
- Pending changes flush automatically on a **background thread** when your interval timer expires (or immediately when you click **Log Now**).
- On transient failures (offline, `429`, `5xx`, read timeouts), TrackBear Watcher backs off exponentially, keeps your unsent words safely in `state.json`, and verifies ambiguous sends via `GET /tally` before retrying.

---

## 📝 Word Counting Rules (`.tex`, `.md`, `.txt`)

| Format | Ignored automatically | Counted cleanly |
|---|---|---|
| **LaTeX (`.tex`)** | Preamble before `\begin{document}`, `%` comments (handles `\\%`), `\cite`/`\parencite`/`\textcite`/`\autocite` keys, `\ref`/`\label`/`\includegraphics`, `tikzpicture`/`circuitikz`/`lstlisting`/`verbatim`/`minted` environments, and math (`$...$`, `$$...$$`, `\[...\]`, `equation`, `align`, `alignat`, `flalign`, `gather`, `multline`, `math`) | Prose, `\href{url}{link text}`, `\endnote{...}`, accented commands (`caf\'e`, `a\c{c}\~ao`, `sa\'{\i}da`), escaped currency `\$` (never swallows paragraphs!) |
| **Markdown (`.md`)** | YAML frontmatter (`---`), HTML comments (`<!-- -->`), Obsidian comments (`%% %%`), fenced code blocks, `$$...$$` and inline `$...$` math (prices like `$5 and $10` are preserved), `![[embeds]]`, URLs, formatting markers | Prose, link labels, wikilink display text, headings (code comments starting with `#` are ignored) |
| **Plain text (`.txt`)** | — | Words & non-empty lines |

*Changing LaTeX counting options automatically re-baselines tracked files without deleting pending unsent counts.*

---

## 📊 All TrackBear Measures

| Measure | How TrackBear Watcher tracks it |
|---|---|
| **Words (`word`)** | Net delta from smart document word count *(recommended default)* |
| **Time (`time`)** | Active minutes accumulated in **seconds** between saves (sub-minute saves add up accurately; idle gaps capped at your interval limit) |
| **Pages (`page`)** | Estimated at ~250 words per page *(per-file estimate; off by default)* |
| **Chapters (`chapter`)** | `\chapter` (LaTeX) or `# ` heading (Markdown) |
| **Scenes (`scene`)** | `\section` (LaTeX) or `## ` / `### ` headings (Markdown) |
| **Lines (`line`)** | Non-empty lines |

You can also click **+ Quick Log** in the top bar anytime to manually submit any measure (with optional `Set as total` mode).

---

## 🖥️ System Tray, Startup & Daily Use

- **Single-instance lock:** Launching a second copy brings the existing window forward (even if hidden in the tray) instead of double-counting words.
- **Bear tray icon:**
  - **Hover** to see live status and pending counts.
  - **Left-click / double-click** to reopen the window.
  - **Right-click** for **Open**, **Log Now**, **Pause / Resume Tracking**, and **Quit**.
- **Inline `? Tips`:** Every tab has a subtle, dismissible help banner—click **`? Tips`** in the top bar to toggle them back on anytime.

---

## 📟 Optional ESP32-C3 OLED Desk Display

TrackBear Watcher can drive a tiny **ESP32-C3 OLED** (like the `0.42"` 72×40, `0.91"` 128×32, or `0.96"` 128×64 boards) showing **today's total words**, **pending delta** (or **`PAUSE`**), and a **daily goal progress bar**—with **1-hour OLED burn-in sleep**!

- **USB Serial mode (recommended):** Plug straight into your PC or monitor USB hub, pick your COM port in **Settings → Desk Display**, and adjust **Brightness** & **Idle clock** minutes. Toggle the screen anytime with **OLED: On/Off** in the top bar or tray menu.
- **Wireless Wi-Fi mode:** Enable **Serve read-only stats over local Wi-Fi** (shares *only* `today`, `pending`, `goal`, and `paused`—no API key, project names, or file names). Works seamlessly with **Windows Mobile Hotspot** and includes an optional [`start_hotspot.ps1`](esp32_display/start_hotspot.ps1) helper script for automatic boot startup.
- **Full setup & Thonny guide:** See [**`esp32_display/README.md`**](esp32_display/README.md).

---

## 🔒 Privacy, Security & Reliability

- **API key protection:** Stored in **Windows Credential Manager** (via `keyring`), not in `config.json` or the repo. Legacy plain-text keys are automatically migrated on startup.
- **Per-user storage:** Settings, baselines, pending queues, and rotating logs live in `%APPDATA%\TrackBearWatcher` (`~/.config/trackbear-watcher` on macOS/Linux):
  - `config.json` — Non-secret preferences (corrupt files are backed up to `config.json.bad` rather than silently wiped).
  - `state.json` — Baselines, pending entries, inflight tallies, pause state, and daily word totals.
  - `app.log` — Rotating log file (1 MB × 3 backups) for diagnosing any issue.
- **Tally notes:** By default, notes list changed file names (e.g. `Auto-logged: chapter1.tex [tbw:a1b2c3d4]`). Uncheck **Include file names in TrackBear tally notes** in Settings if you prefer generic notes.
- **Wi-Fi endpoint security:** Read-only and exposes only four numbers (`today`, `pending`, `goal`, `paused`). Turn it off when connected to untrusted public Wi-Fi.
- **Safe git defaults:** `.gitignore` ignores `config.json`, `state.json`, and personal `esp32_display/micropython/main*.py` files so credentials are never accidentally committed.

---

## 🔁 Updating & Troubleshooting

### Updating to a new version
1. Right-click the bear tray icon → **Quit**.
2. Download the new zip from [Releases](https://github.com/FreemanLima/TrackBear-Watcher/releases/latest) and replace the old folder.
3. Launch `TrackBearWatcher.exe` — your API key, folders, baselines, and display settings are preserved automatically.
4. *(If you moved the folder)* Uncheck → Save → re-check → Save **Launch automatically on Windows startup** in Settings.

### Common questions
- **Why did Windows show a SmartScreen warning?** Unsigned open-source apps trigger SmartScreen until they build download reputation. Click **More info → Run anyway** or run from source.
- **Can I move the app from source (`python main.py`) to the `.exe`?** Yes—close `python main.py` first, run the `.exe`, and re-save the Startup checkbox once so it points to `TrackBearWatcher.exe`.
- **Where are the logs if something goes wrong?** Check the **Activity** tab or `%APPDATA%\TrackBearWatcher\app.log`.

---

## 🛠️ Running from Source & Building

```powershell
git clone https://github.com/FreemanLima/TrackBear-Watcher.git
cd TrackBear-Watcher
pip install -r requirements.txt
python main.py
```

### Development, Tests & Packaging

```powershell
pip install -r requirements-dev.txt
pytest -v                # Run the 37 unit & regression tests
python build_exe.py      # Build dist/TrackBearWatcher-vX.Y.Z-windows.zip
```

Releases are built automatically by [GitHub Actions](.github/workflows/release.yml) on every `v*` tag push, complete with a `.sha256` checksum.

---

## 📁 Project Structure

```text
TrackBear-Watcher/
├── main.py                      # App entry point (single-instance lock, logging, --minimized)
├── build_exe.py                 # PyInstaller --onedir + zip builder
├── version_info.txt             # Embedded Windows executable metadata
├── pyproject.toml               # Pytest configuration
├── assets/
│   ├── bear_logo.png            # Toolbar & README icon
│   └── bear_logo.ico            # Multi-size Windows icon
├── tracker/
│   ├── config.py                # Validated config, state & legacy migration
│   ├── secrets.py               # OS keyring (Windows Credential Manager) wrapper
│   ├── counters.py              # Smart .tex / .md / .txt metric counters & encodings
│   ├── trackbear_api.py         # TrackBear REST API v1 client
│   ├── engine.py                # Watcher, baselines, hybrid throttle & deduplication
│   ├── startup.py               # Windows logon auto-start helper
│   ├── serial_display.py        # Optional USB Serial ESP32 sender
│   ├── http_display.py          # Optional read-only local Wi-Fi stats server
│   └── ui/                      # PySide6 dark/light GUI, tray, Quick Log & inline tips
├── esp32_display/
│   ├── README.md                # Detailed ESP32-C3 OLED setup & troubleshooting guide
│   ├── start_hotspot.ps1        # Windows 11 auto Mobile Hotspot script
│   ├── micropython/             # Thonny/MicroPython scripts (ssd1306, USB, Wi-Fi template)
│   └── trackbear_oled/          # Optional Arduino/U8g2 sketch
├── tests/                       # 37 unit & regression tests (counters, engine, display)
└── .github/workflows/release.yml # Automated Windows release + SHA-256 workflow
```

---

## License

Released under the [MIT License](LICENSE). TrackBear Watcher is an unofficial companion tool and is not affiliated with [TrackBear](https://trackbear.app).
