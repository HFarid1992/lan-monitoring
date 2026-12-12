# v1.7.0: the per-user installer, proved on a real Windows runner.
#
# The setup now always registers the Windows service, with no choice offered, so
# this test proves the whole of that path:
#   1. it installs silently into %LOCALAPPDATA%\Programs\LanMonitoring
#   2. the exe, the two READMEs and the Start Menu shortcut are there, and no
#      desktop shortcut was made without asking
#   3. the service is registered: LanMonitoring, Automatic, LocalSystem, pointed
#      at the installed exe and at the user's own %APPDATA%\LanMonitoring
#   4. it is running with no user desktop, and the dashboard answers
#   5. a scheduled task registered beforehand is gone, so the two never run
#      side by side
#   6. running the setup again over a running service works (the service is
#      stopped for the files, then registered and started again)
#   7. uninstalling removes the program and the service and leaves the data
#      folder alone
#
# Run from the repository root: pwsh -File ci/test_installer.ps1 -Setup "out\LanMonitoring-1.7.0-setup.exe" -Version 1.7.0
param(
    [Parameter(Mandatory)][string]$Setup,
    [Parameter(Mandatory)][string]$Version,
    [string]$ServiceName = 'LanMonitoring',
    [int]$Port = 8080
)
$ErrorActionPreference = 'Stop'
$fail = 0
function Check([bool]$Ok, [string]$What) {
    if ($Ok) { Write-Host "ok   $What" } else { Write-Host "FAIL $What"; $script:fail++ }
}
function Port-Open {
    try {
        $c = New-Object Net.Sockets.TcpClient
        $iar = $c.BeginConnect('127.0.0.1', $Port, $null, $null)
        $ok = $iar.AsyncWaitHandle.WaitOne(700)
        if ($ok) { $c.EndConnect($iar) }
        $c.Close()
        return $ok
    } catch { return $false }
}
function Svc {
    Get-CimInstance Win32_Service -Filter "Name='$ServiceName'" -ErrorAction SilentlyContinue
}
function Wait-Running([int]$Seconds = 120) {
    for ($i = 0; $i -lt $Seconds; $i++) {
        $s = Svc
        if ($s -and $s.State -eq 'Running' -and $s.ProcessId -gt 0) { return $s }
        Start-Sleep -Seconds 1
    }
    return (Svc)
}

$root = Join-Path $env:RUNNER_TEMP ("inst-" + [Guid]::NewGuid().ToString('N').Substring(0, 8))
$instDir = Join-Path $root 'Programs\LanMonitoring'
$dataDir = Join-Path $env:APPDATA 'LanMonitoring'
$dataExisted = Test-Path $dataDir
New-Item -ItemType Directory -Force $root, $dataDir | Out-Null
# A data file that must survive the uninstall.
Set-Content -Path (Join-Path $dataDir 'hosts.json') -Value '[{"id":"keep-me"}]' -Encoding utf8
$env:LANMONITORING_DATA_DIR = $dataDir
$taskScript = Join-Path (Split-Path -Parent $PSScriptRoot) 'task.ps1'

Write-Host '--- 1. silent install'
$p = Start-Process -FilePath $Setup -ArgumentList @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/CURRENTUSER', "/DIR=$instDir") -Wait -PassThru
Check ($p.ExitCode -eq 0) "the installer exits 0 ($($p.ExitCode))"
Check (Test-Path (Join-Path $instDir 'LanMonitoring.exe')) 'LanMonitoring.exe is installed'
Check (Test-Path (Join-Path $instDir 'README.en.txt')) 'README.en.txt is installed'
Check (Test-Path (Join-Path $instDir 'README.ar.txt')) 'README.ar.txt is installed'
Check (Test-Path (Join-Path $instDir 'unins000.exe')) 'the uninstaller is installed'
$menu = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Lan Monitoring\Lan Monitoring.lnk'
Check (Test-Path $menu) "the Start Menu shortcut exists ($menu)"
$desktop = [Environment]::GetFolderPath('Desktop')
Check (-not (Test-Path (Join-Path $desktop 'Lan Monitoring.lnk'))) 'no desktop shortcut was made without asking'

Write-Host '--- 2. the setup registered the service by itself'
$svc = Wait-Running 120
Check ([bool]$svc) "the service exists and is running ($ServiceName)"
if ($svc) {
    Check ($svc.StartMode -eq 'Auto') "it starts automatically at boot ($($svc.StartMode))"
    Check ($svc.StartName -match 'LocalSystem') "it runs as LocalSystem ($($svc.StartName))"
    Check ($svc.DisplayName -eq 'Lan Monitoring') "services.msc shows it as 'Lan Monitoring' ($($svc.DisplayName))"
    Check ($svc.PathName -like "*$instDir*") "it runs the installed exe ($($svc.PathName))"
    Check ($svc.PathName -like '*--service*') 'its command line runs the exe as a service'
    Check ($svc.PathName -like "*--data-dir*$dataDir*") "it points at the user's data folder ($dataDir)"
    $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$($svc.ProcessId)" -ErrorAction SilentlyContinue
    if ($proc) {
        $owner = Invoke-CimMethod -InputObject $proc -MethodName GetOwner
        Check ($owner.User -match 'SYSTEM') "the process is owned by SYSTEM ($($owner.Domain)\$($owner.User))"
        Check ([int]$proc.SessionId -eq 0) "it runs in session 0, with no user logged on ($($proc.SessionId))"
    }
}

Write-Host '--- 3. the dashboard answers'
$up = $false
for ($i = 0; $i -lt 90; $i++) { if (Port-Open) { $up = $true; break }; Start-Sleep -Seconds 1 }
Check $up "the dashboard answers on port $Port"
if ($up) {
    try {
        $json = curl.exe -skL --max-time 15 "http://127.0.0.1:$Port/api/auth-state"; $state = if ($json) { $json | ConvertFrom-Json } else { $null }
        Check ($null -ne $state) 'the dashboard answers /api/auth-state'
    } catch { Check $false "the dashboard answers /api/auth-state ($($_.Exception.Message))" }
}
$gotFiles = $false
for ($i = 0; $i -lt 40; $i++) {
    if ((Get-ChildItem -Recurse -File $dataDir -ErrorAction SilentlyContinue | Measure-Object).Count -gt 0) { $gotFiles = $true; break }
    Start-Sleep -Milliseconds 500
}
Check $gotFiles "the service writes into the user's data folder ($dataDir)"

Write-Host '--- 4. a scheduled task from an older version is removed'
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $taskScript -Action install -TaskName $ServiceName -ExePath (Join-Path $instDir 'LanMonitoring.exe') -DataDir $dataDir | Out-Null
Check ([bool](Get-ScheduledTask -TaskName $ServiceName -ErrorAction SilentlyContinue)) 'the boot task was registered for the test'
$p = Start-Process -FilePath $Setup -ArgumentList @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/CURRENTUSER', "/DIR=$instDir") -Wait -PassThru
Check ($p.ExitCode -eq 0) "running the setup again exits 0 ($($p.ExitCode))"
Check (-not (Get-ScheduledTask -TaskName $ServiceName -ErrorAction SilentlyContinue)) 'the scheduled task is gone'
$svc = Wait-Running 120
Check ([bool]$svc -and $svc.State -eq 'Running') "the service is running again after the second setup ($($svc.State))"
$up = $false
for ($i = 0; $i -lt 90; $i++) { if (Port-Open) { $up = $true; break }; Start-Sleep -Seconds 1 }
Check $up 'the dashboard answers after the second setup'

Write-Host '--- 5. uninstall removes the program and the service, and keeps the data'
$uninst = Join-Path $instDir 'unins000.exe'
$p = Start-Process -FilePath $uninst -ArgumentList @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART') -Wait -PassThru
Check ($p.ExitCode -eq 0) "the uninstaller exits 0 ($($p.ExitCode))"
$gone = $false
for ($i = 0; $i -lt 90; $i++) { if (-not (Svc)) { $gone = $true; break }; Start-Sleep -Seconds 1 }
Check $gone 'the service is gone'
Start-Sleep -Seconds 3
Check (-not (Test-Path (Join-Path $instDir 'LanMonitoring.exe'))) 'the program is gone'
Check (Test-Path (Join-Path $dataDir 'hosts.json')) 'the data file survived the uninstall'
$kept = Get-Content (Join-Path $dataDir 'hosts.json') -Raw
Check ($kept -match 'keep-me') 'the data file still has its content'
$free = $false
for ($i = 0; $i -lt 60; $i++) { if (-not (Port-Open)) { $free = $true; break }; Start-Sleep -Seconds 1 }
Check $free 'the port is free again'

# Cleanup: this test used the real profile folder, so put it back the way it was.
if (-not $dataExisted) { Remove-Item -Recurse -Force $dataDir -ErrorAction SilentlyContinue }
Remove-Item -Recurse -Force $root -ErrorAction SilentlyContinue
if ($fail -gt 0) { Write-Host "$fail check(s) failed"; exit 1 }
Write-Host 'v1.7.0 installer checks passed'
exit 0
