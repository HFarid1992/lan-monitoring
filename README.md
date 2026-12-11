# Lan Monitoring

Network and server monitoring: ping/port checks, incident log, WAN lines over SNMP, syslog, Telegram alerts, device discovery. Web dashboard on port 8080.

## Install (Windows)

Download `LanMonitoring-<version>-setup.exe` from the [latest release](../../releases/latest) and run it. Press Next until it finishes; at the end Windows asks once for administrator approval, because the setup registers the Windows service `LanMonitoring`.

- The files go into `%LOCALAPPDATA%\Programs\LanMonitoring` for the current user. The service is what runs the app: Automatic, as LocalSystem, so monitoring starts at boot with nobody logged in and keeps running after you close the browser.
- If you refuse the administrator prompt, the app is still installed and works as a desktop app, but it will not start with Windows until the service is registered. Do it once from an administrator command line: `LanMonitoring.exe --install-service`.
- Your data stays in `%APPDATA%\LanMonitoring`. The setup and the uninstaller never touch it.
- The exe is not code-signed, so SmartScreen may say "Windows protected your PC" the first time. Press More info, then Run anyway.

The `LanMonitoring-<version>-windows.zip` and the single-file exe are still attached to every release for a copy you can run from any folder without installing anything. They are the fallback, not the way in.

A fresh install starts in English with the light theme. Change both in Settings -> "Appearance and language"; an existing choice is never overwritten by an upgrade.

## Using it

- Dashboard on `http://127.0.0.1:8080`, reachable from the LAN on the machine's address.
- Updates happen inside the app: the version chip opens the update window, which downloads the setup, checks it against `checksums.txt`, and hands it to your own desktop session. If nobody is signed in, it gives you the verified setup as a download instead. Nothing is replaced until the checksum matches.
- Settings -> "Backup & Restore": export a backup (devices, settings, internet lines, incidents; the Telegram token and SNMP settings are opt-in, password protection on by default), restore one from a file, and below a divider the factory default action.
- The automatic backup can be password protected (1.7.3): tick "Protect the automatic backup with a password", and every run writes an encrypted file. The password is saved in the settings file, like the Telegram token, because the run has no one at the keyboard; a run that cannot encrypt fails and says why instead of writing a plain file.
- Factory default deletes whichever of devices, logs, internet lines and settings you tick, or all of them with "Delete all data". It offers a backup first (yes preselected, and if you skip it you get a warning that the data cannot be recovered), and deleting all data requires typing RESTORE. The dashboard password is never deleted.
- Settings -> "Start with Windows" exists for a desktop copy. When the app runs as the service it is replaced by a line saying the service already starts with Windows, because a Startup shortcut would only start a second copy that the single-instance guard closes.

## Run from source

`python app.py` (Python 3.12, standard library only). See `README.en.txt` and `README.ar.txt` for the full guide in both languages.

## Build and tests

GitHub Actions builds the exe on every `v*` tag and attaches the files to a release (`.github/workflows/build.yml`). Every build runs the unit tests in `ci/`, then `ci/check-bundle.ps1`, `ci/check-version.ps1` (version labels on the built artifacts, plus a self-test that a wrong footer fails), `ci/smoke.ps1`, `ci/e2e_backup.py`, `ci/test_factory_reset.py` (each subset wipes only what it names, RESTORE is enforced for all-data, the offered backup restores), and `ci/ui_audit.py` (the settings, Backup & Restore, factory default, folder browser and update screens rendered in a real browser, in both languages, with a screenshot of each), and `ci/test_strings.py` (every user-visible string, native dialogs included, must go through the translation layer).

## Troubleshooting

If the app fails to start, the reason is written to `%APPDATA%\LanMonitoring\logs\startup-error.log`. Send that file when asking for help. Other logs are in the same folder (`lanmonitoring.log`, `tray.log`).
