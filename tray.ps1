# Lan Monitoring - tray icon (Windows PowerShell, no extra packages).
# Starts the app hidden with pythonw.exe and gives you a right-click menu with
# exactly three items: Open Web / Restart / Exit. The menu is English only on
# purpose - the theme and language toggles live in the dashboard header.
# Everything is logged to logs\tray.log so a silent failure is never silent.

param([string]$ExePath = '', [switch]$OpenBrowser)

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

$script:Mutex = New-Object System.Threading.Mutex($false, 'Local\LanMonitoringTray')
if (-not $script:Mutex.WaitOne(0)) {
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

    # English only, three items, no theme/language entries.
    $menu = New-Object System.Windows.Forms.ContextMenuStrip
    $miOpen = $menu.Items.Add('Open Web')
    $miRestart = $menu.Items.Add('Restart')
    $miExit = $menu.Items.Add('Exit')

    $miOpen.add_Click({ Open-Dashboard })
    $miRestart.add_Click({
        Write-TrayLog 'restart requested from tray'
        Stop-App
        Start-Sleep -Milliseconds 900
        Start-App
    })
    $miExit.add_Click({
        Write-TrayLog 'exit requested from tray'
        Stop-App
        $notify.Visible = $false
        $notify.Dispose()
        [System.Windows.Forms.Application]::Exit()
    })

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
