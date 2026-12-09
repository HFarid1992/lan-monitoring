# Lan Monitoring

Network and server monitoring: ping/port checks, incident log, WAN lines over SNMP, syslog, Telegram alerts, device discovery. Web dashboard on port 8080.

## Download (Windows)

Download `LanMonitoring-<version>-windows.zip` from the [latest release](../../releases/latest), extract it anywhere, and run `LanMonitoring\LanMonitoring.exe`. No Python needed. A single-file `LanMonitoring.exe` is also attached, but the ZIP is the recommended download.

- Double-click: starts hidden with a tray icon (Open Web / Restart / Exit) and opens the dashboard once the server answers. A second double-click just opens the page of the running copy.
- Settings -> "Start with Windows": the same registration as `--enable-startup` / `--disable-startup`, with the switch always showing the real state. At boot it opens the page like a manual start.
- Settings -> "Export backup" / "Import backup": one file with devices, settings, internet lines and incidents. The Telegram token and the Sophos/SNMP settings are opt-in, password protection is on by default (PBKDF2-SHA256 600k + ChaCha20-Poly1305, standard library only), and an import validates first, shows what changes, keeps a copy of the current data and asks for a restart.
- `LanMonitoring.exe --stop`: stop the tray and the app. `--autostart` is an advanced quiet start (no browser).
- Your data lives in `%APPDATA%\LanMonitoring`. It is never part of this repository.

## Run from source

`python app.py` (Python 3.12, standard library only). See `README.en.txt` and `README.ar.txt`.

## Build and tests

GitHub Actions builds the exe on every `v*` tag and attaches it to a release (`.github/workflows/build.yml`). Every build runs `ci/check-bundle.ps1`, `ci/check-version.ps1` (version labels on the built artifacts, plus a self-test that a wrong footer fails), `ci/test_backup.py` (RFC 8439 vector, round trip, wrong password, tampering), then `ci/smoke.ps1` and `ci/e2e_backup.py` against the fresh ZIP.

## Troubleshooting

If the app fails to start, the reason is written to `%APPDATA%\LanMonitoring\logs\startup-error.log`. Send that file when asking for help. Other logs are in the same folder (`lanmonitoring.log`, `tray.log`).
