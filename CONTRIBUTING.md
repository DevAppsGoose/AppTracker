# Contributing to AppTracker

AppTracker is open source (MIT) and contributions are welcome — bug reports, feature ideas, UI tweaks, and translations.

## How it works

1. **Fork** this repository and create a new branch for your change.
2. Test your changes locally on Windows 10 / 11:
   ```bash
   pythonw tracker.pyw
   pythonw ui.pyw
   ```
3. Open a **Pull Request** against `main` describing what you changed and why.

## Ground rules

- **100% offline.** No telemetry, no analytics, no network requests. Ever.
- **Keep it lightweight.** Avoid heavy dependencies that bloat RAM or startup time.
- **No silent failures.** Handle errors cleanly instead of faking success.
- **Keep PRs focused.** One feature or bug fix per pull request.

## Good first contributions

- Improving or adding translations (`en`, `uk`, `pl`, `de`, `it`, `fr`, `es`, `pt`)
- Fixing UI edge cases across Dark, Light, and Glass themes
- Reporting bugs or suggesting lightweight features via Issues

Questions or ideas? Open an issue. Thanks for helping build it!
