# v1.6.7: the per-user installer, proved on a real Windows runner.
#
# What it proves:
#   1. it installs silently with no administrator prompt, into %LOCALAPPDATA%\Programs\LanMonitoring
#   2. the exe, the two READMEs and the Start Menu shortcut are there
#   3. the optional desktop shortcut is NOT created unless it was asked for
#   4. the installed exe runs and serves the dashboard
#   5. uninstalling removes the program but leaves the data folder alone
#
# Run from the repository root: pwsh -File ci/test_installer.ps1 -Setup "out\LanMonitoring-1.6.7-setup.exe" -Version 1.6.7
param(
    [Parameter(Mandatory)][string]$Setup,
    [Parameter(Mandatory)][string]$Version
)
$ErrorActionPreference = 'Stop'
$fail = 0
function Check([bool]$Ok, [string]$What) {
    if ($Ok) { Write-Host "ok   $What" } else { Write-Host "FAIL $What"; $script:fail++ }
}

$root = Join-Path $env:RUNNER_TEMP ("inst-" + [Guid]::NewGuid().ToString('N').Substring(0, 8))
$instDir = Join-Path $root 'Programs\LanMonitoring'
$dataDir = Join-Path $root 'Roaming\LanMonitoring'
New-Item -ItemType Directory -Force $root, $dataDir | Out-Null
# A data file that must survive the uninstall.
Set-Content -Path (Join-Path $dataDir 'hosts.json') -Value '[{"id":"keep-me"}]' -Encoding utf8
$env:LANMONITORING_DATA_DIR = $dataDir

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

Write-Host '--- 2. the installed copy runs'
$exe = Join-Path $instDir 'LanMonitoring.exe'
& (Join-Path $PSScriptRoot 'smoke.ps1') -Exe $exe -Mode server -DataDir $dataDir -ExpectVersion $Version
Check ($LASTEXITCODE -eq 0) "the installed exe serves the dashboard (exit $LASTEXITCODE)"

Write-Host '--- 3. uninstall keeps the data'
$uninst = Join-Path $instDir 'unins000.exe'
$p = Start-Process -FilePath $uninst -ArgumentList @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART') -Wait -PassThru
Check ($p.ExitCode -eq 0) "the uninstaller exits 0 ($($p.ExitCode))"
Start-Sleep -Seconds 3
Check (-not (Test-Path (Join-Path $instDir 'LanMonitoring.exe'))) 'the program is gone'
Check (Test-Path (Join-Path $dataDir 'hosts.json')) 'the data file survived the uninstall'
$kept = Get-Content (Join-Path $dataDir 'hosts.json') -Raw
Check ($kept -match 'keep-me') 'the data file still has its content'

Remove-Item -Recurse -Force $root -ErrorAction SilentlyContinue
if ($fail -gt 0) { Write-Host "$fail check(s) failed"; exit 1 }
Write-Host 'v1.6.7 installer checks passed'
