# Lan Monitoring - Windows scheduled task (v1.6.7).
#
# Registers one task that runs the app headless as SYSTEM when Windows boots,
# with nobody logged in, against the same data folder the desktop app uses.
# Install and remove need an elevated shell; status does not.
#
#   powershell -File task.ps1 -Action status
#   powershell -File task.ps1 -Action install -ExePath "C:\...\LanMonitoring.exe" -DataDir "C:\Users\x\AppData\Roaming\LanMonitoring"
#   powershell -File task.ps1 -Action remove
#
# Everything it does is printed as one line, so the app and the CI can read it:
#   ok install|remove, or state|installed|... for status.

param(
    [ValidateSet('install', 'remove', 'status')]
    [string]$Action = 'status',
    [string]$ExePath = '',
    [string]$DataDir = '',
    [string]$TaskName = 'LanMonitoring'
)

$ErrorActionPreference = 'Stop'

function Get-State {
    $t = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if (-not $t) { Write-Output 'state|absent'; return }
    $info = Get-ScheduledTaskInfo -TaskName $TaskName -ErrorAction SilentlyContinue
    $act = ($t.Actions | Select-Object -First 1)
    $last = if ($info) { [string]$info.LastTaskResult } else { '' }
    Write-Output ('state|installed|{0}|{1}|{2}' -f [string]$t.State, $last, [string]$act.Arguments)
}

switch ($Action) {
    'status' {
        Get-State
        exit 0
    }
    'install' {
        if (-not $ExePath) { throw 'ExePath is required for install' }
        if (-not (Test-Path -LiteralPath $ExePath)) { throw "missing exe: $ExePath" }
        if (-not $DataDir) { throw 'DataDir is required for install' }

        # SYSTEM starts in its own profile, so the data folder is passed explicitly:
        # same hosts/settings/incidents/history as the desktop app, one copy of the data.
        $inner = '$env:LANMONITORING_DATA_DIR=''{0}''; & ''{1}'' --server --no-browser' -f $DataDir, $ExePath
        $argLine = '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -Command "{0}"' -f $inner

        $taskAction = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $argLine
        $trigger = New-ScheduledTaskTrigger -AtStartup
        $principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
        $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
            -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew `
            -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)

        Register-ScheduledTask -TaskName $TaskName -Action $taskAction -Trigger $trigger `
            -Principal $principal -Settings $settings `
            -Description 'Lan Monitoring - headless server at boot (SYSTEM)' -Force | Out-Null

        if (-not (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue)) {
            throw 'the task is not there after Register-ScheduledTask'
        }
        Write-Output 'ok|install'
        exit 0
    }
    'remove' {
        $t = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        if ($t) {
            try { Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue } catch { }
            Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        }
        if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) { throw 'the task is still there' }
        Write-Output 'ok|remove'
        exit 0
    }
}
