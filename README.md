# Lan Monitoring

Network and server monitoring: ping/port checks, incident log, WAN lines over SNMP, syslog, Telegram alerts, device discovery. Web dashboard on port 8080.

## Download (Windows)

Get `LanMonitoring.exe` from the [latest release](../../releases/latest). No Python needed.

- Double-click: starts hidden with a tray icon (Open Web / Restart / Exit).
- `LanMonitoring.exe --enable-startup` / `--disable-startup`: start with Windows.
- `LanMonitoring.exe --stop`: stop the tray and the app.
- Your data lives in `%APPDATA%\LanMonitoring`. It is never part of this repository.

## Run from source

`python app.py` (Python 3.12, standard library only). See `README.en.txt` and `README.ar.txt`.

## Build

GitHub Actions builds the exe on every `v*` tag and attaches it to a release (`.github/workflows/build.yml`).
