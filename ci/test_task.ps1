# v1.6.7: the boot task, proved on a real Windows runner.
#
# What it proves, in order:
#   1. status says the task is absent before anything is registered
#   2. install registers one task: AtStartup trigger, SYSTEM principal, IgnoreNew,
#      and an action that starts the packaged exe headless against the data folder
#   3. starting the task really serves the dashboard (headless, no browser) and the
#      data lands in the folder we passed, not in the SYSTEM profile
#   4. a second copy started by hand does not become a second instance: it exits 0
#      and the port is still served by the one process
#   5. remove takes it away again and the port is free
#
# Run from the repository root:  pwsh -File ci/test_task.ps1 -Exe "<path>\LanMonitoring.exe" -DataDir "<temp>\data"
param(
    [Parameter(Mandatory)][string]$Exe,
    [Parameter(Mandatory)][string]$DataDir,
    [string]$TaskName = 'LanMonitoring',
    [int]$Port = 8080
)
$ErrorActionPreference = 'Stop'
$script = Join-Path (Split-Path -Parent $PSScriptRoot) 'task.ps1'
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
function App-Procs {
    @(Get-CimInstance Win32_Process -Filter "Name='LanMonitoring.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -and $_.CommandLine -like '*--server*' })
}

if (-not (Test-Path $Exe)) { throw "missing exe: $Exe" }
New-Item -ItemType Directory -Force $DataDir | Out-Null
$env:LANMONITORING_DATA_DIR = $DataDir

Write-Host '--- 1. status before anything is registered'
$before = (& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $script -Action status -TaskName $TaskName) -join "`n"
Check ($before -match 'state\|absent') "status says absent ($before)"

Write-Host '--- 2. install'
$out = (& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $script -Action install -TaskName $TaskName -ExePath $Exe -DataDir $DataDir) -join "`n"
Check ($LASTEXITCODE -eq 0 -and $out -match 'ok\|install') "install reported ok ($out)"
$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
Check ([bool]$task) 'the task exists'
Check ($task.Principal.UserId -match 'SYSTEM') "the task runs as SYSTEM ($($task.Principal.UserId))"
Check ($task.Principal.RunLevel -eq 'Highest') "run level is Highest ($($task.Principal.RunLevel))"
Check ($task.Triggers[0].CimClass.CimClassName -eq 'MSFT_TaskBootTrigger') "the trigger is at boot ($($task.Triggers[0].CimClass.CimClassName))"
Check ($task.Settings.MultipleInstances -eq 'IgnoreNew') "a second start is ignored ($($task.Settings.MultipleInstances))"
$args0 = [string]$task.Actions[0].Arguments
Check ($args0 -like "*--server*") 'the action starts the app headless (--server)'
Check ($args0 -like "*--no-browser*") 'the action does not open a browser'
Check ($args0 -like "*$DataDir*") "the action points at the data folder ($DataDir)"
Check ($args0 -like "*LANMONITORING_DATA_DIR*") 'the action passes the data folder as SYSTEM'

Write-Host '--- 3. start it and talk to it'
Start-ScheduledTask -TaskName $TaskName
$up = $false
for ($i = 0; $i -lt 90; $i++) {
    Start-Sleep -Seconds 1
    if (Port-Open) { $up = $true; break }
}
Check $up "the task serves the dashboard on $Port"
if ($up) {
    try {
        $json = curl.exe -skL --max-time 10 "http://127.0.0.1:$Port/api/auth-state"; $state = if ($json) { $json | ConvertFrom-Json } else { $null }
        Check ($null -ne $state) 'the dashboard answers /api/auth-state'
    } catch { Check $false "the dashboard answers /api/auth-state ($($_.Exception.Message))" }
}
# The app writes its log line on the first start and its data files as it goes,
# so wait for the folder to be populated instead of sampling one file at one moment.
$gotFiles = $false
for ($i = 0; $i -lt 30; $i++) {
    if ((Get-ChildItem -Recurse -File $DataDir -ErrorAction SilentlyContinue | Measure-Object).Count -gt 0) { $gotFiles = $true; break }
    Start-Sleep -Milliseconds 500
}
Check $gotFiles "the data folder got the app's files ($DataDir)"
Check (-not (Test-Path 'C:\Windows\System32\config\systemprofile\AppData\Roaming\LanMonitoring\settings.json')) 'nothing was written into the SYSTEM profile'

Write-Host '--- 4. a second copy must not become a second instance'
$second = Start-Process -FilePath $Exe -ArgumentList @('--server', '--no-browser') -PassThru -WindowStyle Hidden
$exited = $second.WaitForExit(60000)
Check $exited 'the second copy exits instead of running'
Check ($second.ExitCode -eq 0) "the second copy exits cleanly (exit $($second.ExitCode))"
Check ((App-Procs).Count -eq 1) "one server process only ($((App-Procs).Count))"
Check (Port-Open) 'the port is still served'

Write-Host '--- 5. remove'
$out = (& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $script -Action remove -TaskName $TaskName) -join "`n"
Check ($LASTEXITCODE -eq 0 -and $out -match 'ok\|remove') "remove reported ok ($out)"
Check (-not (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue)) 'the task is gone'
$after = (& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $script -Action status -TaskName $TaskName) -join "`n"
Check ($after -match 'state\|absent') "status says absent again ($after)"

# The task's PowerShell wrapper was stopped with the task; the app it started
# may still be running, so clean it up here.
foreach ($p in App-Procs) { & taskkill.exe /T /F /PID $p.ProcessId 2>&1 | Out-Null }
Start-Sleep -Seconds 2
Check (-not (Port-Open)) 'the port is free after the cleanup'

if ($fail -gt 0) { Write-Host "$fail check(s) failed"; exit 1 }
Write-Host 'v1.6.7 boot task checks passed'
exit 0
