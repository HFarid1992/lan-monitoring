# v1.7.1: the setup handoff from a SYSTEM process (session 0) to the user's desktop.
#
# The defect this proves: the update is requested by the LocalSystem service, which
# runs in session 0 and has no desktop. Opening the setup there shows the user
# nothing, so 1.7.0 could report "the setup is open" while nothing appeared.
#
# What this test does, in order:
#   1. reads the machine's session state (our session, the active console session,
#      and the users signed in) and prints it
#   2. registers a real scheduled task that runs the packaged exe as SYSTEM - the
#      same principal and session the service uses - and has it run
#      `--launch-setup`, which is the same handoff function the endpoint calls
#   3. checks the report: it says it handed off, it names the signed-in session,
#      it never passes /CURRENTUSER from SYSTEM, and the child really ran in that
#      session as the signed-in user, with that user's own environment
#   4. runs the same flag against a session that has no user (session 0) and checks
#      that it offers the setup as a download instead of claiming it opened
#
# Run from the repository root:
#   pwsh -File ci/test_session_handoff.ps1 -Exe "<path>\LanMonitoring.exe" -WorkDir "<temp>\handoff"
param(
    [Parameter(Mandatory)][string]$Exe,
    [string]$WorkDir = '',
    [string]$TaskName = 'LanMonitoringHandoffTest'
)
$ErrorActionPreference = 'Stop'
$fail = 0
function Check([bool]$Ok, [string]$What) {
    if ($Ok) { Write-Host "ok   $What" } else { Write-Host "FAIL $What"; $script:fail++ }
}

Add-Type -Namespace HandoffTest -Name Native -MemberDefinition @'
[DllImport("kernel32.dll")] public static extern uint WTSGetActiveConsoleSessionId();
'@

if (-not (Test-Path $Exe)) { throw "missing exe: $Exe" }
if (-not $WorkDir) { $WorkDir = Join-Path $env:RUNNER_TEMP 'handoff' }
New-Item -ItemType Directory -Force $WorkDir | Out-Null

# ------------------------------------------------------------------ 1. sessions
$activeSession = [int][HandoffTest.Native]::WTSGetActiveConsoleSessionId()
$ourSession = (Get-Process -Id $PID).SessionId
Write-Host "--- 1. sessions: our pid $PID is in session $ourSession, active console session is $activeSession"
$sessions = (& query session 2>&1) -join "`n"
Write-Host $sessions
$signedIn = @()
foreach ($line in ($sessions -split "`n")) {
    if ($line -match '^\s*>?\s*(\S+)\s+(\S+)\s+(\d+)\s+(Active|Disc)') {
        if ([int]$Matches[3] -gt 0) { $signedIn += [pscustomobject]@{ User = $Matches[1]; Session = [int]$Matches[3]; State = $Matches[4] } }
    }
}
$consoleUser = ($signedIn | Where-Object { $_.Session -eq $activeSession } | Select-Object -First 1)
Write-Host ("--- signed-in users: " + (($signedIn | ForEach-Object { "$($_.User)@$($_.Session)/$($_.State)" }) -join ', '))

# ------------------------------------------------------- 2. a SYSTEM task that hands off
$marker = Join-Path $WorkDir 'marker.cmd'
$markerOut = Join-Path $WorkDir 'marker.txt'
$report = Join-Path $WorkDir 'handoff.json'
$offerReport = Join-Path $WorkDir 'offer.json'
Remove-Item $markerOut, $report, $offerReport -ErrorAction SilentlyContinue
$markerText = @"
@echo off
whoami > "$markerOut"
whoami /user >> "$markerOut"
powershell.exe -NoProfile -Command "[System.Diagnostics.Process]::GetCurrentProcess().SessionId" >> "$markerOut"
echo TEMP=%TEMP%>> "$markerOut"
echo SESSIONNAME=%SESSIONNAME%>> "$markerOut"
"@
Set-Content -Path $marker -Value $markerText -Encoding ascii

function New-SystemRunTask([string]$Name, [string]$Arguments) {
    $action = New-ScheduledTaskAction -Execute $Exe -Argument $Arguments
    $principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
    Register-ScheduledTask -TaskName $Name -Action $action -Principal $principal -Settings $settings -Force | Out-Null
}

function Wait-Report([string]$Path, [int]$Seconds = 120) {
    for ($i = 0; $i -lt $Seconds; $i++) {
        if (Test-Path $Path) {
            try {
                $data = Get-Content $Path -Raw | ConvertFrom-Json
                if ($data) { return $data }
            } catch { }
        }
        Start-Sleep -Seconds 1
    }
    return $null
}

Write-Host '--- 2. a SYSTEM scheduled task runs the handoff the service would run'
# --args takes the rest of the command line, so the marker needs no nested quoting.
$handoffArgs = "--launch-setup $env:SystemRoot\System32\cmd.exe --report `"$report`" --args /c $marker"
New-SystemRunTask -Name $TaskName -Arguments $handoffArgs
$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
Check ([bool]$task) 'the handoff task exists'
Check ($task.Principal.UserId -match 'SYSTEM') "the handoff task runs as SYSTEM ($($task.Principal.UserId))"
Start-ScheduledTask -TaskName $TaskName
$handoff = Wait-Report -Path $report -Seconds 180
Write-Host ("--- handoff report: " + ($(if ($handoff) { $handoff | ConvertTo-Json -Compress } else { '<none>' })))

Check ($null -ne $handoff) 'the SYSTEM task wrote its handoff report'
if ($handoff) {
    Write-Host ("--- the process token says the user is SID " + $handoff.sid)
    Check ($handoff.as_system -eq $true) "the request really came from a SYSTEM process (SID $($handoff.sid))"
    Check ($handoff.ok -eq $true) "the handoff reports success ($($handoff.error))"
    # args is the setup command line this SYSTEM process would use; run_args is what
    # the marker was actually started with.
    Check ([string]$handoff.args -notmatch '/CURRENTUSER') "a SYSTEM process never passes /CURRENTUSER ($($handoff.args))"
}

# ------------------------------------------------------------- 3. where the child ran
if ($activeSession -gt 0 -and $consoleUser) {
    Write-Host "--- 3. a user is signed in (session $activeSession), so the setup must land there"
    Check ($handoff.handoff -eq $true) 'the report says it handed the setup to that session'
    Check ([int]$handoff.session -eq $activeSession) "the report names the signed-in session ($($handoff.session) vs $activeSession)"
    $ran = $false
    for ($i = 0; $i -lt 60; $i++) {
        if (Test-Path $markerOut) { $ran = $true; break }
        Start-Sleep -Seconds 1
    }
    Check $ran 'the child process really ran'
    if ($ran) {
        $lines = @(Get-Content $markerOut)
        $who = ($lines | Select-Object -First 1)
        $childSession = ($lines | Where-Object { $_ -match '^\d+$' } | Select-Object -First 1)
        $childTemp = ($lines | Where-Object { $_ -like 'TEMP=*' } | Select-Object -First 1)
        Write-Host ("--- the child said: user=$who session=$childSession $childTemp")
        Check ($who -notmatch 'SYSTEM' -and $who -notmatch 'system') "the child runs as the signed-in user, not SYSTEM ($who)"
        Check ([int]$childSession -eq $activeSession) "the child runs in the signed-in session, not session 0 ($childSession)"
        Check ($childTemp -notmatch 'Windows\\TEMP') "the child gets the user's own environment, not SYSTEM's TEMP ($childTemp)"
    }
} else {
    Write-Host '--- 3. nobody is signed in on this runner, so there is no desktop to land on'
    if ($handoff) {
        Check ($handoff.handoff -ne $true) 'with no signed-in user the report does not claim it opened a window'
        Check ($handoff.offer -eq $true) 'with no signed-in user the verified setup is offered as a download'
    }
}

# ------------------------------------------- 4. a session with no user gets the offer
Write-Host '--- 4. the same flag against session 0 (no user) must offer the download'
Remove-Item $markerOut -ErrorAction SilentlyContinue
New-SystemRunTask -Name $TaskName -Arguments ("--launch-setup $env:SystemRoot\System32\cmd.exe --session 0 --report `"$offerReport`" --args /c $marker")
Start-ScheduledTask -TaskName $TaskName
$offer = Wait-Report -Path $offerReport -Seconds 180
Write-Host ("--- session 0 report: " + ($(if ($offer) { $offer | ConvertTo-Json -Compress } else { '<none>' })))
Check ($null -ne $offer) 'the session 0 run wrote its report'
if ($offer) {
    Check ($offer.ok -eq $true) "the session 0 run answers without an error ($($offer.error))"
    Check ($offer.offer -eq $true) 'it offers the setup as a download'
    Check ($offer.handoff -ne $true) 'it does not claim the wizard opened'
}
Start-Sleep -Seconds 3
Check (-not (Test-Path $markerOut)) 'nothing was started in a session that has no user'

Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue

if ($fail -gt 0) {
    Write-Host ""
    Write-Host "$fail handoff check(s) failed"
    exit 1
}
Write-Host ''
Write-Host 'v1.7.1 session handoff checks passed'
# An explicit exit code: a script that ends without one leaves $LASTEXITCODE at
# whatever the last native command in it returned, and the job reads that.
exit 0
