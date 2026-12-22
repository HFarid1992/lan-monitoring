==========================================================
 Lan Monitoring - network and server monitoring
 Version 1.9.27
==========================================================

This file explains the tool from the first install (or the first
unzip, for the portable copy) to the last feature it has. Every section is numbered steps, and every button and
field is written with the exact name you see on screen.


==========================================================
 0) The short version (exe first)
==========================================================

  1. Run LanMonitoring-<version>-setup.exe and press Next until it
     finishes (section c2). That is the normal way in: it installs
     the app and registers the Windows service, so monitoring
     starts at boot with nobody logged in and keeps running after
     you close the browser. There is nothing to switch on in
     Settings.
  2. Or run it from a folder with no install at all (section c2b):
     unzip LanMonitoring-<version>-windows.zip and double-click
     LanMonitoring.exe. That copy runs only while it is running,
     and it does not start with Windows by itself.
  3. Open https://127.0.0.1:8443 , or the Lan Monitoring icon by the
     clock if you are running the desktop copy. The old
     http://127.0.0.1:8080 link still works and sends you to HTTPS.
  4. The page opens by itself in your default browser on
     http://127.0.0.1:8080 once the server answers.
  5. A Lan Monitoring icon sits next to the clock: Open Web,
     Restart App, Update, Exit.
  6. Settings -> "Backup & Restore" to carry your data to another
     machine, and for the factory default action.

Everything below explains each piece in detail.

==========================================================
 0.1) What is new in 1.8.4
==========================================================

  1. In the add-line form the user picks the port and nothing else:
     the temporary name is PortN, and the first Gateway message from
     Sophos for that port renames the line to the gateway name
     (gatewayname).

  2. The rename happens once only; a name the user edited by hand is
     never changed, and the rename is recorded in the activity log.

  3. The name stays editable, and the card says the name is temporary
     until the Sophos message arrives.

  4. This file and the Arabic one were updated to 1.8.4.


==========================================================
 0.1) What is new in 1.8.3
==========================================================

  1. Every internet line carries a Sophos sees it line on its card,
     in one of five states: local fault, local fault with the router
     not answering, internet fault, up, and no messages from Sophos,
     each with a colour and the time of the last change. The source
     is Sophos alone, separate from ifOperStatus and the gateway
     ping.

  2. The card shows the last time the line went down, the last time
     it came back and the length of the last outage.

  3. The internet lines log carries a back time column like the
     incident table, and down and back pair per line.

  4. The program captures gateway names from the Sophos messages and
     lists them on the lines page. The port comes from the name when
     it carries it (DHCP_Port2_GW is Port 2), otherwise it says port
     unknown. A line added with a matching name links automatically.

  5. Adding a line: pick the port and the address, subnet, port
     gateway, speed, alias and state fill themselves, each with its
     source, and any field that is not certain stays empty and marked
     not sure.

  6. The first run after the upgrade archives the old lines and logs
     into logs-lines-old.zip and then clears them once. Devices,
     settings, accounts and the old backups stay.

  7. The active tab keeps its sub-list open, and choosing an item no
     longer closes it (a 1.8.2 bug).

  8. This file and the Arabic one were updated to 1.8.3.


==========================================================
 0.1) What is new in 1.8.2
==========================================================

  1. The log is four pages in the sidebar: incident log, internet
     lines log, readings log and program log. The combined network
     logs page is gone, and the red badge stays on the log entry.

  2. The program log shows the whole file newest first, with the
     rotated files, and show more continues to the oldest stored
     line. Five rotated files of five megabytes each, so about
     30 MB of history.

  3. Every log page has the same header (title, total and unread,
     the last update, every event is kept) and the same toolbar:
     refresh now, filter, mark read, select all, delete selected,
     clear and export.

  4. One export across the program: the export button opens PDF and
     CSV, carries what the current filter shows, and uses the same
     file names and header row. That covers the four logs, the
     activity page and the reports page.

  5. The first run after the upgrade writes one archive named
     logs-old.zip into the data folder, then clears the old logs
     (incidents, line events, readings, the hourly rollup, the
     activity log and the program log files). Devices, lines,
     settings, accounts and the old backups are untouched, and the
     reports page starts from zero. It happens once only.

  6. Activity details read in the current interface language
     whatever language the operation was done in.

  7. This file and the Arabic one were updated to 1.8.2.


==========================================================
 0.1) What is new in 1.8.1
==========================================================

  1. User accounts now carry a permission tree: the Users screen has add an
     account and edit an account, and every section and every item inside it
     has a read only or read and write level. The server checks them.

  2. Change the password is on by default for every account and shows only
     that account; manage users is off by default and only it shows the other
     accounts.

  3. A disabled account cannot sign in, with a clear message, its sessions are
     closed and its permissions stay until you enable it again.

  4. Sign out everywhere for each account, the last sign-in with its time and
     address in the list, and a Telegram notice for any account change.

  5. The activity log: an on what column, a coloured result, a filter by
     account, a search over the details, and long details that open under the
     row.

  6. Start with Windows is gone, because the service is what starts with
     Windows, and access and certificate are two rows: network access and the
     HTTPS certificate.

  7. Arabic texts that showed in the English interface are fixed, and the
     automated check catches them now.

  8. This file and the Arabic one were updated to 1.8.1.


==========================================================
 0.2) What is new in 1.8.0
==========================================================

  1. The Log tab now has two pages in the sidebar:
     - Network logs: device incidents, internet line events and the hourly
       readings log. Everything network in one page.
     - Program log: the program and service log on its own.
     Each page is its own card with its own title, and the unread incident
     badge stays on the Log tab.

  2. The sidebar section called WAN is now "خطوط الإنترنت" in Arabic, and
     stays WAN in English.

  3. No automatic pruning of logs any more. There were three caps that
     deleted on their own: 500 incidents, 200 line events, and 90 days of
     readings. All three are gone, and the logs stay until you delete them.

  4. Long logs load page by page with a Show more button under each table.
     Nothing is deleted to keep the size down.

  5. The line events log now has the same controls as the incident table:
     refresh now, filter by line, mark as read, select all, delete selected,
     the summary, and the duration.

  6. The activity log has a new User column with the name of the account that
     did the operation, and the Details column now carries the device or line
     that changed, the fields that changed and the reason a failure happened,
     instead of the HTTP code. The Telegram login alert carries the name too.

  7. User accounts: each account has a username, a password and permissions -
     the allowed pages, can edit (otherwise it is read-only) and sensitive
     settings (Telegram, passwords, backup, data wipe, the TLS certificate and
     user management). Permissions are enforced on the server: a page the
     account does not have is refused even from a direct link, and a read-only
     account cannot save. After the update the current password stays as it is
     and becomes an admin account with every right, and signing in is by
     username and password. The Users screen appears only for an account with
     the sensitive right, and the last account with those rights cannot be
     deleted.

  8. Discover devices is now an item in the side menu under the network page,
     below add device, and the toolbar button is gone.

  9. The update check reads the latest version from the releases/latest
     redirect instead of the GitHub API, so the rate limit no longer affects
     it, and a failed check says it could not confirm instead of showing a
     wrong number.

  10. This file and the Arabic one were updated to 1.8.0.


==========================================================
 0.2) What is new in 1.7.12
==========================================================

  1. The update now works over Remote Desktop: the tool tries the console
     session and every active session, and takes the first one that really
     has a signed-in user, instead of trusting the console session number.

  2. That fixes these cases:
     - A machine sitting at the logon screen while you work over RDP: it
       used to say nobody is signed in while a session was live, and now it
       hands the wizard to the session you are in.
     - Fast user switching: the old console session is disconnected, and the
       wizard goes to the active session.
     - A machine with no console session at all (RDP to a server): it walks
       the sessions.

  3. The log now names the session it picked and what each session it tried
     answered, so a failure explains itself. The line is in
     %APPDATA%\LanMonitoring\logs\lanmonitoring.log under [update].

  4. This file and the Arabic one were updated to 1.7.12.


==========================================================
 0.3) What is new in 1.7.11
==========================================================

  1. Check history is kept for 90 days instead of 32: the last 24
     hours keep their full detail, and every older hour is rolled up
     into one summary line per hour, kept for 90 days. The week,
     month and custom periods on the Reports page now have real data
     behind them, so periods can be compared.

  2. Files: detail stays in history.json, and the rollup is a new
     file called history-rollup.json. The rollup is written when an
     hour closes, not on every cycle, so the tool stays light.

  3. An install upgrading from 1.7.10 keeps its history: anything
     older than 24 hours moves into the rollup the first time the app
     starts.

  4. This file and the Arabic one were updated to 1.7.11.


==========================================================
 0.4) What is new in 1.7.10
==========================================================

  1. The sidebar section called Lines is now called WAN in both
     languages. The line cards and the settings group names are
     unchanged.

  2. Every button now sits in one place, with nothing repeated:
     - Under WAN in the sidebar: Add line and Interface diagnostics.
     - On the WAN page: Read now and Check internet.
     - Under Network in the sidebar: Add device.
     - On the network page: Discover devices.

  3. The Log tab is one card with three sections in order: Network
     log (device incidents with their filter row), WAN log (the line
     events that used to sit on the WAN page), and Program log. The
     WAN page and the Network page show current state only, and every
     log lives in the Log tab.

  4. The Telegram alerts are off message is shown in the page's
     language and is no longer stored in one fixed language.

  5. This file and the Arabic one were updated to 1.7.10.


==========================================================
 0.5) What is new in 1.7.9
==========================================================

  1. The sidebar section called Devices is now called Network, and the
     two actions under it are unchanged: add device and discover
     devices. Nothing else changed - not the page, not the discovery,
     not the cards.

  2. This file and the Arabic one were updated to 1.7.9.


==========================================================
 0.6) What is new in 1.7.8
==========================================================

  1. Every log in one place: the program log card moved from the
     diagnostics page into the Log tab, straight under the incidents
     table. It shows the last 200 lines of logs\lanmonitoring.log
     with the line count and a refresh button, exactly as before.

  2. The diagnostics page is now titled diagnostics. It keeps the
     interface list, the failover check and the syslog messages; the
     program log is no longer on it.

  3. The interface list in the add line window and in interface
     diagnostics shows ports only: any interface named Port1..PortN
     (or PortA1, or Port4.4). Everything else, such as host0, dfq,
     crypto_0, vfp_xfrmveth0, spq, loopback, tunnels and the wireless
     interface, is left out.

  4. The router ping target is required now, and it fills itself from
     the default route the firewall returns for the port you picked.
     When the firewall answers no routing table, or has no default
     route, the field stays empty and you type it; nothing is guessed.
     You can still change it.

  5. This file and the Arabic one were updated to 1.7.8.


==========================================================
 0.7) What is new in 1.7.7
==========================================================

  1. A new tab called Activity, next to the log. It lists every
     operation on the app: the time, the operation, the address of
     the device that did it, and the result. Recorded operations
     include sign-in and failed sign-in attempts, adding or editing
     a device, changing settings, reading the lines, backups,
     erasing data, and updates.
     - Filter by date with From date and To date.
     - Filter by type from the list beside them.
     - Export CSV downloads the rows on screen and opens correctly
       in Excel.
     Passwords and passcodes are never recorded here; only the
     operation name is stored.

  2. Every sign-in attempt now sends a Telegram message: succeeded
     or failed, with the time and the address it came from. It uses
     the Telegram settings you already have; if alerts are off or
     the token is missing, nothing is sent.

  3. The read interfaces list shows physical ports only
     (Port1..PortN). Internal interfaces such as lo, dummy, ipsec,
     sit, gre, gretap and erspan are not listed. A line already
     linked to an internal interface stays visible, so it never
     disappears from under you.

  4. Every port in that list now shows its IP addresses, and an
     alias address appears as an additional address on the same
     port. For example Port3 carrying 192.0.2.10/29,
     192.0.2.11/29 and 198.51.100.20/24 shows all three.
     Addresses come from ipAddrTable, with ipAddressTable as a
     fallback, and a small line under the list names the table that
     answered.

  5. The Keywords from Sophos messages field in the add line
     window is now tied to the port: choosing the interface fills
     it with the port name (Port3 for example) and locks it, so it
     cannot be typed in or cleared by hand. Change the port and it
     changes with it. In the edit window for an existing line it
     shows the saved keywords as they are.

  6. The settings row called checks and alerts is now called device
     alerts, so it is clear it covers devices and matches the
     Telegram alerts row below it. The settings themselves are
     unchanged.

  7. This file and the Arabic one were updated to 1.7.7.


==========================================================
 0.8) What is new in 1.7.6
==========================================================

  1. The dashboard is served over HTTPS. On its first run the app
     creates a certificate for this install and uses it for the
     server. The address is now https://127.0.0.1:8443, and
     https://<machine address>:8443 from other devices. The old
     http://127.0.0.1:8080 link still works and redirects to HTTPS.

  2. On the machine that runs the app the certificate goes into the
     Windows trusted root automatically (the service does it as
     SYSTEM), so the browser shows no warning there.

  3. On any other Windows machine: Settings -> "Access and
     certificate" -> "Download the Windows certificate installer",
     then right-click the file -> Run with PowerShell (as
     administrator). The file takes the certificate from the server
     itself and checks its thumbprint before installing it.

  4. On a phone: the same section's "Download the certificate", then:
     Android: Settings -> Security -> Encryption & credentials ->
     Install a certificate -> CA certificate -> pick the file.
     iPhone: download the file, then Settings -> General -> VPN &
     Device Management -> install the profile, then Settings ->
     General -> About -> Certificate Trust Settings and turn on
     verification for it.

  5. Network access is off by default: the page opens from the
     machine running the app only. To open it from a phone or any
     device on the network: Settings -> "Network access" ->
     "Allow access from other devices on the network". The change
     applies immediately with no restart, and the address other
     devices should use is written next to it. If the machine
     address changes, create a new certificate and install it again.

  6. The admin password is now at least 8 characters (it was 6).

  7. The language and the direction are set before the page is
     painted, so there is no flash of Arabic in an English UI or the
     other way round. Every UI string now comes from one dictionary
     (web/i18n.js) in both languages, and the Reports summary block
     reads as normal Arabic sentences in the Arabic UI.

  8. Fixed: text kept the old language after switching the UI
     language (the summary block did) - switching now redraws every
     section.


==========================================================
 0.9) What is new in 1.7.5
==========================================================

  1. There is a Reports tab. One page answers "how was the
     network this period": average uptime, incidents, total
     downtime, average latency, the worst device and the best
     device at the top, then a chart of uptime over the period,
     the incidents by hour of the day, a chart of average
     latency, a short summary in plain words, a table of every
     device you can sort by clicking a column, the internet lines
     with their availability and speed, and the line events.

  2. The period is Today, Week, Month, or Custom. Custom opens a
     "From" and a "To" date box; one date in both boxes is a
     single day. The device list beside them narrows the whole
     page to one device.

  3. Two exports sit in the corner: "Export CSV" writes the
     device table as a CSV file, and "Export PDF" opens the
     browser's print window on a clean copy of the page with your
     company name and the period on it, so it can be printed or
     sent to a client.

  4. The numbers come from the check history the tool already
     keeps, so the report costs nothing extra while it runs. Each
     hour now also stores its slowest answer, which is where the
     "Max latency" column gets its value.

  5. The page is translated like the rest of the dashboard, and
     ci/test_reports.py in the build checks the period maths, the
     KPIs, the hourly and daily series, the line availability and
     the CSV columns.

  6. This file and the Arabic one are updated to 1.7.6.

==========================================================
 0.10) What is new in 1.7.4
==========================================================

  1. The interface list in "Add internet line" speaks the
     dashboard's language. With the dashboard in English, the line
     above the table now reads "3 interface(s) — click the row you
     want" instead of Arabic, and the empty answer reads "No
     interfaces". The name the tool suggests for an interface with
     no name ("Interface 3") and the "added" tag follow the same
     language.

  2. Every other place that glued an Arabic word onto a number or
     onto another word went the same way: the "still down" tag in
     the log, the stale-reading note and the internet, router,
     last-read, last-change and last-event rows on a line card, the
     download, upload and errors labels, the edit and delete
     buttons, the device status pills (up, down, slow, paused, not
     yet), the internet state pill, the "check stopped" bar and its
     restart button, the "last round had an error" bar, the
     discovery empty message, its "Add selected (n)" button and the
     device name it suggests, and the discovery kind tags.

  3. The build now refuses this class of defect. ci/test_strings.py
     reads the page script and fails on any Arabic string that has
     no English form: it must go through the translation call, or
     be a key of the translation table, or sit in a table that
     carries both languages on purpose. ci/ui_audit.py now opens
     every tab and every modal in both languages (add device with
     each check kind, add internet line with the interface list and
     with its empty and failed answers, discovery with results, the
     log, the reports) and fails if Arabic is rendered in the
     English dashboard.

  4. This file and the Arabic one are updated to 1.7.4.

==========================================================
 0.10) What is new in 1.7.3
==========================================================

  1. The automatic backup can be password protected. In Settings
     -> "Backup & Restore", under "Take a backup on its own on
     schedule", tick "Protect the automatic backup with a
     password" and type the password twice, 8 characters or more.
     Every run after that writes an encrypted file, named with ENC
     instead of PLAIN, and it asks for that password when you
     restore it. The password is saved in the settings file on
     that machine, the way the Telegram token is, because the run
     has to happen with nobody there. When a password is saved,
     the switch shows it: leave the two fields empty to keep it,
     or type a new one to replace it. Untick the switch to go back
     to the plain file. If a password is set and the encryption
     cannot run, the run fails and says why in the log; it never
     writes an unencrypted file instead. The manual export keeps
     its own password field, unchanged.

  2. The number next to Log is gone completely when nothing is
     unread. 1.7.2 stopped showing the digit, but the outlined box
     could still appear on a machine whose counter had reached zero
     before. Now nothing is drawn at all until an incident arrives.
     The build renders the sidebar in Arabic and English on every
     release and fails if anything shows at zero.

  3. This file and the Arabic one are updated to 1.7.3.

==========================================================
 0.10) What is new in 1.7.2
==========================================================

  1. "Start with Windows" no longer fails when the app runs as the
     service. It used to write a shortcut into the SYSTEM profile,
     where there is no Startup folder, so the switch answered
     "Could not change Start with Windows". Now, when the service
     is what is running, that switch is replaced by one line saying
     the service already starts with Windows and where to manage it
     (services.msc). A desktop copy keeps the switch exactly as it
     was. The installer no longer offers its own start-with-Windows
     tick either: the service is the thing that starts at boot.

  2. Settings has a new entry name: "Backup & Restore". Inside it
     there are two sections. Backup holds the export that was
     always there, unchanged. Restore holds restore-from-file, and
     below a divider the factory default action, in red, away from
     anything you use every day.

  3. Restore factory default is a list you tick: devices, internet
     lines, logs (incidents and readings), settings (language,
     theme, Telegram, SNMP), and "Delete all data" which ticks all
     four. Any combination is allowed, so you can wipe the devices
     and the logs and keep your settings. Deleting all data asks
     you to type RESTORE first; a partial wipe only needs the
     normal confirmation. Before anything is deleted it offers a
     full backup (yes preselected, in the backups folder inside
     your data folder). If you skip the backup the wipe still runs,
     with a warning that the data cannot be recovered. The
     dashboard password is never deleted, so the dashboard stays
     protected.

  4. The data-location row that 1.7.1 added to Settings is gone. It
     was added without an English translation, and it is not
     needed.

  5. Every screen added in 1.7.x now goes through the translation
     layer in both languages. The build renders the settings,
     Backup & Restore, factory default and update screens in a real
     browser in Arabic and English and fails if a string stays in
     the wrong language.

  6. A fresh install now starts in English with the light theme.
     Change both in Settings -> "Appearance and language". A saved
     choice is never overwritten by an upgrade, and a factory
     default reset goes back to English and light.

  7. "Pick..." in Settings now opens a folder browser inside the
     dashboard: the drives, the folders, Up, and "Use this folder".
     The Windows folder dialog it replaced could never appear when
     the app runs as the service, because the service has no
     desktop. The typed path field still works as before.

  8. The number next to Log is hidden when nothing is unread,
     instead of showing 0.

  9. This file and the Arabic one are updated to 1.7.2.

==========================================================
 0.10) What is new in 1.7.1
==========================================================

  1. The update now reaches you even when the tool runs as a
     service. The service has no desktop of its own, so 1.7.0 could
     open the setup where you could not see it and still say it was
     open. Now the setup is handed to the session you are signed in
     to, so the wizard appears on your own screen. If nobody is
     signed in to Windows, the dashboard gives you the verified
     setup as a download instead: it lands in your Downloads
     folder, and you open it with a double-click. The tool never
     says the wizard opened when it did not.

  2. The version number is right everywhere. The badge next to the
     version could show an older release as if it were newer, so a
     tool already up to date looked out of date. The footer, the
     navigation column and the update window now agree, and a check
     that found nothing newer clears the old badge.

  3. Settings has a "Data folder" row: it shows the folder the tool
     is really using at that moment (the service can be pointed at
     a different one). Press it to copy the path.

  4. The number on the Log tab counts the incidents you have not
     opened yet, and it goes to zero when you open the Log. How many
     incidents are still open right now is shown inside the page.

  5. Reports has a "Lines in the same period" table: for every
     internet line, the uptime, the downtime and how many times it
     went down, for the day, the week or the month you picked. It is
     counted from the line's own down and back events.

  6. The old file-swap helper is gone. Nothing copies the program
     over itself any more; the setup file is the only thing that
     replaces the files.

  7. This file and the Arabic one are updated to 1.7.1.

==========================================================
 0.11) What is new in 1.7.0
==========================================================

  1. The tool can now run as a real Windows service, named
     LanMonitoring. It appears in services.msc, Windows starts it at
     boot with nobody logged in, it serves the same dashboard on the
     same port from the same data folder, and Windows restarts it by
     itself if the process dies. One command from an administrator
     shell installs it (section c4), and that command removes the old
     scheduled task first if it is registered, so the two never run
     side by side.

  2. Removing the service never touches %APPDATA%\LanMonitoring.

  3. The scheduled task, the ZIP and the installer all still work as
     before: the service is the recommended way to keep the tool
     running, not a replacement that breaks the others.

  4. Update now works the way VLC's does: it downloads the new
     version's setup file, checks it against checksums.txt and opens
     it. The setup does the work (stops the service, replaces the
     files in the same folder, starts the service again), so the
     tool no longer swaps its own files and has nothing running in
     the background. Close the wizard and nothing changes.

  5. This file and the Arabic one are updated to 1.7.0.

==========================================================
 0.12) What is new in 1.6.9
==========================================================

  1. A stalled name lookup can no longer stall a check. A device that is
     entered as a name (not an IP) used to be looked up inside the socket
     call, where the operating system's resolver has no time limit; if the
     DNS server stopped answering, that one device could hold the whole
     check cycle. The lookup now has a hard limit of two seconds, and on
     plain http the check connects straight to the address it just found,
     with the name sent as the Host header. If the lookup does not answer
     in time, the device is recorded as down with that reason and the
     cycle moves on. https still connects by name, so the certificate is
     still checked against the name.

  2. The dashboard now shows the check loop itself: whether it is running,
     when it last finished a cycle, and how many times it had to be
     restarted. If the loop stops, that line turns red, says how long it
     has been stopped, and carries a "restart the check" button, so a
     stall is visible on the first screen instead of being noticed later.

  3. This file and the Arabic one are updated to 1.6.9.

==========================================================
 0.13) What is new in 1.6.8
==========================================================

  1. English mode is clean on the diagnostics page. These lines still
     came out in Arabic when the interface was English, and are now
     translated: the last read and the device name, the detection
     limits, the last failover event, the last alert attempt, the
     received message count with the failover/link events, and the
     "showing N of M received messages" line.

  2. The rest of that page is translated too, so nothing on it is
     Arabic in English mode: the interface table, the warning for a
     line whose interface is missing, the shift-health table, the
     checks table, the self-test, and the raw syslog table.

  3. This file and the Arabic one are updated to 1.6.8.

==========================================================
 0.14) What is new in 1.6.7
==========================================================

  1. A one-click install: LanMonitoring-<version>-setup.exe. It installs
     for the current user into %LOCALAPPDATA%\Programs\LanMonitoring
     with no administrator rights and no UAC prompt, adds a Start Menu
     shortcut, an optional desktop shortcut, an optional start-with-
     Windows shortcut, and a normal uninstaller. Uninstalling removes
     the program only; the data folder %APPDATA%\LanMonitoring stays
     exactly as it is.

  2. A scheduled task at boot that runs as SYSTEM, so the tool is
     monitoring before anyone logs in, with no page and no tray icon.
     It uses the same data folder, so devices, settings, incidents and
     history are the same ones. Registering it is a one-time
     administrator action; the commands are in section t below.

  3. One copy only. The program now holds a single Windows-level lock,
     so if the tray, the startup shortcut and the task all try to read
     the same files at once, the second copy closes quietly and writes
     one line to the log instead of running alongside the first.

  4. The in-app update was proved on an installed copy, in the same
     folder the installer uses, not only on a copy in a temp folder.

  5. This file and the Arabic one are updated to 1.6.7, with the
     install, the task and the uninstall written out.

==========================================================
Everything that was in 1.6.6 is still there:
==========================================================

  1. The automatic backup is now daily or weekly, each with its own
     time. Settings, backup: "How often" picks every day or every
     week. Weekly keeps the day and hour pickers as before; daily has
     its own hour. Both are stored, so switching between them does
     not lose the other one. How many backups are kept is unchanged.

  2. Full weekday names: Sunday, Monday, Tuesday, Wednesday,
     Thursday, Friday, Saturday. The pick sets the day the backup
     really runs on: pick Tuesday and it runs on Tuesday.

  3. The Sophos settings are part of the backup now: the firewall
     host, the community, the port, the poll interval, the syslog
     settings and the error threshold. The interface mapping still
     travels with the internet lines.

  4. Two separate switches for the sensitive data, both off by
     default: "include the Telegram bot token and the chat id" and
     "include the Sophos / SNMP settings". They are in the manual
     export and in the automatic backup, and each one applies on its
     own. A file made without the Sophos settings never wipes the
     Sophos settings on the machine that imports it.

  5. A manual pause. The device editor now has four buttons: 30
     minutes, 1 hour, 4 hours and "Pause manually". A manual pause has
     no end time, the card and the home row say "Paused manually", it
     survives a restart, and "Start now" is the only way back. No
     pause opens incident rows or sends alerts.

  6. The English UI in the settings page is fixed: weekday names, the
     pause buttons, the whole backup section and every settings label
     has an English string now. Translation matches whole labels only,
     so no Arabic word comes out mangled inside an English sentence.

  7. The tray item that said "Restart Service" now says "Restart App",
     because all it does is close the app and start it again. There is
     no Windows service.

==========================================================
Everything that was in 1.6.5 is still there:
==========================================================

  1. A 24-hour strip on every device card. Thirty small bars under
     the name and address, one per hour of the last 24 hours; the
     height of a bar is the average response time in that hour.
     Green is normal, amber is slower than your slow limit, red
     means the device was down during that hour, and a faint grey
     bar means there was no reading (the tool was closed). A time
     axis sits under the strip, from 24 hours ago to "now". The
     uptime next to the address is now the last 24 hours, not the
     uptime since the device was added.

  2. A new "Reports" tab in the sidebar, under "Log". Pick a device
     and a period (day / week / month) and you get a response-time
     chart, an uptime chart, and the incident list for the same
     device and window. The numbers are stored in history.json next
     to the other data files, kept for 32 days so the file does not
     grow for no reason.

==========================================================
Everything that was in 1.6.4 is still there:
==========================================================

  1. The alert repeats while a device stays down. The first alert
     is still the moment it goes down; after that the same device
     gets another message every 30 minutes until it comes back,
     and the recovery message carries the outage length. The
     interval is yours: Settings -> Telegram alerts -> "Alert me
     again while a device stays down" and the minutes under it
     (5 minutes at the least). The repeat count is saved with the
     device, so restarting the tool does not fire an alert at
     once.

  2. A daily digest on Telegram at 08:00. It says how many devices
     are up, slow and down, which ones are down right now and for
     how long, how many incidents happened in the last 24 hours
     and their total time, the average response time, and the
     state of every internet line. Change the time or turn it off
     in the same settings section. The time is read from the clock
     each time, so a restart at 09:00 still knows today's digest
     was sent and does not send a second one, and a machine that
     was off at 08:00 sends it when it comes back the same day.

  3. Pause a device for maintenance. In a device's edit dialog,
     under "Pause (maintenance)": 30 minutes, one hour, four hours,
     or "Pause manually", which has no end time. While it is paused
     there are no Telegram alerts and no incident rows for that
     device, the card and the Home row say "paused till 14:30" for a
     timed pause and "Paused manually" for a manual one, and a timed
     pause ends by itself with a normal check. "Start now" brings it
     back either way. The end time (or the manual flag) is saved with
     the device, so a restart does not lose it. A device that was
     down when you paused it has its incident closed with the reason
     "paused".

  4. A backup on its own. Settings -> Backup -> "Take a backup on
     its own on schedule": pick the folder (the "..." button opens the
     Windows folder picker), how often (every day or every week), the
     day and hour for the weekly one or the hour for the daily one,
     and how many copies to keep (8 by default). The file name is the same
     as the manual export, and when the number is exceeded it
     deletes only the copies it wrote itself, never a file it did
     not create, and never anything in a folder you changed to.
     "Take a backup now" does one immediately, to check the folder
     works.

Everything from 1.6.3 is still here:

==========================================================

  1. The backup file name now carries your company name from
     Settings, like
     LanMonitoring-ExampleCo-backup-2026-12-10-v1.6.3-PLAIN.json .
     The encrypted backup ends with -ENC now instead of having no
     ending at all. Characters Windows does not allow in a file
     name are removed, and when the company name is empty the name
     comes out as LanMonitoring-backup-<date>-v<version>-PLAIN.json
     with no double dash.

Everything from 1.6.2 is still here:

  1. Each group on the Home tab has its own refresh control in
     its header bar: "Refresh now" and the time of the last
     refresh, above the device list and above the line list. The
     one at the top of the page is still there.
  2. The lines group has six cards now, the same shape as the
     device cards: lines up out of the total, down, total
     download, total upload, total errors, and the newest read.
  3. The header row and the values under it sit on the same line,
     in Arabic and in English, dark theme or light. The IP and the
     interface used to be a small line under the name, so their
     header pointed at nothing and the value drifted away from it.
     Each one now has its own column, centred under its header,
     and the name keeps a column of its own.

Everything from 1.6.1 is still here:

  1. The two tabs in the left column carry a small count now:
     - a red number: how many items under that tab are down.
     - an amber number: how many are slow.
     - when both exist, a thin line separates them and the red
       number comes first: 2 | 5 means 2 down and 5 slow.
     - when everything under the tab is fine, there is no number
       and no mark at all.
     Devices and Lines work the same way.
  2. The update no longer uses PowerShell at all.
     - Press Update in the tray and answer Yes: the app copies
       itself to a temporary folder and hands the work to that
       copy. It waits for the app to close, backs the install
       folder up, puts the new files in place, starts the new
       version, and waits for it to answer on the port.
     - If the new version does not answer in about 25 seconds,
       the old files go back exactly as they were and the old
       version is started again.
     - If the update cannot be done at all, the message says
       what went wrong and gives the direct link to the update
       file, so you can install it by hand.
     - Every step is written to
       %APPDATA%\LanMonitoring\logs\update.log .
  3. In Settings, the company logo row shows the required size
     (400 x 160 px) next to the preview, and the help line says
     any other size is scaled to fit, never stretched.
  4. Saving any settings section now shows "Settings saved"
     inside the section, and the section closes by itself after
     two seconds instead of staying open.
  5. The devices tab shows devices only. The two internet-line
     cards that used to sit above them are gone: the Lines tab
     already shows the same lines with the interface, ping, the
     SNMP reading, download, upload and errors.
  6. On the Home tab the device list and the line list each have
     a header row that names every column: device, IP, latency,
     uptime 24h, incidents today, last check, status for the
     devices, and line, interface, download, upload, errors,
     last read, status for the lines. The small caption under
     each value is gone, and the columns line up in both
     languages.
  7. You can arrange the devices yourself: drag a row in the Home
     lists, or a card on the devices tab, to where you want it,
     and do the same with the lines. The order is saved in your
     data folder, so it is still there after a restart, and the
     devices tab, the lines tab and the Home lists all use the
     same order.
  8. The Home tab reads top-down now: the device cards, then the
     devices table, then the line cards, then the lines table.
     The device cards are total devices, up, down, slow, average
     latency and the last incident. The line cards are how many
     lines are up out of the total, and the total download and
     upload when the SNMP counters give them.
  9. Every tab that shows live data has the same control at the
     top: "Refresh now" and the time of the last refresh, on Home,
     devices, lines and the log. No tab leaves you guessing when
     it was last updated.
 10. Starting the tool again after you close it from the tray
     now always brings it back. Before, the new tray could decide
     that the old one was still running, close itself, and leave
     you with no window and no server.

Everything from 1.6.0 is still here:

  1. The tray menu has four items now: Open Web, Restart App,
     Update, Exit. Still English only, still the same icon.
     - Restart App stops the tool and starts it again. Your
       data is not touched.
     - Update checks GitHub for a newer release.
       - If there is one, a small window names the version and
         asks Yes / Cancel. Yes downloads it, checks the
         fingerprint, installs it and restarts the tool.
         Cancel does nothing at all.
       - If you are already on the newest version you get a
         small notification: "You are on the latest version X".
     - The update never runs on its own: no download starts
       before you press Yes.
  2. Fixed a real bug in the update check: checksums.txt used to
     describe the separate single-file exe on the same line the
     updater reads for the exe inside the ZIP, so a good update
     was refused with "fingerprint does not match". checksums.txt
     now has one line per file, and the build refuses to publish
     if any line does not match the file it names.
  3. The settings entries in the left column are no longer cut
     off: the column is a little wider.

Everything from 1.5.9 is still here:

  1. New first tab "Home" (الرئيسية) and the app opens on it.
     - A summary row on top: total devices, up, down, slow,
       average latency, lines status, and the time of the last
       incident.
     - Below it every device as one compact row: name, target,
       latency, uptime over the last 24 hours, incidents today,
       and the age of the last check, with its state.
     - Then every line as one compact row: name, interface,
       download, upload, error percentage, the age of the last
       reading, and its state.
     - "Refresh now" sits at the top of the page itself and
       shows the time of the last refresh next to it.

  2. The sidebar holds the actions now (the "B" layout).
     - Open a tab and its actions appear under it in the same
       column: Devices has Add device and Discover devices,
       Lines has Add line, Read now, Check internet and
       Interface diagnostics, Settings has its nine entries.
     - The page itself shows only the cards, with no buttons
       floating around them.
     - Clicking the open tab again closes its actions.
     - With the sidebar collapsed, clicking a rail icon opens
       the sidebar and its actions.

  3. Status dots instead of numbers.
     - Devices and Lines no longer show a count. A small dot
       turns red when anything under that tab is down, amber
       when something is slow, and disappears when all is well.
     - The Log tab keeps its number: it is the count of
       recorded incidents, and it turns red while any of them
       is unread.

  4. The log is readable now.
     - Every row has a checkbox, and unread rows carry a dot.
     - "Mark as read" marks the selected incidents.
     - "Select all" ticks every row.
     - "Delete selected" asks for confirmation first, then
       deletes the selected incidents for good. An incident
       that is still open (the device is down right now) can be
       marked read but is never deleted, so the return alert
       keeps working.
     - The old "Clear log" button is gone from the log and from
       the dashboard.

  5. Telegram chat id from inside the app.
     - In Settings -> Telegram alerts there is a button next to
       the chat id field that asks the bot which chats it can
       see, lists the groups and channels first and the private
       chats after them, and fills the field when you pick one.
       The field still accepts a value typed by hand.

  6. English when the app is English.
     - The diagnostics screen is fully translated.
     - The app's own log lines are written in English too, so a
       log you send can be read without translating it.
     - The screen labels follow the app language as before.



==========================================================
 1) What the tool does
==========================================================

You have devices and servers on a network. You want to know one of
them is down before a colleague calls to tell you.

The tool runs a small web page on your machine, checks the devices
you list every few seconds, and shows their state at a glance:

  1. Every device has a card with:
     - Its name, address and check type.
     - Its state: up / down / slow.
     - The last response time in milliseconds.
     - Uptime percentage since you added it.
     - The last 20 results as bars (green up, red down, amber slow).

  2. A strip at the top with six numbers: total devices, up, down,
     slow, average response, uptime.

  3. An incident log: every time a device goes down, the down time,
     the back time and the duration are recorded, and the log
     survives a restart.

  4. Internet lines: with a Sophos firewall, the tool reads the WAN
     interfaces over SNMP and shows download, upload and errors per
     line, and tells you when a line drops or the traffic switches.

  5. Telegram alerts: a message on your phone when a device goes
     down, and another when it comes back.

  6. Device discovery: a button that scans the network and lists live
     devices with IP, MAC and open ports, so you can add them in one
     click.

The problem it solves: instead of asking "is the server up?" all day,
the page answers that for you and tells you when the answer changes.


==========================================================
 2) What you need before starting
==========================================================

  1. Windows 10 or 11, 64-bit (Windows Server works too). The exe in
     the ZIP is the 64-bit build.

  2. Nothing to install. No Python setup, no libraries, no pip.
     LanMonitoring.exe carries Python 3.12 and everything it needs
     inside the _internal folder next to it, so the whole folder
     runs from a USB stick as it is. Keep the exe and _internal
     together.

  3. About 50 MB of free disk space.

  4. Internet: not required for the tool itself. Required only for
     Telegram alerts and the real internet check.

  5. Administrator rights: needed in one case only, if you want to
     receive syslog on port 514. Otherwise run it with your normal
     account.

  6. If you monitor a company network, run the tool on a machine
     inside that network (or while connected to the VPN). Checks run
     from the machine the tool runs on, not from the phone you are
     looking at.


==========================================================
 3) Files and folders, and where the data lives
==========================================================

Two different things, keep them apart: the program folder and the
data folder.

  a) The program folder:

     Installed copy (the normal way): %LOCALAPPDATA%\Programs\LanMonitoring
     Portable copy: the folder you unzipped into, for example
     C:\Lan Monitoring. Never run it from inside the ZIP.

  Either way the folder holds:

  LanMonitoring\
  |- LanMonitoring.exe     <- double-click this to start the tool
  |- _internal\            <- Python 3.12, the pages, the icon and
  |                           the tray script. Do not move it away
  |                           from the exe, and do not edit it.
  |- README.en.txt         <- this file
  |- README.ar.txt         <- the Arabic readme

  b) The data folder:  %APPDATA%\LanMonitoring

  For a user called <user> that is:
     C:\Users\<user>\AppData\Roaming\LanMonitoring
  Fast way there: press Win+R, type  %APPDATA%\LanMonitoring  and
  press Enter.

  What is inside:
  |- hosts.json        <- your devices and their order
  |- settings.json     <- settings, Telegram token, SNMP community,
  |                       password hash (never the password itself)
  |- wan.json          <- internet lines, their events and counters
  |- incidents.json    <- the incident log
  |- history.json      <- the last 24 hours of checks, in full detail
  |- history-rollup.json <- one summary line per older hour, kept 90 days
  |- sessions.json     <- login sessions (hashes only)
  |- logs\
     |- lanmonitoring.log  <- everything the tool does, and errors
     |- tray.log           <- anything wrong with the tray icon

  c) Why the data is not next to the program

  1. So you can upgrade without losing anything: the in-app
     update replaces the program in place, or you unzip the new
     version into a new folder, and your data is there either way.
  2. So the ZIP that gets shared contains no company data.
  3. So the tool keeps working if Windows blocks writes inside
     Program Files.

  d) First run only: if the data folder is empty, the tool looks for
  old data in %APPDATA%\Lan Monitoring (with a space) or next to the
  exe, copies it over by itself and writes a line in the log. The
  old folder is never modified.


==========================================================
 4) First run, from zero
==========================================================

  1. Install it the normal way: run LanMonitoring-<version>-setup.exe
     and press Next until it finishes (c2). If you would rather not
     install anything, unzip the whole ZIP into a fixed folder, for
     example C:\Lan Monitoring, and work from there (c2b). Do not
     run it from inside the ZIP: extract first, and keep
     LanMonitoring.exe next to the _internal folder.

  2. Start it: the Start Menu entry if you installed it, or
     double-click  LanMonitoring.exe  in the program folder.
     - The tool starts with no window at all.
     - A Lan Monitoring icon appears next to the clock (top right,
       possibly hidden under the ^ arrow).
     - The page opens by itself in your default browser on
       http://127.0.0.1:8080, but only after the server answers,
       so you never get a blank or an error page.
     - Already running? A second double-click does not start a
       second copy: it just opens the page of the running one.
     - If the browser cannot open for any reason, the tool keeps
       running and the tray icon -> Open Web still works.

  3. The first time only, if Windows asks:
     "Windows Defender Firewall has blocked some features"
     Tick  Private networks  and click  Allow access.
     If you cancel, the tool still runs, but only on the same
     machine: not from your phone or another PC.

  4. If no password exists yet, the tool asks you to set an
     "admin password":
     - At least 8 characters, letters, digits and symbols all work.
     - Type it twice and save.
     - This password protects everything: devices, settings, the
       bot token. It is never shown anywhere.
     - Set it while you are sitting at the machine, before you
       leave the tool running in the office.

  5. After you log in you will see the example device from
     seed.json (it is called "This machine") so you can see the
     tool working. Delete it with the delete button on its card and
     start adding your own devices.

  6. A session stays open for 7 days in the same browser. To close
     it yourself, click the exit button (the small power symbol at
     the end of the header).

  How to change the password later
  - From the login page: click "Forgot password?" -> "Send code" ->
    the code arrives on Telegram -> enter it -> type the new
    password twice. This works even if you remember the old one.
  - If Telegram is not configured at all: stop the tool, open
    %APPDATA%\LanMonitoring\settings.json in Notepad, delete the
    "auth" block (from its { to its }), save, and start the tool
    again. It will ask for a new password. Devices, log and lines
    are untouched.


==========================================================
 5) Adding a device: every field explained
==========================================================

From the sidebar: under Network, click "Add device".
To let the tool look for the devices itself, see section 6.

Fields:

  1. Name
     Anything that identifies the device for you: "Sales server",
     "Floor 2 printer", "Router 5G".
     The name is what appears on the card, in the incident log and
     in the Telegram message, so make it meaningful.
     Arabic names work fine and are never translated.

  2. Address
     An internal IP such as  192.168.10.25
     or an internal DNS name such as  erp.company.local
     or a full URL for the HTTP check such as
     http://intranet.local

  3. Check type: ping / TCP / HTTP (explained below).

  4. Port
     Optional for ping, required for TCP.
     For HTTP, only if the site runs on a port other than 80/443.

Check types, when to use each, and what a failure means:

  ping
    Asks the device "are you there?" at the network level.
    - Use it when the device answers ping.
    - A failure means: the device is off, the firewall blocks ICMP,
      or the device is on a different network you cannot reach.
    - Many company servers and printers block ICMP while running
      perfectly. Do not use ping for those.

  TCP
    Tries to open a connection to a specific port. This is the most
    accurate check for one service.
    - 443 HTTPS, 80 HTTP, 3389 Remote Desktop, 445 file sharing,
      1433 SQL Server, 22 SSH, 9100 network printer.
    - Use it when ping does not answer but the service does.
    - A failure means: the service is down, the firewall blocks that
      port, or the device is off.

  HTTP
    Requests the page and treats the device as up when the response
    is below 500.
    - Good for websites and internal dashboards.
    - A failure means the server returns 500 or more, or nothing at
      all.

Useful trick:
  If the check type is ping and you typed a port, then when ping
  fails the tool tries the port over TCP and counts the device as up
  if the port answers. The card then says "via TCP". One device can
  cover both.

After saving: the card appears immediately and the first check runs
in the next cycle (every 30 seconds by default).


==========================================================
 6) Discovering devices on the network
==========================================================

You do not have to type every device. The filter bar has a
"Discover devices" button.

Steps:

  1. Click "Discover devices".
  2. The network field fills itself with the network of the machine
     running the tool, for example:  192.168.1.0/24
     You can change it to any other network, even public ranges.
     Rejected: anything wider than /24 (such as /16), or an invalid
     address.
     Important: only scan networks you own or are allowed to scan.
  3. Click "Start discovery" and wait about 10 seconds.

Every live device appears on one line with:

  - Its address (IP).
  - Its name, if the network has reverse DNS (otherwise a dash).
  - Its MAC, from the ARP table of the machine running the tool.
  - Open ports, from these only: 80, 443, 445, 3389, 22, 9100.
  - A guessed type: printer (9100 open), router (address ends in 1
    or 254), server (22 or 80 or 443), workstation (445 or 3389).
  - A suggested check type: HTTP if a web port is open, TCP on the
    first open port, otherwise ping. You can change it per line.

Then:

  4. Tick the devices you want, or tick the box in the header row to
     select all.
  5. Click "Add selected": they are all added at once.
     A device that already exists shows "added" and is skipped.

What discovery finds and does not find:

  - It finds devices that answer on the local network (ARP plus port
    probes).
  - It does not find devices on another network behind a router.
  - It does not find devices whose firewall drops everything.
  - MAC and name are not guaranteed: the MAC comes from ARP, the
    name from DNS, and neither exists on every network.
  - No external tools are used. No nmap, no installation, only what
    is inside the exe.

Shortcut: you can open the discovery screen directly:
  http://127.0.0.1:8080/#discover
  http://127.0.0.1:8080/#discover=192.168.1.0/24


==========================================================
 7) Device states: up, down, slow
==========================================================

  Up:    the last check succeeded and the response time is below the
         slow threshold.
  Down:  the last check failed.
  Slow:  the check succeeded but the response time is above the slow
         threshold. The card is tinted amber and labelled "Slow".

The numbers that control this (from "Settings"):

  1. Check interval
     - Default 30 seconds, minimum 5, maximum 3600.
     - Many devices: use 60 so the network is not loaded.
     - Smaller interval means faster detection and more traffic.

  2. Slow threshold (milliseconds)
     - Default 300.
     - Anything slower than this counts as slow.
     - On a fast LAN 300 is fine. Over the internet or a distant
       server, raise it to 800 or 1000 so normal latency is not
       reported as slow.

  3. Uptime percentage
     - Counted from the moment you added the device: successful
       checks divided by total checks.
     - If you change the device address, the counter restarts,
       because that is effectively a new device.

On the card you also see "checked N seconds ago", and for a down
device "down since ..." with the time.

The red bar at the top: appears as soon as a device goes down, shows
how many are down, and disappears when all of them are back. You can
turn it off in the settings.

Refresh: the page updates itself every 5 seconds without a reload.
The clock in the header ticks every second; if it stops, the page
itself has a problem (see section 17).


==========================================================
 8) Internet lines (SNMP from a Sophos firewall)
==========================================================

This part assumes a Sophos firewall managing two or more internet
lines. If you do not have one, skip the whole section.

  a) Enable SNMP v2c on the firewall

     1. In Sophos: Administration -> Device access -> SNMP
        (on some builds it is under Configure -> System services ->
        SNMP).
     2. Enable SNMP v2c.
     3. Set a community string, a read-only password, for example
        public. Use something stronger if company policy requires.
     4. Allow the machine running the tool to read it.

  b) Point the tool at the firewall

     1. "Settings" -> section "Internet lines - SNMP from the
        firewall".
     2. Tick the enable box.
     3. Fill in:
        - Firewall address (IP).
        - Port: 161, the SNMP default.
        - Community: the same string as on the firewall.
        - Poll every N seconds: 30, for example.
     4. Click "Save settings".

  c) Add the lines

     1. Open the WAN tab.
     2. Click "Add line" under WAN in the sidebar.
     3. Click "Read firewall interfaces (SNMP)": every interface the
        firewall reports appears.
     4. Click the interface carrying the internet line, give it a
        name you recognise, and save.
     5. The field "Words from Sophos messages" links syslog messages
        to this line. It fills itself with the port name once you
        pick the interface (Port3, for example) and locks, so it
        cannot be typed in or cleared by hand. Change the port and
        it changes with it.
     6. The list shows physical ports only (any interface named
        Port1..PortN, such as Port3 or Port4.4). Anything else, such
        as host0, dfq, tunnels or the wireless interface, is left
        out. The same rule applies to the interface list in interface
        diagnostics. Each port shows its
        IP addresses (an alias address appears as an additional
        address on the same port). A small line under the list names
        the table on the firewall the addresses came from.
     7. There is no ping target field. The port gateway address is
        read from the firewall itself and shows on the card, and
        the tool does not ping it. To watch the router, add its
        address on the Devices page like any server: the
        "device is not answering" and "back" messages come
        from there.

  d) What ifIndex means

     It is the interface number inside the firewall, and the tool
     reads the counters from it. If you make large interface changes
     on the firewall (SD-WAN, for example), that number can change
     and the numbers stop. The fix is one click in "Interface
     diagnostics" (below).

  e) What each number on a line card means

     - Download: current download rate in Mbps, from the interface
       counter.
     - Upload: current upload rate in Mbps.
     - Errors: error percentage on the interface. Above the
       threshold you set, you get an alert. The raw counts (in and
       out) appear in the tooltip when you hover.
     - Router (local IP): the port gateway address as the firewall
       sees it, with its state from the Devices page when that
       address is added there. The tool does not ping this address
       from the lines side.
     - Last switch: the last change on that line, with its kind.
     - The "active" or "standby" badge: active is the line carrying
       traffic right now.
     - "Internet up / down / unknown": the real internet state from
       the firewall gateway messages, not from the interface state.
       The link can be up while the internet is down, and it shows
       here.

  f) Interface diagnostics (when the numbers do not move)

     1. WAN tab -> "Interface diagnostics", under the section in the
        sidebar.
     2. A table lists every interface: ifIndex, description, state,
        speed, download and upload counters, and which line it is
        bound to.
     3. If a line points to an ifIndex that no longer exists, a red
        warning names it. Pick the correct interface from the list
        and click "Bind the line here". The binding is saved and the
        counters restart for that line.
     4. Below the table: the syslog messages that actually arrived
        and which line each one was matched to. A count of zero
        means the firewall is not sending gateway/interface
        messages at all.

  g) Also on the WAN page

     - A line showing the last successful firewall read and how long
       ago it was.
     - "Check internet": runs the internet check immediately.
     - "Read now": reads the firewall counters immediately.
     - The line events table itself is not here: it lives in the Log
       tab, under WAN log (see the next section).

  h) Prepaid lines and exhausted credit

     The provider still answers ping, the firewall does not
     fail over, and the tool reports the line as up while you are
     actually offline. That is why the tool checks the internet
     itself over HTTP:
     - The check leaves from the machine running the tool, so it
       uses whichever line carries traffic now. A single line cannot
       be tested from here.
     - The default targets are well-known endpoints (Google,
       Microsoft) that return a fixed answer, so a provider portal
       page makes the check fail.
     - No alert on a single blip: a number of consecutive failures
       (default 3) and a minimum duration (default 60 seconds) are
       required.
     - The message is different: "Internet is down on the network
       (the link itself is up)" with the name of the line carrying
       traffic.
     - Failover is still manual on the firewall. The tool only
       alerts; it never changes firewall settings.


==========================================================
 9) Syslog messages from Sophos
==========================================================

Syslog is a protocol devices use to send their messages to another
machine. Here it serves one purpose: the firewall tells us the
moment a line drops, returns or fails over, without waiting for the
next counter read.

  a) Configure the firewall

     1. In Sophos: Administration -> Log settings -> Syslog.
     2. Enable sending.
     3. Set the IP of the machine running the tool.
     4. Port: 514 (default), or 5514 if the tool does not run as
        administrator, because 514 needs administrator rights on
        Windows.
     5. Choose UDP.

  b) Configure the tool

     1. "Settings" -> section "Syslog messages from Sophos".
     2. Enable.
     3. Set the same port as on the firewall (514 or 5514).
     4. Click "Save settings".

  c) Link messages to lines

     Each line's edit form has "Words from Sophos messages". Write
     the port name and the line name separated by a comma:
     Port2,WAN2
     The line whose word appears first in the message gets it.

  d) What the line events table shows

     It lives in the Log tab, under WAN log, with a Clear events
     button next to it that empties the table only (line settings and
     counters are untouched).

     - Line, event (down, back, switch).
     - Reason: internet cut (from Sophos) or link loss (the
       interface itself).
     - Exact time.
     - The original message details.

     Everything is stored in wan.json and survives a restart.


==========================================================
 10) Telegram alerts
==========================================================

  a) Create a bot

     1. Open Telegram and search for  @BotFather  (the official
        verified account).
     2. Send it:  /newbot
     3. Give it a name (anything, for example: Lan Monitoring).
     4. Give it a username ending in bot
        (for example: my_lanmonitoring_bot).
     5. It replies with a line like:
        8123456789:AAHxxxxxxxxxxxxxxxxxxxxxxxxxxxx
        That is the bot token. Copy it exactly.
     6. Open your new bot and press Start. This step is required,
        otherwise the bot cannot message you.

  b) Get the chat id

     - Easiest: send any message to  @userinfobot  and it replies
       with  Id: 123456789
     - Or: send a message to your own bot, then open in a browser
       https://api.telegram.org/bot<TOKEN>/getUpdates
       and look for  "chat":{"id":123456789,...}
     - For a group: add the bot to the group and use its chat id
       (it starts with -100).

  c) Enable alerts

     1. "Settings" -> section "Telegram alerts".
     2. Paste the token into the Bot token field.
     3. Put the number in the Chat ID field.
     4. Tick "Send a Telegram message when a device goes down or
        comes back".
     5. Click "Save settings".
     6. Click "Send a test message". If a message arrives, you are
        done. The test uses the saved settings, so save first.

  d) What triggers an alert and what does not

     Triggers:
     - A device goes down: name, address and down time.
     - A device comes back: back time and duration.
     - An internet line goes down or comes back.
     - Traffic moves from one line to another.
     - The internet is down while the link is up.
     - High errors on a line, if you set a threshold.

     Does not trigger:
     - A message on every check cycle.
     - One message per device when several fail in the same cycle:
       they are grouped into one message.
     - Anything while alerts are switched off.
     - Repeated switch alerts more than once every 5 minutes.

     A failed send (no internet, wrong token) never stops the tool,
     and the last send status is shown in the settings.

  e) The repeat and the daily digest (new in 1.6.4)

     1. "Alert me again while a device stays down" and the minutes
        under it: while a device stays down it gets the same alert
        again every 30 minutes by default, until it comes back.
        5 minutes is the shortest interval.
     2. "Daily digest on Telegram" and "Digest time" (08:00 by
        default): one message a day with the devices down right
        now, the incidents of the last 24 hours, the average
        response time and the state of every line.
     3. Both are saved with the rest of the settings, and the time
        is read from the clock, so a restart does not lose or
        repeat the digest.

To switch it off: turn the toggle off and save. The token stays
stored and is not used until you enable it again.


==========================================================
 11) Password reset with a Telegram code
==========================================================

The idea: the code goes to the Telegram chat you registered, which
only you control.

  Steps

  1. Open the login page.
  2. Under the "Log in" button, click "Forgot password?".
  3. Click "Send code".
  4. A 6-digit code arrives in the Telegram chat configured in the
     settings (same token and chat id as the alerts).
     - The code is valid for 10 minutes.
     - A "Send another code" button appears after one minute.
     - At most 3 codes per 15 minutes.
  5. Type the 6 digits and click "Verify".
     You have 5 attempts; every wrong one is logged.
  6. Type the new password twice (at least 8 characters) and click
     "Save password".

  Afterwards:
  - You are logged in immediately.
  - The old password no longer works.
  - Every browser that was logged in is signed out.
  - Devices, log and settings are untouched.

  If Telegram is not configured (no token or chat id):
  - The screen tells you sending is unavailable.
  - Manual route: stop the tool, open
    %APPDATA%\LanMonitoring\settings.json in Notepad, delete the
    "auth" block (from its { to its }), save, and start the tool
    again. It asks for a new password.

  Security note: whoever controls that Telegram chat can reset the
  password. Keep it on your own account.


==========================================================
 12) Appearance, language and card size
==========================================================

All three live in the dashboard header and work without opening the
settings:

  1. Theme (dark / light)
     Two buttons in the header: the moon for dark and the sun for
     light. Dark is the default and easier on a screen running 24
     hours. Light uses the same layout, only the colours change.

  2. Language (Arabic / English)
     Two buttons: "ع" for Arabic and "EN" for English. Arabic is the
     default and the direction flips automatically (right to left in
     Arabic, left to right in English). The device and line names
     you typed are never translated.

  3. Card size (small / medium / large)
     Three buttons in the header: S / M / L (ص / م / ك in Arabic),
     and the same control with full words in "Settings".
     - Small: 6 cards per row, shorter cards, more devices on screen.
     - Medium: 5 cards per row, the default.
     - Large: 3 cards per row, bigger text.
     The sparkline, the four card lines and the status bar scale with
     the card, and no row is ever cut at any size.

  What persists and where:
  - All three are saved in settings.json in the data folder and
    applied on the next start, from any browser. They belong to the
    server, not to the browser.

  RTL: with Arabic the menus, tables and cards flip direction, while
  numbers and addresses stay left-to-right and readable.

  Finding the chat id (new in 1.5.7)
     Settings -> Telegram has a "Fetch chats" button next to the Chat ID
     field. It asks Telegram which chats the bot has seen and lists them
     with their names and ids: groups and channels first, then private
     chats, and each row carries a small label so you do not pick your
     own DM by mistake. Press the chat you want and its id goes into the
     field, then press Save. Send one message in the group first (or
     /start in the private chat), otherwise Telegram has nothing to show
     yet. The field still takes a hand-typed id or an @channel name.

  If the update check fails (new in 1.5.6)
     The message now says why it failed (no DNS, TLS, refused, GitHub
     rate limit, timeout) instead of one generic line, and the update
     window has a button that opens the releases page in your browser
     so you can always download the ZIP by hand. The check retries
     once, tries without the Windows proxy if one is set, and falls
     back to the releases page and the releases feed if the API call
     fails. The last 200 lines of logs\lanmonitoring.log are shown on
     the diagnostics page under "Last lines of the log".

  Settings is now a list of nine sections (new in 1.5.6)
     The gear in the sidebar opens a list instead of one long page:
     Company branding, Appearance and language, Checks and alerts,
     Telegram, Internet lines (SNMP), Sophos syslog, Internet check,
     Start with Windows, Backup. Each row shows a small state on the
     right (on/off for the ones with a switch, the current value for
     the others), and clicking it opens just that section with a back
     button. Saving works the same as before.

  Buttons under the cards (new in 1.5.6)
     The devices tab keeps add device and discover devices in one row
     under the device cards, and the lines tab keeps add line, read
     now, check internet and diagnose interfaces under the line cards.
     The cards themselves are only cards now.

  Your company name and logo (new in 1.5.6)
     Dashboard -> Settings -> "Company branding".
     1. "Company name": what appears next to the app name in the
        header and on the sign-in page. Up to 40 characters. The
        default is Lan Monitoring.
     2. "Company logo": pick a PNG, JPG, WEBP or GIF from your own
        machine, up to 400 KB. The file is copied into
        %APPDATA%\LanMonitoring, not linked from where you picked
        it, so it survives a restart and an app update even if you
        move or delete the original.
     3. The header shows the logo at its own proportions with
        nothing drawn behind it. With no logo set, the small circle
        mark is used instead.
     4. "Restore the default logo" puts the logo that ships with
        the program back.
     5. Both travel inside a backup file, so importing a backup on
        another machine brings the logo and the name with it.

  The navigation column (new in 1.5.5)
     The four sections - Devices, Lines, Log and Settings - now sit
     in a column on the start edge of the page: on the right in
     Arabic, on the left in English, following the page direction.
     1. Every item carries its count badge, and the open section is
        marked with a bar on its edge.
     2. The small arrow at the top of the column collapses it to a
        slim rail of icons with the badges still readable; press it
        again to open it.
     3. The choice is saved with the rest of the appearance
        settings, so the column comes back the same after a reload
        or a restart.
     4. Collapsed, the content takes the full width and the cards
        reflow to fill it, so no card is cut at any card size.
     5. In a short window the column scrolls on its own instead of
        pushing the page.



==========================================================
 13) The tray icon (next to the clock)
==========================================================

It appears when you start LanMonitoring.exe. It has exactly
four items, in English:

  1. Open Web        -> opens the dashboard in the browser.
  2. Restart App -> stops and starts the tool again (use it
                        if something looks stuck). Nothing is
                        deleted, and no setting changes.
  3. Update          -> checks GitHub for a newer release.
     - A newer version: a small window says "Version X is
       available" and names the version you are on now, with two
       buttons: Yes and Cancel.
       Yes downloads the new version's setup file, checks its
       fingerprint and opens it. Follow the setup through and the
       tool comes back by itself; close it and nothing changes.
       Cancel closes the window and nothing is downloaded.
     - Already the newest: a notification says "You are on the
       latest version X".
     - No internet or GitHub is down: a notification says the
       check failed, and nothing else happens.
  4. Exit            -> stops everything: the app and the icon.

Why English: the tray menu is drawn with the Windows default font,
and Arabic there shows as boxes on many machines. So the menu is
fixed English, and theme, language and card size live in the
dashboard header, where Arabic renders correctly everywhere.

Double-clicking the icon opens the dashboard.
Anything that goes wrong with the icon is written to
%APPDATA%\LanMonitoring\logs\tray.log


==========================================================
 14) Running it: the service, or a portable copy
==========================================================

  Two ways to run it. Everything in this section applies to both
  unless it says otherwise:
  - The normal one is the setup plus the Windows service (c2 and
    c4): it starts with the machine, with nobody logged in.
  - The portable one is a folder you unzip and double-click (c2b):
    it runs while it is running, and it does not start with
    Windows by itself.

  a) Starting it by hand

     Open it from the Start Menu (installed copy), or double-click
     LanMonitoring.exe in the program folder (portable copy).
     - No window.
     - The tool runs in the background, the icon is next to the
       clock.
     - The page opens by itself in the default browser once the
       server answers.
     - If the browser cannot open, the tool keeps running: tray
       icon -> Open Web.

     A second double-click while it is running does not start
     another copy: it opens the page of the running one.

  b) Stopping

     - Tray icon: right-click -> Exit
     - Or from a command window:  LanMonitoring.exe --stop

  c) Starting with Windows

     The Windows service is what starts the tool with the machine.
     The setup registers it (c2) and it runs before anyone logs in,
     so monitoring is up from boot with no desktop session.
     1. Its state at any time, no administrator needed:
        LanMonitoring.exe --service-status
     2. Start, stop or restart it in services.msc (name
        "Lan Monitoring", service name LanMonitoring, Startup type
        Automatic), or from an administrator shell (c4).
     3. A portable copy does not start with Windows by itself. If
        you want that, install it with the setup: the service is the
        supported way, and a Startup shortcut would only start a
        second copy that the single instance guard closes.

  c2) The normal install: the setup and the service

     Run the installer: LanMonitoring-<version>-setup.exe
     1. Double-click and press Next until it finishes. The files go
        into %LOCALAPPDATA%\Programs\LanMonitoring for the current
        user. At the very end Windows asks once for administrator
        approval, because the setup registers the Windows service
        (c4) for you. If you refuse it, the program is installed and
        works as before, but it will not start with Windows.
     2. The last screen offers one choice, a desktop shortcut (not
        ticked). There is no start-with-Windows tick: the setup
        always registers the service, so the tool is monitoring from
        boot with nobody logged in, and the icon by the clock is only
        for opening the dashboard.
     3. "Lan Monitoring" appears in the Start Menu, with "Uninstall
        Lan Monitoring" next to it.
     4. The exe is not code-signed, so SmartScreen may say "Windows
        protected your PC" the first time. Press More info and then
        Run anyway. That is normal for an internal, unsigned tool.
     5. The in-app update works on the installed copy as usual.
     6. The setup also installs the watchdog task: every five minutes,
        as SYSTEM, it checks that the service is running and starts it
        again if it stopped without a shutdown or a deliberate stop,
        and it writes one line to the activity log when it does. A
        stop you asked for (services.msc, an uninstall) is left alone.
     7. To uninstall: Start Menu -> Uninstall Lan Monitoring. The
        program is removed and %APPDATA%\LanMonitoring stays exactly
        as it is, so a later reinstall finds your data.
     8. The uninstaller stops and removes the service and the
        watchdog task itself, before it deletes the files. Only the
        SYSTEM task from c3, if you registered it by hand, has to be
        removed first: that one needs an administrator shell and the
        uninstaller cannot remove it.

  c2b) The portable copy: no install

     The same release carries LanMonitoring-<version>-windows.zip and
     LanMonitoring-onefile-<version>.exe.
     1. Unzip the whole archive into a fixed folder (C:\Lan
        Monitoring) and double-click LanMonitoring.exe. Never run it
        from inside the ZIP, and keep the exe next to the _internal
        folder. The single-file exe is the same thing packed into one
        file: it unpacks itself into a temporary folder when it
        starts.
     2. Nothing is installed and no service is registered. It runs
        under the account that started it, it stops when you sign out
        or close it, and it does not start with Windows.
     3. It uses the same data folder, %APPDATA%\LanMonitoring, so a
        portable copy and an installed copy on the same machine see
        the same devices and settings.
     4. To update it, download the new archive and unzip it into a
        new folder (16e). The in-app update installs the setup.

  c3) Alternative: a scheduled task at boot, running as SYSTEM

     This is what keeps the tool monitoring while the machine is
     locked and nobody is logged in. It opens the same data folder,
     so there is never a second copy of the data.

     1. Open an administrator shell: Start, type cmd, right-click,
        Run as administrator.
     2. Run this once (change the path if you installed elsewhere):

        "C:\Users\<you>\AppData\Local\Programs\LanMonitoring\LanMonitoring.exe" --install-task

     3. The answer is {"ok": true, ...}, which means the task is
        registered. Its name is LanMonitoring; it starts at boot, runs
        as SYSTEM, and starts the app with --server --no-browser, so
        no page and no tray icon.
     4. Its state at any time, no administrator needed:

        LanMonitoring.exe --task-status

     5. To start it now instead of rebooting, from the same
        administrator shell:  schtasks /Run /TN LanMonitoring
     6. To remove it, from an administrator shell:

        LanMonitoring.exe --remove-task

     7. Worth knowing:
        - The data is written in your own %APPDATA%\LanMonitoring and
          the task is pointed at that same path.
        - The app listens on port 8080 on the local network, as before.
        - If the task is running and the app is also running from the
          tray, only one of them stays up (one copy only).

  c4) The Windows service (the recommended way to keep it running)

     A service is the same job as the boot task, but Windows owns it:
     it is listed in services.msc, it can be started, stopped and
     restarted from there, and Windows starts it again if it falls
     over. It runs in the background as LocalSystem with nobody
     logged in, opens the same %APPDATA%\LanMonitoring folder, and
     serves the same dashboard on port 8080.

     1. Open an administrator shell: Start, type cmd, right-click,
        Run as administrator.
     2. Only needed if you run the ZIP, or if you removed the
        service by hand: the setup does this for you. From an
        administrator shell, once (change the path if you installed
        elsewhere):

        "C:\Users\<you>\AppData\Local\Programs\LanMonitoring\LanMonitoring.exe" --install-service

     3. The answer is {"ok": true, ...}: the service is registered,
        started now, and set to start at every boot. If the scheduled
        task from c3 was registered, it is removed in the same step.
        Add --keep-task only if you really want to keep the task
        (only one of the two can run anyway).
     4. In services.msc it is "Lan Monitoring" (service name
        LanMonitoring), Startup type Automatic.
     5. Its state at any time, no administrator needed:

        LanMonitoring.exe --service-status

     6. Stop it, start it or restart it from services.msc, or from an
        administrator shell:

        sc stop LanMonitoring
        sc start LanMonitoring

        If the process dies on its own, Windows starts it again about
        five seconds later, up to three attempts in a row.
     7. To remove it, from an administrator shell:

        LanMonitoring.exe --remove-service

        The service is stopped and removed from the list. Your data
        folder stays exactly as it is.
     8. Worth knowing:
        - One copy only: the service, the tray copy and the scheduled
          task share one lock, so a second one exits quietly. With the
          service running you do not need the tray icon. If the tray
          copy is already running when the service starts, the service
          stops again instead of fighting it: close the tray copy, then
          start the service.
        - The service points at the exe you installed it from, so
          install it from the folder you are going to keep.
        - The data is still written in your own %APPDATA%\LanMonitoring,
          and the service is pointed at that same path.

  d) The same thing from the command line

     LanMonitoring.exe --enable-startup    same as the switch on
     LanMonitoring.exe --disable-startup   same as the switch off
     LanMonitoring.exe --install-task      the SYSTEM boot task (admin)
     LanMonitoring.exe --remove-task       remove the task (admin)
     LanMonitoring.exe --task-status       the task state as JSON
     LanMonitoring.exe --install-service    the Windows service (admin)
     LanMonitoring.exe --remove-service     stop and remove it (admin)
     LanMonitoring.exe --service-status     the service state as JSON

     The switch and these two commands use the same mechanism, so
     whichever way you change it, the other one shows the truth.

  e) Advanced: a quiet start

     LanMonitoring.exe --autostart
     starts the tool without opening the browser. It is meant for
     scripts and scheduled tasks. The normal start and the switch
     both open the page.

  f) Port

     Default 8080. If it is taken, start it from a command window:
       LanMonitoring.exe --port 8081
     then open http://127.0.0.1:8081

  g) Addresses

     The server listens on all interfaces (0.0.0.0):
       same machine:        http://127.0.0.1:8080
       phone or another PC: http://192.168.x.x:8080
       (192.168.x.x is the address of the machine running the tool)


==========================================================
 15) The log file: where and what it says
==========================================================

  Location:  %APPDATA%\LanMonitoring\logs\lanmonitoring.log
  The tray icon has its own file:  logs\tray.log

  What it records:
  - Every start and stop.
  - Every error in checks, SNMP, syslog and Telegram.
  - Every failed login and every reset code requested or used.
  - Any data migration from an older version.
  - Background thread state (supervisor lines).

  When the file passes 1 MB it rotates to lanmonitoring.log.1 and a
  new file starts, so it never fills the disk.

  How to read it:
  1. Open it in Notepad.
  2. Press Ctrl+End to jump to the newest line.
  3. Search for  ERROR  or  [warn] : that is where the problem is.

  First thing to open when something looks broken: the log.
  In the UI itself, the "Devices" tab shows a red bar "Checks
  stopped since ..." with a "Restart checks" button.

  The Log tab has two pages in the sidebar: Network logs (device
  incidents, internet line events and the hourly readings log) and Program
  log (the log lines with a Refresh log button). Interface diagnostics
  holds the interfaces and the syslog messages only.

  The log and the Activity tab are two different things: the log is
  for technical problems (check and connection errors), and the
  Activity tab is for what people did - every operation with its
  time, the address of the device that did it and the result, with
  a date and type filter and a CSV export.


==========================================================
 16) Backup, restore and upgrading
==========================================================

  a) Export a backup from inside the tool

     Dashboard -> Settings -> "Export backup".
     1. Choose what goes inside. Three separate switches:
        - "Include the Telegram bot token": off by default.
          Off means the file carries no bot token, no chat id and
          no alert switch, and the machine that imports keeps its
          own values.
        - "Include the Sophos / SNMP settings": off by default.
          Off means the file carries no community, address, port
          or poll interval, and the importing machine keeps its
          own.
        - "Password-protect the file": ON by default.
          On: type the password twice, 8 characters or more, and
          the whole file is encrypted with a key derived from it
          (PBKDF2-HMAC-SHA256, 600,000 rounds, then
          ChaCha20-Poly1305, authenticated, standard library only,
          nothing to install).
          Off: the file is plain JSON and the window warns you
          that anyone who opens it sees everything inside.
     2. Before the file is produced, one line tells you exactly
        what it contains and whether it is encrypted.
     3. The file downloads as
        LanMonitoring-backup-<date>-v<version>.json
        with -PLAIN at the end when it is not encrypted.
     4. It always carries the devices, the settings, the internet
        lines and the incident log, plus the dashboard password
        hash, so you sign in with the same password on the other
        machine.
     5. If it carries the token, the SNMP settings, or is not
        encrypted, the tool reminds you that it holds sensitive
        data: keep it with you and do not send it to anyone.

     No recovery: if you forget the backup password, the file
     cannot be opened by anyone. Write the password somewhere safe
     or export again with a password you will remember.

  a2) A backup on its own, every day or every week (new in 1.6.4)

     Settings -> "Backup & Restore" -> "Take a backup on its own on
     schedule".
     1. Tick the switch, then pick the folder: the "Pick..."
        button opens a folder browser inside the dashboard (the
        drives, the folders, Up, "Use this folder"), or type the
        path
        (D:\Backups\LanMonitoring). A folder that does not exist
        yet is created when you save.
     2. Pick the day, the hour, and how many copies to keep
        (8 by default).
     3. "Include the Telegram bot token and the SNMP settings" is
        off by default, so the file holds the devices, the
        settings and the incident log without those secrets.
     4. "Protect the automatic backup with a password" (new in
        1.7.3) is off by default. When it is on, type the password
        twice, 8 characters or more. It is saved in the settings
        file on this machine, the way the Telegram token is,
        because the run has to happen with nobody there, and it
        protects the file once it leaves the machine. There is no
        recovery: if you forget it, that file cannot be opened
        again. If a password is set and the encryption cannot
        run, the run fails and says why; it never writes an
        unencrypted file instead.
     5. The file name is the same as the manual export:
        LanMonitoring-<company>-backup-<date>-v<version>-PLAIN.json,
        or -ENC.json when a password is set.
     6. When the number of copies is exceeded, the oldest one it
        wrote itself is deleted. It never deletes a file it did
        not create, and if you change the folder it starts a fresh
        list instead of touching what is already there.
     7. "Take a backup now" writes one immediately, so you can see
        the folder works before you rely on the weekly run.

  b) Import a backup from inside the tool

     Dashboard -> Settings -> "Import backup".
     1. Choose the file. If it is protected, type its password.
     2. Click "Check the file". Nothing is written at this point.
        The tool decrypts it, checks the structure, the keys and
        the types, and shows a summary: how many devices, lines
        and incidents the file holds and how many you have now,
        what will be replaced, and what will be left alone (the
        Telegram and SNMP settings when they were not in the file,
        and your open sessions).
     3. Tick the confirmation box and click "Import".
     4. Before anything is written, a copy of your current data is
        saved in
        %APPDATA%\LanMonitoring\backups\before-import-<time>
     5. The window tells you to restart: tray icon -> Restart, or
        Exit and start it again. Until you restart, the tool does
        not write over the imported data.
     6. A file that is not a backup, is damaged, has the wrong
        password, or belongs to a newer version is refused with a
        clear message and nothing is changed.

  c) Backup by hand (still works)

     All your data is in one folder:  %APPDATA%\LanMonitoring
     1. Stop the tool (tray icon -> Exit).
     2. Press Win+R, type  %APPDATA%  and press Enter.
     3. Copy the whole  LanMonitoring  folder to a USB stick.

  d) Restore by hand

     1. Stop the tool.
     2. Copy the folder back into  %APPDATA%.
     3. Start the tool.

  e) Upgrading to a new version

     1. Unzip the new version into a new folder, for example
        C:\Lan Monitoring 1.5.5.
     2. Stop the old one (Exit from the tray icon).
     3. Start the new one with  LanMonitoring.exe .
     4. All your data appears as it was, because it lives in
        %APPDATA%, not in the program folder.
     5. If you installed with the setup you never do this by hand:
        the in-app update (16f) replaces the files in place and the
        service keeps running.
     6. Delete the old folder once you are sure everything works.

  f) Updating from inside the tool (new in 1.5.5)

     The last item of the navigation column shows the version you
     are running, and a badge with the new version number when a
     newer one exists.

     1. The tool asks GitHub for the latest release once at start,
        then at most once a day. With no internet, or when GitHub
        does not answer, nothing appears and nothing slows down:
        the automatic check is silent by design.
     2. Click the item to check right now. Up to date: one short
        message says so. A newer version: a window shows your
        version and the new one and waits for your answer.
     3. On "Update and restart" it downloads that release's setup
        file (LanMonitoring-<version>-setup.exe) and checks it
        against checksums.txt from the same release. A wrong
        checksum, a failed download or a missing file stops the
        update before anything is opened or touched.
     4. It then opens the setup, exactly like VLC's update does.
        The setup is what does the work: it stops the Windows
        service, replaces the program files in the same folder,
        registers and starts the service again. The tool does not
        swap its own files any more, and nothing is left running in
        the background.
        When the request comes from the service and you are signed
        in, the wizard opens on your own desktop. When nobody is
        signed in to Windows there is no screen to open it on, so
        the window gives you a "Download the setup" button instead:
        the file is the one that was just verified, it goes to your
        Downloads folder, and you open it with a double-click.
     5. If you close the setup wizard without finishing it,
        nothing is changed and the version you had keeps running.
        If you let it finish, the dashboard comes back on its own
        a few seconds later.
     6. Your data in %APPDATA%\LanMonitoring is not touched at
        any point, by the check, the download or the setup.
     7. The check needs no GitHub account and no token: the repo is
        public and the tool only reads the latest release.
     8. What it writes: what the update did goes to
        %APPDATA%\LanMonitoring\logs\update.log, the downloaded
        setup is in the temporary folder while it runs, and the
        last check result is kept in update.json in the data
        folder.

  g) Starting over

     Stop the tool, open %APPDATA%\LanMonitoring and delete
     hosts.json, incidents.json and wan.json (take a backup first),
     then start it again.

  h) Moving to another machine

     - The easy way: "Export backup" on the old machine, then
       "Import backup" on the new one.
     - Or by hand: copy the program folder (no installation, a USB
       stick works) and %APPDATA%\LanMonitoring into the same
       place on the new account.

  i) Two copies at once

     Two copies on the same machine cannot run together: the second
     finds the port taken and refuses to start. That is intended, so
     two processes never write the same files.


==========================================================
 17) Troubleshooting, one case at a time
==========================================================

  (1) A device shows down but it is alive

      Most likely the firewall blocks ping.
      Fix: edit the device and change the check type to TCP on the
      service port (443, 3389, 445), or to HTTP if it serves a page.

  (2) Ping is blocked on the device

      Normal on many servers, not a tool fault.
      Fix: use TCP instead of ping, or type a port with ping so the
      tool tries TCP on its own.

  (3) The page does not open at all, on the same machine

      1. Check the tray icon is next to the clock.
      2. If not, double-click LanMonitoring.exe again (a second
         start just opens the page of the running copy).
      3. Open %APPDATA%\LanMonitoring\logs\lanmonitoring.log and
         read the last two lines.
      4. Try the port manually: http://127.0.0.1:8080

  (4) The page does not open from a phone or another PC

      Cause: Windows Firewall.
      Fix: Windows Security -> Firewall & network protection ->
      Allow an app through firewall -> tick LanMonitoring on
      Private. Or
      tick Private networks in the prompt shown on the first run.

  (5) Port 8080 is already in use

      Message: "Lan Monitoring could not open port 8080".
      Fix: start it from a command window with another port:
        LanMonitoring.exe --port 8081
      then open http://127.0.0.1:8081, or stop whatever holds 8080.

  (6) Cards are stale and checks stopped

      1. Look for the red bar "Checks stopped since ..." and click
         "Restart checks".
      2. If there is no bar: tray icon -> Restart.
      3. Still nothing: open the log and read the last ERROR.

  (7) The WAN tab is empty or every number shows a dash

      1. Check SNMP is enabled in the settings and the firewall
         address and community are correct.
      2. Click "Interface diagnostics": if reads are failing, the
         line above says how many times in a row and why.
      3. Check the machine running the tool can see the firewall
         (ping the firewall address from cmd).
      4. If reads succeed but numbers show a dash, the last good
         read is older than 3 cycles; the card says "numbers are
         stale" instead of showing a misleading zero.

  (8) SNMP fails

      - SNMP v2c must be enabled, not v3.
      - The community must match exactly, case sensitive.
      - The firewall must allow the IP of the machine running the
        tool.
      - UDP 161 must be open between the two machines.

  (9) Syslog messages never arrive

      - The firewall must send to the same port configured in the
        tool.
      - Port 514 requires the tool to run as administrator; either
        do that or use 5514 on both sides.
      - At the bottom of "Interface diagnostics" there is a message
        counter: zero means nothing arrived at all (network or
        firewall issue).

  (10) Telegram sends nothing

      1. Make sure you pressed Start in the bot.
      2. Click "Send a test message" and read the error in the
         settings:
         - HTTP 401 -> wrong token.
         - HTTP 400 chat not found -> wrong chat id, or Start was
           never pressed.
      3. Without internet the alerts cannot work, but the tool
         itself keeps running.

  (11) The tool does not start at all

      - Make sure the whole ZIP was extracted: LanMonitoring.exe
        must sit next to the _internal folder.
      - If Windows says "Windows protected your PC" or the antivirus
        complains, that is normal for an unsigned exe: click More
        info -> Run anyway, or allow the folder in the antivirus.
      - Start it from a command window (LanMonitoring.exe --server)
        to see the message, and read
        %APPDATA%\LanMonitoring\logs\startup-error.log.

  (12) The tray icon is missing

      - Look under the ^ arrow next to the clock.
      - Open %APPDATA%\LanMonitoring\logs\tray.log and read the last
        line.
      - Run  LanMonitoring.exe --stop , then double-click the exe
        again.
      - The app still runs without the icon: open
        http://127.0.0.1:8080 and check. The tray icon is only the
        tray: the page and the checks do not depend on it.

  (13) Arabic shows as boxes or question marks

      - That happens when a file is opened by something that does not
        handle UTF-8.
      - The tool writes UTF-8 and the pages declare
        <meta charset="utf-8">, so it should not happen.
      - In Notepad: File -> Save as, set Encoding to UTF-8.
      - In the browser: press Ctrl+F5 to reload, and update the
        browser.

  (14) Discovery finds nothing

      - The tool must run on a machine inside the network you scan.
      - The network field must be your actual network
        (for example 192.168.1.0/24).
      - Many devices (firewalled Windows, printers, cameras) drop the
        probes and never appear; add them by hand.

  (15) Uptime restarts by itself

      - That happens when you change the device address or check
        type: the tool treats it as a new device and starts a new
        measurement. That is intended.


==========================================================
 18) Security notes
==========================================================

  1. The tool listens on all interfaces (0.0.0.0), so any machine on
     the same network can reach the login page. The password is what
     protects it, so choose a strong one.

  2. The password is stored as a PBKDF2-SHA256 hash with a random
     salt, never as text, never returned by any API response and
     never printed to the console.

  3. Five failed logins per minute from the same machine, then a
     one-minute block.

  4. The reset code is 6 random digits, stored hashed, valid for 10
     minutes, single use, with at most 5 wrong attempts.

  5. The Telegram token is stored in settings.json on your machine
     only. It is never shown in the page and never sent to anyone
     who opens the dashboard. If you suspect it leaked, use /revoke
     in @BotFather and create a new bot.

  6. The SNMP community is stored in settings.json too, and the page
     only learns whether one exists, not its value.

  7. There is no log of who opened the dashboard and when. If you
     need access control, keep it on a restricted machine or use a
     firewall.

  8. The tool pings and connects only to the addresses you typed.
     Nothing about your network leaves the machine, except Telegram
     alerts, which carry the device name, address and time.

  9. Discovery can scan any /24 you type, so only scan networks you
     are allowed to scan.

  10. Do not put the folder on an open network share: anyone who can
      read settings.json can read the token and the community.


==========================================================
 19) FAQ
==========================================================

  Q: Does the machine have to stay on 24/7?
  A: Yes. Checks run from that machine. If it is off, there are no
     checks and no alerts.

  Q: Can it run on Windows Server?
  A: Yes. Run the setup there: it registers the Windows service, so
     the tool starts with the machine and keeps monitoring with
     nobody logged in.

  Q: Is it heavy?
  A: No. Checks are small pings and connections. With hundreds of
     devices, use a 60-second interval instead of 30.

  Q: Does it run on Linux or macOS?
  A: The code does, but this ZIP ships a Windows exe. On Linux or
     macOS, run app.py with a normal Python 3.12 and the same folder
     layout (web/, seed.json, tray.ps1).

  Q: Can I monitor devices outside the company?
  A: Yes, if the address is reachable from the machine running the
     tool. Checks leave from your network, so a blocked address
     shows as down.

  Q: Where do I see the last outage of one device?
  A: The "Log" tab, with a device filter. Each card also shows the
     last outage and the total downtime in the last 24 hours.

  Q: How do I clear the incident log?
  A: "Log" tab -> "Clear log". It clears finished incidents only;
     open ones stay so the recovery alert and the duration keep
     working.

  Q: I reordered the cards, is it saved?
  A: Yes. Drag a card by the handle under it and drop it in place.
     The order is saved on the server and applies to every browser.
     "Default order" restores the order of addition.

  Q: Why do download and upload show a dash?
  A: The last successful firewall read is older than 3 cycles. The
     tool shows a dash instead of a misleading zero. See 8-f.

  Q: Where is the password stored?
  A: As a hash in settings.json, never as text. Nothing can show you
     the old password; if you lose it, use "Forgot password?".

  Q: Is there an auto-update?
  A: No. Download the new version, unzip it into a new folder and
     run it; your data stays in %APPDATA%\LanMonitoring.

  Q: Can I run more than one copy?
  A: Not on the same machine (the port conflicts). On different
     machines yes, each with its own data.

  Q: Does it scan the whole network by itself?
  A: No. It checks the devices you added. Discovery scans the
     network, and only when you press the button.

==========================================================
 Last resort
==========================================================
  1. Read the log: %APPDATA%\LanMonitoring\logs\lanmonitoring.log
  2. Read section 17 above: 15 cases with their fixes.
  3. Start it from a command window (LanMonitoring.exe --server)
     to see messages live.

==========================================================
