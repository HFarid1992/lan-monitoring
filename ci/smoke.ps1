# Smoke test for a built Lan Monitoring exe. Used on the runner and inside a clean Windows container.
param(
  [Parameter(Mandatory)][string]$Exe,
  [ValidateSet('server','launcher')][string]$Mode = 'server',
  [Parameter(Mandatory)][string]$DataDir,
  [string]$ExpectVersion = ''
)
$ErrorActionPreference = 'Stop'
$env:LANMONITORING_DATA_DIR = $DataDir
New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
Write-Host "exe: $Exe  mode: $Mode"
Write-Host ("vcruntime140.dll in System32: " + (Test-Path "$env:SystemRoot\System32\vcruntime140.dll"))

if ($Mode -eq 'server') { $p = Start-Process -FilePath $Exe -ArgumentList '--server','--no-browser' -PassThru }
else { $p = Start-Process -FilePath $Exe -PassThru }

$base = 'http://127.0.0.1:8080'
$up = $false
for ($i = 0; $i -lt 60; $i++) {
  Start-Sleep -Seconds 2
  try { $r = Invoke-RestMethod -Uri "$base/api/auth-state" -TimeoutSec 5; $up = $true; break } catch { }
}
$fail = $null
try {
  if (-not $up) { throw 'server did not answer on 8080 within 120s' }
  $page = Invoke-WebRequest -Uri "$base/" -UseBasicParsing -TimeoutSec 10
  if ($page.Content.Length -lt 1000) { throw 'login/setup page is too small' }
  $pw = 'CiTest-Passw0rd-123'
  $body = @{ password = $pw; password2 = $pw } | ConvertTo-Json
  Invoke-RestMethod -Uri "$base/api/setup" -Method Post -Body $body -ContentType 'application/json' -SessionVariable sess | Out-Null
  $state = Invoke-RestMethod -Uri "$base/api/state" -WebSession $sess -TimeoutSec 10
  if ($null -eq $state) { throw '/api/state returned nothing' }
  Write-Host ("/api/state OK, keys: " + (($state | Get-Member -MemberType NoteProperty | Select-Object -First 8 -ExpandProperty Name) -join ','))
  $homePage = Invoke-WebRequest -Uri "$base/" -WebSession $sess -UseBasicParsing -TimeoutSec 10
  $labels = [regex]::Matches($homePage.Content, '(?:الإصدار|Version)\s+(\d+\.\d+\.\d+)') | ForEach-Object { $_.Groups[1].Value } | Select-Object -Unique
  Write-Host ("footer version served by the running exe: " + ($labels -join ','))
  if ($labels.Count -ne 1) { throw 'footer version missing or inconsistent in the served page' }
  if ($ExpectVersion -and $labels[0] -ne $ExpectVersion) { throw "served footer $($labels[0]) != expected $ExpectVersion" }
  $logo = Invoke-WebRequest -Uri "$base/logo" -UseBasicParsing -TimeoutSec 10
  Write-Host ("logo bytes: " + $logo.RawContentLength)
  if ($Mode -eq 'launcher') {
    $tray = Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" | Where-Object { $_.CommandLine -like '*tray.ps1*' }
    if (-not $tray) { throw 'tray.ps1 process is not running' }
    Write-Host ("tray process pid: " + ($tray.ProcessId -join ','))
  }
} catch { $fail = $_.Exception.Message }

Write-Host '--- data dir ---'
Get-ChildItem -Recurse -ErrorAction SilentlyContinue $DataDir | ForEach-Object { Write-Host $_.FullName }
Write-Host '--- logs ---'
Get-ChildItem -Recurse -ErrorAction SilentlyContinue (Join-Path $DataDir 'logs') -Filter *.log | ForEach-Object { Write-Host "## $($_.Name)"; Get-Content $_.FullName -Tail 30 }
Get-Process | Where-Object { $_.MainWindowTitle } | ForEach-Object { Write-Host ("window: " + $_.ProcessName + ' | ' + $_.MainWindowTitle) }
Get-CimInstance Win32_Process | Where-Object { $_.Name -in 'LanMonitoring.exe','powershell.exe' } | ForEach-Object { Write-Host ("proc: " + $_.Name + ' ' + $_.CommandLine) }
if ($Mode -eq 'launcher') { & $Exe --stop; Start-Sleep 2 }
Get-Process -Name LanMonitoring -ErrorAction SilentlyContinue | ForEach-Object { & taskkill.exe /T /F /PID $_.Id | Out-Null }
if ($fail) { Write-Host "SMOKE FAILED: $fail"; exit 1 }
Write-Host 'SMOKE OK'
exit 0
