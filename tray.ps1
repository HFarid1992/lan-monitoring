# Lan Monitoring - tray icon (Windows PowerShell, no extra packages).
# Starts the app hidden with pythonw.exe and gives you a right-click menu with
# exactly four items: Open Web / Restart Service / Update / Exit. The menu is
# English only on purpose - the theme and language toggles live in the
# dashboard header.
# Everything is logged to logs\tray.log so a silent failure is never silent.

param([string]$ExePath = '', [switch]$OpenBrowser, [switch]$SelfTest)

$ErrorActionPreference = 'Continue'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

$Base = Split-Path -Parent $MyInvocation.MyCommand.Path
$Pyw = Join-Path $Base 'python\pythonw.exe'
$App = Join-Path $Base 'app.py'
$Frozen = [bool]$ExePath
$Ico = Join-Path $Base 'lanmonitoring.ico'
$DataRoot = if ($env:LANMONITORING_DATA_DIR) { $env:LANMONITORING_DATA_DIR } else { Join-Path $env:APPDATA 'LanMonitoring' }
$LogDir = Join-Path $DataRoot 'logs'
$LogFile = Join-Path $LogDir 'tray.log'
$Url = 'http://127.0.0.1:8080'
$script:AppProc = $null
$script:Notify = $null

function Write-TrayLog($Text) {
    try {
        if (-not (Test-Path $LogDir)) { New-Item -ItemType Directory -Path $LogDir -Force | Out-Null }
        $line = ('{0} {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Text)
        Add-Content -Path $LogFile -Value $line -Encoding UTF8
    } catch { }
}

function Test-AppUp {
    try {
        $client = New-Object Net.Sockets.TcpClient
        $iar = $client.BeginConnect('127.0.0.1', 8080, $null, $null)
        $ok = $iar.AsyncWaitHandle.WaitOne(700)
        if ($ok) { $client.EndConnect($iar) }
        $client.Close()
        return $ok
    } catch {
        return $false
    }
}

function Start-App {
    if (Test-AppUp) {
        Write-TrayLog 'app already answering on 8080 - not starting a second copy'
        return
    }
    if ($Frozen) {
        if (-not (Test-Path $ExePath)) { Write-TrayLog "missing: $ExePath"; return }
    } else {
        if (-not (Test-Path $Pyw)) { Write-TrayLog "missing: $Pyw"; return }
        if (-not (Test-Path $App)) { Write-TrayLog "missing: $App"; return }
    }
    try {
        if ($Frozen) {
            $env:PYINSTALLER_RESET_ENVIRONMENT = '1'
            $script:AppProc = Start-Process -FilePath $ExePath -ArgumentList @('--server', '--no-browser') -WindowStyle Hidden -PassThru
        } else {
            $script:AppProc = Start-Process -FilePath $Pyw -ArgumentList @($App, '--no-browser') -WorkingDirectory $Base -WindowStyle Hidden -PassThru
        }
        Write-TrayLog ("started app, pid " + $script:AppProc.Id)
    } catch {
        Write-TrayLog ("failed to start app: " + $_.Exception.Message)
    }
}

function Stop-App {
    try {
        if ($script:AppProc -and -not $script:AppProc.HasExited) {
            if ($Frozen) { & taskkill.exe /T /F /PID $script:AppProc.Id 2>&1 | Out-Null }
            else { Stop-Process -Id $script:AppProc.Id -Force -ErrorAction SilentlyContinue }
            Write-TrayLog ("stopped app, pid " + $script:AppProc.Id)
        }
    } catch { }
    if ($Frozen) {
        try {
            Get-CimInstance Win32_Process -Filter "Name='LanMonitoring.exe'" -ErrorAction SilentlyContinue |
                Where-Object { $_.CommandLine -and $_.CommandLine -like '*--server*' } |
                ForEach-Object { & taskkill.exe /T /F /PID $_.ProcessId 2>&1 | Out-Null; Write-TrayLog ("stopped stray exe, pid " + $_.ProcessId) }
        } catch { }
    }
    try {
        Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" -ErrorAction SilentlyContinue |
            Where-Object { $_.CommandLine -and $_.CommandLine -like ('*' + $App + '*') } |
            ForEach-Object {
                Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
                Write-TrayLog ("stopped stray pythonw, pid " + $_.ProcessId)
            }
    } catch { }
    $script:AppProc = $null
}

function Open-Dashboard {
    Start-App
    Start-Sleep -Milliseconds 400
    try { Start-Process $Url } catch { Write-TrayLog ('cannot open browser: ' + $_.Exception.Message) }
}

function Restart-Service {
    Write-TrayLog 'restart requested from tray'
    Stop-App
    Start-Sleep -Milliseconds 900
    Start-App
}

function Show-TrayMessage([string]$Title, [string]$Text, [string]$Kind = 'Info') {
    # Balloon tip only - never a modal window for a result the user did not ask for.
    try {
        $icon = [System.Windows.Forms.ToolTipIcon]::Info
        if ($Kind -eq 'Warning') { $icon = [System.Windows.Forms.ToolTipIcon]::Warning }
        elseif ($Kind -eq 'Error') { $icon = [System.Windows.Forms.ToolTipIcon]::Error }
        if ($script:Notify) { $script:Notify.ShowBalloonTip(8000, $Title, $Text, $icon) }
        Write-TrayLog ("message [$Kind] $Title - $Text")
    } catch { Write-TrayLog ('could not show a message: ' + $_.Exception.Message) }
}

function Invoke-AppCli([string]$Command, [string]$ReportPath) {
    # Runs the app with a tray command (--update-check / --update-apply) and waits.
    # The result comes back as the JSON report file, because the packaged exe has
    # no console to print to.
    if (Test-Path $ReportPath) { Remove-Item -Path $ReportPath -Force -ErrorAction SilentlyContinue }
    $cliArgs = @($Command, '--report', $ReportPath)
    try {
        if ($Frozen) {
            $env:PYINSTALLER_RESET_ENVIRONMENT = '1'
            $proc = Start-Process -FilePath $ExePath -ArgumentList $cliArgs -WindowStyle Hidden -PassThru
        } else {
            $proc = Start-Process -FilePath $Pyw -ArgumentList (@($App) + $cliArgs) -WorkingDirectory $Base -WindowStyle Hidden -PassThru
        }
    } catch {
        Write-TrayLog ('could not start ' + $Command + ': ' + $_.Exception.Message)
        return $null
    }
    if (-not $proc.WaitForExit(180000)) {
        Write-TrayLog ($Command + ' did not finish in 180s')
        try { Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue } catch { }
        return $null
    }
    Write-TrayLog ($Command + ' exited with code ' + $proc.ExitCode)
    if (Test-Path $ReportPath) {
        try {
            return (Get-Content -Path $ReportPath -Raw -Encoding UTF8 | ConvertFrom-Json)
        } catch {
            Write-TrayLog ('could not read the update report: ' + $_.Exception.Message)
        }
    }
    return $null
}

function Get-UpdateDecision($Info) {
    # One place for the rule: what the Update item does with a check result.
    #   error   -> tell the user the check failed
    #   latest  -> "You are on the latest version X"
    #   confirm -> ask Yes/Cancel before downloading anything
    if ($null -eq $Info) { return 'error' }
    if (-not $Info.ok) { return 'error' }
    if ($Info.has_update) { return 'confirm' }
    return 'latest'
}

function New-UpdatePromptForm([string]$Current, [string]$Latest) {
    $form = New-Object System.Windows.Forms.Form
    $form.Text = 'Lan Monitoring update'
    $form.FormBorderStyle = 'FixedDialog'
    $form.StartPosition = 'CenterScreen'
    $form.MinimizeBox = $false
    $form.MaximizeBox = $false
    $form.ShowInTaskbar = $false
    $form.TopMost = $true
    $form.ClientSize = New-Object System.Drawing.Size(430, 172)
    $form.Font = New-Object System.Drawing.Font('Segoe UI', 9)

    $head = New-Object System.Windows.Forms.Label
    $head.Text = ('Version ' + $Latest + ' is available')
    $head.Font = New-Object System.Drawing.Font('Segoe UI', 11, [System.Drawing.FontStyle]::Bold)
    $head.AutoSize = $false
    $head.SetBounds(16, 14, 398, 24)

    $body = New-Object System.Windows.Forms.Label
    $body.Text = ('You are on version ' + $Current + '. Install ' + $Latest + ' now?' + [char]10 + [char]10 + 'The app restarts itself when the update is done.')
    $body.AutoSize = $false
    $body.SetBounds(16, 46, 398, 56)

    $yes = New-Object System.Windows.Forms.Button
    $yes.Text = 'Yes'
    $yes.SetBounds(236, 124, 84, 30)
    $yes.DialogResult = [System.Windows.Forms.DialogResult]::OK

    $cancel = New-Object System.Windows.Forms.Button
    $cancel.Text = 'Cancel'
    $cancel.SetBounds(328, 124, 84, 30)
    $cancel.DialogResult = [System.Windows.Forms.DialogResult]::Cancel

    $form.Controls.AddRange(@($head, $body, $yes, $cancel))
    $form.AcceptButton = $yes
    $form.CancelButton = $cancel
    return $form
}

function Confirm-Update([string]$Current, [string]$Latest) {
    $form = New-UpdatePromptForm $Current $Latest
    $answer = $form.ShowDialog()
    $form.Dispose()
    return ($answer -eq [System.Windows.Forms.DialogResult]::OK)
}

function Invoke-UpdateFlow {
    Write-TrayLog 'update requested from tray'
    $report = Join-Path $env:TEMP ('lanmon-update-' + $PID + '.json')
    $info = Invoke-AppCli '--update-check' $report
    $decision = Get-UpdateDecision $info

    if ($decision -eq 'error') {
        $why = 'Could not check for updates.'
        if ($info -and $info.error) { $why = [string]$info.error }
        Show-TrayMessage 'Update check failed' $why 'Warning'
        return
    }
    if ($decision -eq 'latest') {
        Show-TrayMessage 'Lan Monitoring' ('You are on the latest version ' + $info.current + '.') 'Info'
        return
    }

    $latest = [string]$info.latest
    $current = [string]$info.current
    if (-not (Confirm-Update $current $latest)) {
        Write-TrayLog ('update to ' + $latest + ' cancelled by the user')
        return
    }

    # The new files cannot be copied while the old exe is running.
    Stop-App
    Start-Sleep -Milliseconds 600
    $result = Invoke-AppCli '--update-apply' $report
    if ($result -and $result.ok -and $result.swapped) {
        Write-TrayLog ('version ' + $latest + ' installed, the swap helper restarts the app')
        Show-TrayMessage 'Lan Monitoring' ('Version ' + $latest + ' is installed. The app is restarting.') 'Info'
        for ($i = 0; $i -lt 60; $i++) {
            if (Test-AppUp) { Write-TrayLog 'app is back up after the update'; return }
            Start-Sleep -Milliseconds 500
        }
        Write-TrayLog 'app did not answer within 30s after the update - restarting it'
        Start-App
        return
    }
    if ($result -and $result.ok) {
        # Downloaded and verified, but the file swap only works in the packaged exe.
        $note = 'The update was downloaded and verified, but installing it needs the packaged app.'
        if ($result.note) { $note = [string]$result.note }
        Write-TrayLog 'update verified but not swapped'
        Show-TrayMessage 'Lan Monitoring' $note 'Info'
        Start-App
        return
    }
    $why = 'The update failed. Nothing was changed.'
    if ($result -and $result.error) { $why = [string]$result.error }
    Write-TrayLog ('update failed: ' + $why)
    Show-TrayMessage 'Update failed' $why 'Error'
    Start-App
}

function Exit-Tray {
    Write-TrayLog 'exit requested from tray'
    Stop-App
    if ($script:Notify) {
        $script:Notify.Visible = $false
        $script:Notify.Dispose()
    }
    try { $script:Mutex.ReleaseMutex() } catch { }
    [System.Windows.Forms.Application]::Exit()
}

function New-TrayMenu {
    # English only, four items, in this order. No theme/language entries.
    $menu = New-Object System.Windows.Forms.ContextMenuStrip
    $miOpen = $menu.Items.Add('Open Web')
    $miOpen.add_Click({ Open-Dashboard })
    $miRestart = $menu.Items.Add('Restart Service')
    $miRestart.add_Click({ Restart-Service })
    $miUpdate = $menu.Items.Add('Update')
    $miUpdate.add_Click({ Invoke-UpdateFlow })
    $miExit = $menu.Items.Add('Exit')
    $miExit.add_Click({ Exit-Tray })
    return $menu
}

if ($SelfTest) {
    # Build the real menu and the real dialog objects without showing them, and
    # check the update decision rule. Runs on the Windows build runner.
    $problems = New-Object System.Collections.ArrayList
    $menu = New-TrayMenu
    $want = @('Open Web', 'Restart Service', 'Update', 'Exit')
    $labels = @($menu.Items | ForEach-Object { $_.Text })
    if ($labels.Count -ne $want.Count) {
        [void]$problems.Add('menu has ' + $labels.Count + ' items, expected ' + $want.Count)
    }
    for ($i = 0; $i -lt $want.Count; $i++) {
        $got = if ($i -lt $labels.Count) { $labels[$i] } else { '(missing)' }
        if ($got -ne $want[$i]) {
            [void]$problems.Add('item ' + $i + " is '" + $got + "', expected '" + $want[$i] + "'")
        }
    }
    foreach ($item in $menu.Items) {
        if ($item.Text -match '[^\x20-\x7E]') {
            [void]$problems.Add("item '" + $item.Text + "' is not plain English text")
        }
        if (-not $item.Enabled) {
            [void]$problems.Add("item '" + $item.Text + "' is disabled")
        }
    }
    $cases = @(
        @{ name = 'newer release'; info = [pscustomobject]@{ ok = $true; current = '1.5.9'; latest = '1.6.0'; has_update = $true }; want = 'confirm' },
        @{ name = 'already newest'; info = [pscustomobject]@{ ok = $true; current = '1.6.0'; latest = '1.6.0'; has_update = $false }; want = 'latest' },
        @{ name = 'check failed'; info = [pscustomobject]@{ ok = $false; current = '1.6.0'; latest = ''; has_update = $false }; want = 'error' },
        @{ name = 'no report'; info = $null; want = 'error' }
    )
    foreach ($case in $cases) {
        $got = Get-UpdateDecision $case.info
        if ($got -ne $case.want) {
            [void]$problems.Add('update decision for ' + $case.name + " was '" + $got + "', expected '" + $case.want + "'")
        }
    }
    try {
        $prompt = New-UpdatePromptForm '1.5.9' '1.6.0'
        $buttons = @($prompt.Controls | Where-Object { $_ -is [System.Windows.Forms.Button] } | ForEach-Object { $_.Text })
        if (-not ($buttons -contains 'Yes')) { [void]$problems.Add('the update prompt has no Yes button') }
        if (-not ($buttons -contains 'Cancel')) { [void]$problems.Add('the update prompt has no Cancel button') }
        $texts = (@($prompt.Controls | ForEach-Object { $_.Text }) -join ' | ')
        if ($texts -notmatch '1\.6\.0') { [void]$problems.Add('the update prompt does not name the new version') }
        $prompt.Dispose()
    } catch {
        [void]$problems.Add('could not build the update prompt: ' + $_.Exception.Message)
    }
    try {
        $probe = New-Object System.Windows.Forms.NotifyIcon
        if (Test-Path $Ico) { $probe.Icon = New-Object System.Drawing.Icon($Ico) }
        else { $probe.Icon = [System.Drawing.SystemIcons]::Application }
        $probe.Visible = $false
        $probe.Dispose()
    } catch {
        [void]$problems.Add('could not create the tray icon: ' + $_.Exception.Message)
    }
    $menu.Dispose()
    if ($problems.Count -eq 0) {
        Write-Output 'TRAY SELFTEST OK: menu = Open Web / Restart Service / Update / Exit, all English and enabled; update decision confirm/latest/error correct; Yes/Cancel prompt names the version; tray icon created.'
        exit 0
    }
    foreach ($problem in $problems) { Write-Output ('TRAY SELFTEST FAIL: ' + $problem) }
    exit 1
}

$script:Mutex = New-Object System.Threading.Mutex($false, 'Local\LanMonitoringTray')
# WaitOne بيرمي AbandonedMutexException لو الترايّ اللي كان ماسك المفاتيح سابها من غير
# ما يفضّها (Exit من القائمة، أو أداة قتلته). معناها إن مفيش ترايّ شغال فعلًا، فبناخد
# المفاتيح ونكمّل. من غير كده الترايّ الجديد كان بيقفل في هدوء ومفيش سيرفر بيقوم.
$script:HaveLock = $false
try { $script:HaveLock = $script:Mutex.WaitOne(0) }
catch [System.Threading.AbandonedMutexException] { $script:HaveLock = $true }
if (-not $script:HaveLock) {
    # another tray is already running: a manual second start just opens the page of the running app
    if ($OpenBrowser) {
        for ($i = 0; $i -lt 120; $i++) { if (Test-AppUp) { break }; Start-Sleep -Milliseconds 500 }
        if (Test-AppUp) {
            Write-TrayLog 'second start: app already running, opening browser'
            try { Start-Process $Url } catch { Write-TrayLog ('cannot open browser: ' + $_.Exception.Message) }
        }
    }
    exit 0
}

try {
    Write-TrayLog 'tray starting'

    $notify = New-Object System.Windows.Forms.NotifyIcon
    if (Test-Path $Ico) {
        try { $notify.Icon = New-Object System.Drawing.Icon($Ico) } catch { $notify.Icon = [System.Drawing.SystemIcons]::Application }
    } else {
        $notify.Icon = [System.Drawing.SystemIcons]::Application
    }
    $notify.Text = 'Lan Monitoring - network monitor'
    $script:Notify = $notify

    $menu = New-TrayMenu
    $notify.ContextMenuStrip = $menu
    $notify.add_DoubleClick({ Open-Dashboard })
    $notify.Visible = $true

    Start-App

    if ($OpenBrowser) {
        # open the page only once the server really answers; never a blank or error page
        $script:OpenDeadline = (Get-Date).AddSeconds(90)
        $script:OpenTimer = New-Object System.Windows.Forms.Timer
        $script:OpenTimer.Interval = 500
        $script:OpenTimer.add_Tick({
            if (Test-AppUp) {
                $script:OpenTimer.Stop()
                Write-TrayLog 'server answered, opening browser'
                try { Start-Process $Url; Write-TrayLog 'browser open requested' }
                catch { Write-TrayLog ('cannot open browser (tray Open Web still works): ' + $_.Exception.Message) }
            } elseif ((Get-Date) -gt $script:OpenDeadline) {
                $script:OpenTimer.Stop()
                Write-TrayLog 'server did not answer in 90s, browser not opened'
            }
        })
        $script:OpenTimer.Start()
    }
    [System.Windows.Forms.Application]::Run()
    Write-TrayLog 'tray stopped'
} catch {
    Write-TrayLog ('tray crashed: ' + $_.Exception.Message + ' | ' + $_.ScriptStackTrace)
    try {
        Add-Type -AssemblyName System.Windows.Forms
        [System.Windows.Forms.MessageBox]::Show("Lan Monitoring tray didn't start:`n" + $_.Exception.Message + "`n`nSee logs\tray.log", 'Lan Monitoring', 'OK', 'Error') | Out-Null
    } catch { }
}
