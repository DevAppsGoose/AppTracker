# AppTracker

Lightweight Windows screen time and application usage tracker with a modern UI (**Dark**, **Light**, and **Glass** themes), system tray integration, and 100% local JSON storage.

<img width="2634" height="1472" alt="AppTracker Themes" src="https://github.com/user-attachments/assets/ab26716a-1361-498c-89df-7c2fa3a5af47" />

## Features

- **Automatic Background Tracking** — monitors visible foreground applications without impacting system performance.
- **100% Local & Private** — no telemetry, no accounts, and no network requests; all statistics are stored locally in `%LOCALAPPDATA%\AppTracker`.
- **Three Themes** — switch between **Dark**, **Light**, and **Glass** (translucent) themes.
- **Categories & Custom Colors** — organize apps with custom categories, an **HSV color picker + HEX input**, quick presets, and filtering.
- **Daily Limits** — set daily usage limits for individual apps or entire categories.
- **Merge & Split Apps** — combine related processes into a single entry so their time sums together, and split them back anytime.
- **App Management** — rename apps, sort the list, pin the window on top, and search/restore hidden apps (with a **"Restore All"** button).
- **Daily & Weekly Views** — interactive calendar navigation and weekly usage charts.
- **Settings Panel** — configurable break reminders and data **Export / Import** in **CSV** or **JSON** format.
- **System Tray & Autostart** — runs quietly in the background with optional Windows startup integration.
- **Smart Uninstaller** — prompts whether to keep or remove collected usage history upon uninstall.

## Installation

1. Go to the [Releases](../../releases) page.
2. Download `AppTracker.Setup.exe`.
3. Run the installer and follow the setup wizard.

## Security

The compiled installer (`AppTracker.Setup.exe`, 23.82 MB) has been scanned on VirusTotal — **0/70 detections**.
> **Note:** Because the installer is not signed with a paid code-signing certificate, Microsoft Edge / Windows SmartScreen may show a warning on download.

- **SHA-256:** `d7257f2647b193aeea9fc01083d7b79b2c4e371fe7f9def9187e92814a26a6e2`
- [View VirusTotal report](https://www.virustotal.com/gui/file/d7257f2647b193aeea9fc01083d7b79b2c4e371fe7f9def9187e92814a26a6e2)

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
