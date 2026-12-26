<div align="center">

<img src="app.png" alt="AppTracker icon" width="120" height="120">

<h1>AppTracker</h1>

<p><strong>Lightweight offline screen time tracker for Windows — with Dark, Light, and Glass themes.</strong></p>

<p>
  <strong>English</strong> · <a href="README.uk.md">Українська</a>
</p>

<p>
  <img src="https://img.shields.io/badge/Python-3.10+-blue?logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/Platform-Windows%2010%20%7C%2011-0078D6?logo=windows&logoColor=white" alt="Windows">
  <img src="https://img.shields.io/badge/Release-v1.2.0-orange" alt="Version">
  <img src="https://img.shields.io/badge/License-MIT-green" alt="License">
</p>

</div>

---

## What is this?

**AppTracker** is a small, free, open-source Windows app that tracks how much time you spend in each application — completely offline. No accounts, no telemetry, no cloud sync. Everything stays locally in `%LOCALAPPDATA%\AppTracker` as plain JSON.

---

## 📥 Download

**[Download the latest version (v1.2.0)](../../releases/latest)**

| Platform | File to download | Size |
| :--- | :--- | :--- |
| **Windows 10 / 11** | `AppTracker Setup.exe` (installer) | 33.91 MB |

> **Windows note:** The installer is not signed with a paid code-signing certificate, so Edge / SmartScreen may show an "unknown publisher" warning. Click **More info → Run anyway**.  
> **VirusTotal:** `0/67` (`No security vendors flagged this file as malicious`).  
> **SHA-256:** `a84e6da76e4b161e1eda7564303d17a41c9ca7e2f4dfc8c5b645ca4713e78cee` · [View report](https://www.virustotal.com/gui/file/a84e6da76e4b161e1eda7564303d17a41c9ca7e2f4dfc8c5b645ca4713e78cee)

---

## 📸 Screenshots & Demo

<img width="2688" height="1512" alt="App Tracker Themes" src="https://github.com/user-attachments/assets/14c1af46-3a91-42a8-aaed-9938b512005b" />

### 🎬 Video Demo

<a href="https://www.youtube.com/watch?v=8RHCsxCK0QU">
  <img src="https://img.youtube.com/vi/8RHCsxCK0QU/maxresdefault.jpg" alt="AppTracker v1.2.0 Demo Video" width="600">
</a>

👉 **[Watch full walkthrough on YouTube (2:13)](https://www.youtube.com/watch?v=8RHCsxCK0QU)**

---

## ✨ What can it do?

- **Automatic Background Tracking** — quietly logs active foreground windows without slowing down your PC.
- **100% Local & Private** — zero network requests, zero telemetry; all data lives in `%LOCALAPPDATA%\AppTracker`.
- **Three Themes** — **Dark**, **Light**, and **Glass** (translucent) with smooth color transitions.
- **8 Languages & Installer Sync** — `en`, `uk`, `pl`, `de`, `it`, `fr`, `es`, `pt`; the language selected during setup is applied automatically on first launch.
- **Categories & Custom Colors** — organize apps with categories, an HSV color picker, HEX input, and quick presets.
- **Daily Limits** — set daily time limits for individual apps or whole categories.
- **Merge & Split Apps** — combine related processes into one entry so their time adds up, and split them back anytime.
- **App Management** — rename apps, sort lists, pin the window on top, and search/restore hidden apps.
- **Daily & Weekly Views** — interactive calendar navigation and weekly usage charts.
- **Export / Import & Breaks** — configurable break reminders and backup in CSV or JSON format.
- **System Tray & Autostart** — runs quietly in the tray; clicking **Exit** cleanly stops both the UI and the background tracker.
- **Smart Uninstaller** — asks whether to keep or delete your usage history when uninstalling.

---

## 🚀 How to use

1. Download and run `AppTracker Setup.exe` (pick your language during setup).
2. Open **AppTracker** — it starts tracking active windows automatically.
3. Click the close button (**X**) to hide it to the system tray; right-click the tray icon → **Exit** to shut down completely.
4. Customize categories, limits, themes, or export your data from the Settings panel.

---

## 📊 How much memory does it use?

Real numbers measured on Windows 11 (Task Manager):

| Component | Memory (RAM) | CPU |
| :--- | :--- | :--- |
| **Background tracker (`AppTracker.exe`)** | **~2.9 MB** | **0%** |
| **UI + Background combined** | **~17-30 MB** | **~0.4%** |

---

## 🛠️ Build from source

### Requirements
- Windows 10 / 11
- Python 3.10+ (`psutil`, `pystray`, `Pillow`)
- Nuitka *(optional, for standalone `.exe` builds)*
- Inno Setup 6 *(optional, for building the installer)*

### Run locally
```bash
pip install psutil pystray Pillow
pythonw tracker.pyw
pythonw ui.pyw
