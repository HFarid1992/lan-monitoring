# Tests the update swap helper: the PowerShell script the app hands the file
# replacement to. It must wait for the app to exit, back the old version up,
# copy the new files in, relaunch, and roll back when the new version dies.
$ErrorActionPreference = 'Stop'
$script:fail = @()
function Check($ok, $label) {
  if ($ok) { Write-Host "PASS  $label" } else { Write-Host "FAIL  $label"; $script:fail += $label }
}

$work = Join-Path $env:RUNNER_TEMP ("swap-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force $work | Out-Null
$env:LANMONITORING_DATA_DIR = Join-Path $work 'data'
New-Item -ItemType Directory -Force $env:LANMONITORING_DATA_DIR | Out-Null

$helper = Join-Path $work 'swap.ps1'
python -c "import sys, app; open(sys.argv[1], 'w', encoding='utf-8', newline='\r\n').write(app.SWAP_PS1)" $helper
if (-not (Test-Path $helper)) { throw 'the app did not produce the swap helper script' }
Write-Host "helper: $helper"

function New-Tree($root, $tag) {
  New-Item -ItemType Directory -Force (Join-Path $root '_internal') | Out-Null
  # the two trees differ in size on purpose: an update must not depend on it
  Set-Content -LiteralPath (Join-Path $root 'LanMonitoring.exe') -Value ("TAG=" + $tag + "|" + ("x" * (6 - $tag.Length) * 7)) -NoNewline
  Set-Content -LiteralPath (Join-Path $root '_internal\core.dll') -Value ("TAG=" + $tag + "|" + ("y" * (6 - $tag.Length) * 11)) -NoNewline
}
function Read-Tag($root, $name = 'LanMonitoring.exe') {
  $raw = Get-Content -LiteralPath (Join-Path $root $name) -Raw
  if ($raw -match 'TAG=([A-Za-z0-9]+)\|') { return $matches[1] }
  return 'unreadable'
}

# ---- 1) the new version starts and stays up: files swapped, backup removed
# each case gets its own copy of the helper: it deletes its own folder when it is done
$run1 = Join-Path $work 'run1'; New-Item -ItemType Directory -Force $run1 | Out-Null
Copy-Item -LiteralPath $helper -Destination (Join-Path $run1 'swap.ps1') -Force
$install1 = Join-Path $work 'install1'; New-Tree $install1 'old'
$source1  = Join-Path $work 'new1';     New-Tree $source1  'new'
$backup1  = Join-Path $work 'backup1'
$log1     = Join-Path $work 'logs\update1.log'
$dummy1 = Start-Process -FilePath 'powershell.exe' -ArgumentList '-NoProfile', '-Command', 'Start-Sleep -Seconds 4' -PassThru -WindowStyle Hidden
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $run1 'swap.ps1') -AppPid $dummy1.Id -Source $source1 -Install $install1 `
  -Backup $backup1 -Exe 'powershell.exe' -AppArgs '-NoProfile -Command Start-Sleep -Seconds 5' -LogFile $log1 -StartWait 3
Check ((Read-Tag $install1) -eq 'new') 'new files were copied into the install folder'
Check ((Read-Tag (Join-Path $install1 '_internal') 'core.dll') -eq 'new') 'the _internal folder was updated too'
Check (-not (Test-Path $backup1)) 'the backup copy is removed once the new version stays up'
if (Test-Path $log1) { Write-Host '--- helper log 1'; Get-Content -LiteralPath $log1 | ForEach-Object { Write-Host "    $_" } }
Check ((Test-Path $log1) -and ((Get-Content -LiteralPath $log1 -Raw) -match 'update finished')) 'the helper logged a finished update'

# ---- 2) the new version dies: the old files come back
$run2 = Join-Path $work 'run2'; New-Item -ItemType Directory -Force $run2 | Out-Null
Copy-Item -LiteralPath $helper -Destination (Join-Path $run2 'swap.ps1') -Force
$install2 = Join-Path $work 'install2'; New-Tree $install2 'old2'
$source2  = Join-Path $work 'new2';     New-Tree $source2  'new2'
$backup2  = Join-Path $work 'backup2'
$log2     = Join-Path $work 'logs\update2.log'
$dummy2 = Start-Process -FilePath 'powershell.exe' -ArgumentList '-NoProfile', '-Command', 'Start-Sleep -Seconds 4' -PassThru -WindowStyle Hidden
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $run2 'swap.ps1') -AppPid $dummy2.Id -Source $source2 -Install $install2 `
  -Backup $backup2 -Exe 'cmd.exe' -AppArgs '/c exit 1' -LogFile $log2 -StartWait 2
Check ((Read-Tag $install2) -eq 'old2') 'the previous version was restored when the new one died'
Check ((Read-Tag (Join-Path $install2 '_internal') 'core.dll') -eq 'old2') 'the restored _internal folder came back too'
if (Test-Path $log2) { Write-Host '--- helper log 2'; Get-Content -LiteralPath $log2 | ForEach-Object { Write-Host "    $_" } }
Check ((Test-Path $log2) -and ((Get-Content -LiteralPath $log2 -Raw) -match 'rolling back')) 'the helper logged the rollback'

Get-Process -Name 'powershell' -ErrorAction SilentlyContinue | Where-Object { $_.Id -ne $PID } | Out-Null
Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue

if ($script:fail.Count -gt 0) {
  Write-Host ("`n{0} swap check(s) failed" -f $script:fail.Count)
  exit 1
}
Write-Host "`nall swap helper checks passed"
exit 0
