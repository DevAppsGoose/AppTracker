# AppTracker

Lightweight Windows screen time and application usage tracker with a modern dark UI, system tray integration, and local JSON storage.

## Features

- **Automatic Background Tracking** — monitors active foreground applications without impacting system performance.
- **100% Local & Private** — no telemetry or network requests; all statistics are stored locally in `%LOCALAPPDATA%\AppTracker`.
- **Clean Dark UI** — daily and weekly usage breakdowns, interactive calendar navigation, and hidden apps management.
- **System Tray & Autostart** — runs quietly in the background with optional Windows startup integration.
- **Smart Uninstaller** — prompts whether to keep or remove collected usage history upon uninstall.

## Installation

1. Go to the [**Releases**](https://github.com/DevAppsGoose/AppTracker/releases/latest) page.
2. Download **`AppTracker.Setup.exe`**.
3. Run the installer and follow the setup wizard.

## Building from Source

### Requirements
- Windows 10 / 11
- Python 3.10+ (`psutil`, `pystray`, `Pillow`)
- Inno Setup 6 (optional, for building the installer)

### Run Locally
```bash
pip install psutil pystray Pillow
pythonw tracker.pyw
pythonw ui.pyw
