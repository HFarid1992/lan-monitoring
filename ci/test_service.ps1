# v1.7.0: the real Windows service, proved on a real Windows runner.
#
# What it proves, in order:
#   1. status says the service is absent before anything is registered
#   2. --install-service registers one service named LanMonitoring, automatic at
#      boot, running as LocalSystem, whose command line starts the packaged exe
#      with --service --no-browser against the data folder we passed
#   3. it really runs with no user desktop: the process is in session 0 and owned
#      by SYSTEM, and the dashboard answers on the port from outside it
#   4. the data lands in the folder we passed, not in the SYSTEM profile
#   5. killing the process brings it back on its own (the service manager's
#      failure actions), with a new process id, and the dashboard answers again
#   6. a copy started by hand does not become a second instance: it exits 0 and
#      the service is still the only one serving
#   7. --remove-service takes it away, and the data folder is left exactly as it
#      was (same files, same sizes) with the port free again
#
# Run from the repository root:
#   pwsh -File ci/test_service.ps1 -Exe "<path>\LanMonitoring.exe" -DataDir "<temp>\data"
param(
    [Parameter(Mandatory)][string]$Exe,
    [Parameter(Mandatory)][string]$DataDir,
    [string]$ServiceName = 'LanMonitoring',
    [int]$Port = 8085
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
# The exe is built without a console, so & does not wait on it and $LASTEXITCODE
# stays empty. Start-Process -Wait is what carries the real exit code and the
# --report file carries the JSON the app would otherwise print.
function Run-Exe([string[]]$AppArgs, [string]$Report) {
    if ($Report) { Remove-Item $Report -ErrorAction SilentlyContinue }
    $p = Start-Process -FilePath $Exe -ArgumentList $AppArgs -Wait -PassThru -NoNewWindow
    $json = $null
    if ($Report) {
        for ($i = 0; $i -lt 60 -and -not (Test-Path $Report); $i++) { Start-Sleep -Milliseconds 250 }
        if (Test-Path $Report) { $json = Get-Content $Report -Raw | ConvertFrom-Json }
    }
    return @{ code = $p.ExitCode; json = $json }
}
function Svc {
    Get-CimInstance Win32_Service -Filter "Name='$ServiceName'" -ErrorAction SilentlyContinue
}
function Folder-Print {
    # ملفات البيانات بس، من غير اللوجز: أمر شيل الخدمة نفسه بيكتب سطره في اللوج،
    # فاللي بيتقاس هو إن البيانات ما اتغيرتش — واللوجز ليه check لوحده.
    if (-not (Test-Path $DataDir)) { return '' }
    (Get-ChildItem -Recurse -File $DataDir | Where-Object { $_.FullName -notlike '*\logs\*' } |
        Sort-Object FullName |
        ForEach-Object { '{0}|{1}' -f $_.FullName.Substring($DataDir.Length), $_.Length }) -join "`n"
}

if (-not (Test-Path $Exe)) { throw "missing exe: $Exe" }
New-Item -ItemType Directory -Force $DataDir | Out-Null
if (-not $env:RUNNER_TEMP) { $env:RUNNER_TEMP = [IO.Path]::GetTempPath() }
$report = Join-Path $env:RUNNER_TEMP 'service-report.json'

Write-Host '--- 1. status before anything is registered'
$r = Run-Exe @('--service-status', '--report', $report) $report
Check ($r.json -ne $null) 'the status command writes its JSON report'
Check ($r.json.supported -eq $true) 'the exe says the service is supported on Windows'
Check ($r.json.installed -eq $false) "status says not installed ($($r.json | ConvertTo-Json -Compress))"
Check ($r.code -eq 0) "status exits 0 (exit $($r.code))"

Write-Host '--- 2. install'
$r = Run-Exe @('--install-service', '--port', "$Port", '--data-dir', $DataDir, '--report', $report) $report
Check ($r.json -ne $null) 'the install command writes its JSON report'
Check ($r.code -eq 0 -and $r.json.ok -eq $true) "install reported ok (exit $($r.code): $($r.json.message))"
Check ($r.json.started -eq $true) "the service was started by the install ($($r.json | ConvertTo-Json -Compress))"
$svc = Svc
Check ([bool]$svc) "the service exists in the service manager ($ServiceName)"
if ($svc) {
    Check ($svc.StartMode -eq 'Auto') "it starts automatically at boot ($($svc.StartMode))"
    Check ($svc.StartName -match 'LocalSystem') "it runs as LocalSystem ($($svc.StartName))"
    Check ($svc.DisplayName -eq 'Lan Monitoring') "services.msc shows it as 'Lan Monitoring' ($($svc.DisplayName))"
    Check ($svc.PathName -like "*--service*") "its command line runs the exe as a service ($($svc.PathName))"
    Check ($svc.PathName -like "*--no-browser*") 'it never tries to open a browser'
    Check ($svc.PathName -like "*--data-dir*$DataDir*") "it points at the data folder ($DataDir)"
}
$running = $false
for ($i = 0; $i -lt 120; $i++) {
    $svc = Svc
    if ($svc -and $svc.State -eq 'Running' -and $svc.ProcessId -gt 0) { $running = $true; break }
    Start-Sleep -Seconds 1
}
Check $running "the service reaches Running (state $($svc.State), pid $($svc.ProcessId))"

Write-Host '--- 3. it serves the dashboard with no user desktop'
$up = $false
for ($i = 0; $i -lt 60; $i++) {
    if (Port-Open) { $up = $true; break }
    Start-Sleep -Seconds 1
}
Check $up "the dashboard answers on port $Port"
$firstPid = 0
if ($svc) {
    $firstPid = [int]$svc.ProcessId
    $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$firstPid" -ErrorAction SilentlyContinue
    if ($proc) {
        $owner = Invoke-CimMethod -InputObject $proc -MethodName GetOwner
        Check ($owner.User -match 'SYSTEM') "the process is owned by SYSTEM ($($owner.Domain)\$($owner.User))"
        Check ([int]$proc.SessionId -eq 0) "the process runs in session 0, with no user logged on ($($proc.SessionId))"
        Check ($proc.CommandLine -like "*--service*") "the process was started as the service ($($proc.CommandLine))"
    } else {
        Check $false "the service process $firstPid exists"
    }
}
if ($up) {
    try {
        $json = curl.exe -skL --max-time 15 "http://127.0.0.1:$Port/api/auth-state"; $state = if ($json) { $json | ConvertFrom-Json } else { $null }
        Check ($null -ne $state) 'the dashboard answers /api/auth-state'
    } catch { Check $false "the dashboard answers /api/auth-state ($($_.Exception.Message))" }
}

Write-Host '--- 4. the data lands in the folder we passed'
$gotFiles = $false
for ($i = 0; $i -lt 40; $i++) {
    if ((Get-ChildItem -Recurse -File $DataDir -ErrorAction SilentlyContinue | Measure-Object).Count -gt 0) { $gotFiles = $true; break }
    Start-Sleep -Milliseconds 500
}
Check $gotFiles "the data folder got the app's files ($DataDir)"
Check (-not (Test-Path 'C:\Windows\System32\config\systemprofile\AppData\Roaming\LanMonitoring\settings.json')) 'nothing was written into the SYSTEM profile'

Write-Host '--- 5. a killed process comes back on its own'
if ($firstPid -gt 0) {
    & taskkill.exe /F /PID $firstPid 2>&1 | Out-Null
    $back = $false
    $secondPid = 0
    for ($i = 0; $i -lt 180; $i++) {
        Start-Sleep -Seconds 1
        $svc = Svc
        if ($svc -and $svc.State -eq 'Running' -and $svc.ProcessId -gt 0 -and [int]$svc.ProcessId -ne $firstPid) {
            $secondPid = [int]$svc.ProcessId; $back = $true; break
        }
    }
    Check $back "the service manager restarted it (pid $firstPid -> $secondPid)"
    if ($back) {
        $up = $false
        for ($i = 0; $i -lt 90; $i++) {
            if (Port-Open) { $up = $true; break }
            Start-Sleep -Seconds 1
        }
        Check $up 'the dashboard answers again after the restart'
        try {
            $json = curl.exe -skL --max-time 15 "http://127.0.0.1:$Port/api/auth-state"; $state = if ($json) { $json | ConvertFrom-Json } else { $null }
            Check ($null -ne $state) 'the restarted service serves the dashboard, not just the port'
        } catch { Check $false "the restarted service serves the dashboard ($($_.Exception.Message))" }
    }
} else {
    Check $false 'no process id to kill'
}

Write-Host '--- 5b. restart from the dashboard button (v1.9.2)'
# الزرار في البادج بيطلب من endpoint جوه السيرفيس، والعملية المساعدة بتعمل stop/start.
# هنا بنتأكد إن الطلب اتنفّذ فعلاً: PID جديد، والداشبورد ردّ تاني، ووقت الوقفة اتسجل.
$restartPass = 'Restart-Check-123'
$sess = $null
try {
    Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/setup" -Method Post -ContentType 'application/json' `
        -Body (@{ password = $restartPass; password2 = $restartPass } | ConvertTo-Json) -SessionVariable sess -ErrorAction Stop | Out-Null
} catch { }
try {
    Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/login" -Method Post -ContentType 'application/json' `
        -Body (@{ password = $restartPass } | ConvertTo-Json) -SessionVariable sess -ErrorAction Stop | Out-Null
} catch { }
$beforePid = 0
$svc = Svc
if ($svc) { $beforePid = [int]$svc.ProcessId }
$asked = $null
try {
    $asked = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/service/restart" -Method Post `
        -ContentType 'application/json' -Body '{}' -WebSession $sess -ErrorAction Stop
} catch {
    Check $false "the restart request is accepted ($($_.Exception.Message))"
}
Check ([bool]$asked -and $asked.restarting -eq $true) "the dashboard accepted the restart request ($($asked | ConvertTo-Json -Compress))"
$afterPid = 0
for ($i = 0; $i -lt 90; $i++) {
    Start-Sleep -Seconds 1
    $svc = Svc
    if ($svc -and $svc.State -eq 'Running' -and [int]$svc.ProcessId -gt 0 -and [int]$svc.ProcessId -ne $beforePid) {
        $afterPid = [int]$svc.ProcessId; break
    }
}
Check ($afterPid -gt 0 -and $afterPid -ne $beforePid) "the service came back with a new process ($beforePid -> $afterPid)"
$upAgain = $false
for ($i = 0; $i -lt 90; $i++) {
    if (Port-Open) { $upAgain = $true; break }
    Start-Sleep -Seconds 1
}
Check $upAgain 'the dashboard answers again after the restart'
Check (Test-Path (Join-Path $DataDir 'last_service_stop.json')) 'the stop time was recorded in the data folder'

Write-Host '--- 6. a copy started by hand must not become a second instance'
$second = Start-Process -FilePath $Exe -ArgumentList @('--server', '--no-browser', '--port', "$Port", '--data-dir', $DataDir) -PassThru -WindowStyle Hidden
$exited = $second.WaitForExit(90000)
Check $exited 'the hand-started copy exits instead of running'
Check ($second.ExitCode -eq 0) "the hand-started copy exits cleanly (exit $($second.ExitCode))"
$svcProcs = @(Get-CimInstance Win32_Process -Filter "Name='LanMonitoring.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -and $_.CommandLine -like '*--service*' })
Check ($svcProcs.Count -eq 1) "one service process only ($($svcProcs.Count))"
Check (Port-Open) 'the port is still served by the service'

Write-Host '--- 7. remove, and the data folder is left alone'
# بنوقفها الأول قبل المقارنة: البرنامج بيكتب بيانات وهو شغال، فالمقارنة الصح
# هي إن شيل الخدمة نفسه ما بيمسش الفولدر — مش إن الأرقام مالهاش علاقة بالتشغيل.
& sc.exe stop $ServiceName 2>&1 | Out-Null
for ($i = 0; $i -lt 90; $i++) {
    $svc = Svc
    if (-not $svc -or $svc.State -eq 'Stopped') { break }
    Start-Sleep -Seconds 1
}
Check ((-not $svc) -or $svc.State -eq 'Stopped') "the service stops when asked (state $($svc.State))"
Start-Sleep -Seconds 2
$before = Folder-Print
Check ($before.Length -gt 0) 'the data folder has files to compare before the removal'
$r = Run-Exe @('--remove-service', '--data-dir', $DataDir, '--report', $report) $report
Check ($r.code -eq 0 -and $r.json.ok -eq $true) "remove reported ok (exit $($r.code): $($r.json.message))"
$gone = $false
for ($i = 0; $i -lt 60; $i++) {
    if (-not (Svc)) { $gone = $true; break }
    Start-Sleep -Seconds 1
}
Check $gone 'the service is gone from the service manager'
$r = Run-Exe @('--service-status', '--report', $report) $report
Check ($r.json.installed -eq $false) "status says not installed again ($($r.json | ConvertTo-Json -Compress))"
foreach ($p in $svcProcs) { & taskkill.exe /T /F /PID $p.ProcessId 2>&1 | Out-Null }
Start-Sleep -Seconds 2
Check (-not (Port-Open)) 'the port is free after the removal'
$after = Folder-Print
if ($after -ne $before) {
    Write-Host '--- before the removal ---'
    Write-Host $before
    Write-Host '--- after the removal ---'
    Write-Host $after
}
Check ($after -eq $before) 'the data files are exactly as they were (same files, same sizes)'
Check (@(Get-ChildItem -Recurse -File (Join-Path $DataDir 'logs') -ErrorAction SilentlyContinue).Count -gt 0) 'the log files the app wrote are still there'
Check (Test-Path $DataDir) "the data folder still exists ($DataDir)"

if ($fail -gt 0) { Write-Host "$fail check(s) failed"; exit 1 }
Write-Host 'v1.7.0 Windows service checks passed'
exit 0
