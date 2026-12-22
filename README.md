# Lan Monitoring

Network and server monitoring: ping/port checks, incident log, WAN lines over SNMP, syslog, Telegram alerts, device discovery, a reports page. Web dashboard on port 8080.

Current version: 1.9.32.

Device usage is collected from Sophos firewall traffic logs only for selected internet lines. Change the selection in Edit line. The live card estimates upload, download, and total Mbps from the last 60 seconds of received logs; the dated report shows data volume. Previous usage files are kept separately and not included in the WAN-only report.

Each line card shows what the firewall says about its gateway, from the Gateway up and down syslog messages: the state, the time that state last changed, and the text of the last message. That reading is kept apart from the port state.

The tool does not ping the router address on its own. To watch the router, add its address on the Devices page like any server, then pick that device in Edit line: its state, its alerts and its incident log come from there, and the line card shows that state.

The internet lines are read from the firewall's syslog messages only: a line is added by its gateway name, its state comes from the Gateway messages, and nothing on that page is read over SNMP.

Install it with the setup, which is the supported way in. If you would rather not install anything, the same release also carries a portable copy. Everything after that is the same.

## Normal install: the setup and the Windows service

Download `LanMonitoring-<version>-setup.exe` from the [latest release](../../releases/latest) and run it. Press Next until it finishes; at the end Windows asks once for administrator approval, because the setup registers the Windows service `LanMonitoring`.

- The files go into `%LOCALAPPDATA%\Programs\LanMonitoring` for the current user. The service is what runs the app: Automatic, as LocalSystem, so monitoring starts at boot with nobody logged in and keeps running after you close the browser. There is nothing to switch on in Settings: the service is the start-with-Windows.
- "Lan Monitoring" appears in the Start Menu, with "Uninstall Lan Monitoring" next to it. To stop, start or restart the monitoring, use `services.msc` (service name `LanMonitoring`), or the tray icon.
- If you refuse the administrator prompt, the program is still installed but no service is registered, so it only runs while you start it. Register the service later from an administrator command line: `LanMonitoring.exe --install-service`.
- The service commands: `--install-service` registers it and starts it now, and `--remove-service` stops it and removes it without touching the data; both need an administrator command line. `--service-status` reads its state and needs no administrator.
- The setup also installs a watchdog task that runs every five minutes as SYSTEM: if the service is stopped without a shutdown or a deliberate stop, it starts it again and writes one line to the activity log. It is removed on uninstall.
- Your data stays in `%APPDATA%\LanMonitoring`. The setup and the uninstaller never touch it.
- The exe is not code-signed, so SmartScreen may say "Windows protected your PC" the first time. Press More info, then Run anyway.
- Updates happen inside the app, and the installed copy is replaced in place while the service keeps running.

## Portable copy: run it from a folder

The same release also carries `LanMonitoring-<version>-windows.zip` and `LanMonitoring-onefile-<version>.exe`. These are alternatives to the setup, not another kind of install: nothing is registered and nothing starts with the machine.

- Unzip the whole archive into a fixed folder, for example `C:\Lan Monitoring`, and double-click `LanMonitoring.exe`. Never run it from inside the zip, and keep the exe next to the `_internal` folder. The single-file exe is the same thing in one file: it unpacks itself into a temporary folder when it starts.
- Nothing is installed and no service is registered. It runs under the account that started it, it stops when you sign out or close it, and it does not start with Windows by itself. If you need it monitoring at boot with nobody logged in, use the setup above.
- It uses the same data folder, `%APPDATA%\LanMonitoring`, so a portable copy and an installed copy on the same machine see the same devices and settings.
- To update it, download the new archive and unzip it into a new folder.

A fresh install starts in English with the light theme. Change both in Settings -> "Appearance and language"; an existing choice is never overwritten by an upgrade.

## Using it

- Dashboard on `https://127.0.0.1:8443` (the old `http://127.0.0.1:8080` link still answers and redirects). Access from other devices is off by default; turn it on in Settings -> "Access and certificate", and install the certificate on those devices once.
- Updates happen inside the app: the version chip opens the update window, which downloads the setup, checks it against `checksums.txt`, and hands it to your own desktop session. If nobody is signed in, it gives you the verified setup as a download instead. Nothing is replaced until the checksum matches.
- Settings -> "Backup & Restore": export a backup (devices, settings, internet lines, incidents; the Telegram token and SNMP settings are opt-in, password protection on by default), restore one from a file, and below a divider the factory default action.
- The automatic backup can be password protected (1.7.3): tick "Protect the automatic backup with a password", and every run writes an encrypted file. The password is saved in the settings file, like the Telegram token, because the run has no one at the keyboard; a run that cannot encrypt fails and says why instead of writing a plain file.
- The Activity tab lists every operation with its time, the address of the device that did it and the result, filtered by date and type, with an export that offers PDF and CSV. Passwords are never recorded. Every sign-in attempt also sends a Telegram message when Telegram alerts are on.
- Factory default deletes whichever of its 19 items you tick, from the devices and the logs through the settings groups to the accounts and the HTTPS certificate, or all of them with "Delete all data". The account you are signed in with and its password are kept. It offers a backup first (yes preselected, and if you skip it you get a warning that the data cannot be recovered), and deleting all data requires typing RESTORE. The dashboard password is never deleted.

## Run from source

`python app.py` (Python 3.12, standard library only). See `README.en.txt` and `README.ar.txt` for the full guide in both languages.

## Build and tests

GitHub Actions builds the exe on every `v*` tag and attaches the files to a release (`.github/workflows/build.yml`). Every build runs the unit tests in `ci/`, then `ci/check-bundle.ps1`, `ci/check-version.ps1` (version labels on the built artifacts, plus a self-test that a wrong footer fails), `ci/smoke.ps1`, `ci/e2e_backup.py`, `ci/test_factory_reset.py` (each subset wipes only what it names, RESTORE is enforced for all-data, the offered backup restores), `ci/ui_audit.py` (every tab and every modal rendered in a real browser in both languages, with a screenshot of each, failing if Arabic is left in the English dashboard), and `ci/test_strings.py` (every user-visible string, native dialogs and glued-together text included, must have an English form).

## Troubleshooting

If the app fails to start, the reason is written to `%APPDATA%\LanMonitoring\logs\startup-error.log`. Send that file when asking for help. Other logs are in the same folder (`lanmonitoring.log`, `tray.log`).
