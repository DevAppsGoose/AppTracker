# AppTracker

**English** | [Українська](README.uk.md)

Lightweight Windows screen time and application usage tracker with a modern UI (**Dark**, **Light**, and **Glass** themes), system tray integration, and 100% local JSON storage.

<img width="2688" height="1512" alt="App Tracker Themes" src="https://github.com/user-attachments/assets/13031361-1478-4129-9d70-e737674d7893" />

## Features

- **Automatic Background Tracking** — monitors visible foreground applications without impacting system performance (~44.5 MB RAM, ~0.2% CPU).
- **100% Local & Private** — no telemetry, no accounts, and no network requests; all statistics are stored locally in `%LOCALAPPDATA%\AppTracker`.
- **Three Themes with Smooth Transitions** — switch between **Dark**, **Light**, and **Glass** (translucent) themes with fluid color animations.
- **8 Languages & Installer Sync** — supports `en`, `uk`, `pl`, `de`, `it`, `fr`, `es`, `pt`; the language chosen during installation is automatically applied on first launch.
- **Categories & Custom Colors** — organize apps with custom categories, an HSV color picker + HEX input, quick presets, and filtering.
- **Daily Limits** — set daily usage limits for individual apps or entire categories.
- **Merge & Split Apps** — combine related processes into a single entry so their time sums together, and split them back anytime.
- **App Management** — rename apps, sort the list, pin the window on top, and search/restore hidden apps (with a "Restore All" button).
- **Daily & Weekly Views** — interactive calendar navigation and weekly usage charts.
- **Settings Panel** — configurable break reminders and data Export / Import in CSV or JSON format.
- **System Tray & Autostart** — runs quietly in the background with optional Windows startup integration. Clicking **Exit** in the tray cleanly shuts down both the UI and the background tracker.
- **Smart Uninstaller** — prompts whether to keep or remove collected usage history upon uninstall.

## Installation

1. Go to the [Releases](../../releases) page.
2. Download **`AppTracker.Setup.exe`** (`v1.2.0`).
3. Run the installer and follow the setup wizard.

## Security

The compiled installer (`AppTracker.Setup.exe`, **24.21 MB**) has been scanned on VirusTotal — **1/70 detections**.

> *Note: The single detection (`DeepInstinct`) is a common false positive for unsigned Python/Nuitka executables packaged with Inno Setup. Because the installer is not signed with a paid code-signing certificate, Microsoft Edge / Windows SmartScreen may also show a warning on download.*

- **SHA-256:** `30e9128163d8c7c6bf5b79416b8e3604fca32963dcafb606edcb41cbff17140c`
- [View VirusTotal report](https://www.virustotal.com/gui/file/30e9128163d8c7c6bf5b79416b8e3604fca32963dcafb606edcb41cbff17140c)

## Building from Source

### Requirements

- Windows 10 / 11
- Python 3.10+ (`psutil`, `pystray`, `Pillow`)
- Nuitka (optional, for compiling standalone `.exe` builds)
- Inno Setup 6 (optional, for building the installer)

### Run Locally

```bash
pip install psutil pystray Pillow
pythonw tracker.pyw
pythonw ui.pyw
