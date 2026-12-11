# v1.7.2: the settings screens in a real browser, in both languages.
#
# It starts the built exe, then runs ci/ui_audit.py twice. The English run fails
# the build if any string in the page is still Arabic (a string added without a
# translation), and both runs leave a PNG of every screen: the settings list, the
# startup section, Backup & Restore, the factory default dialog at each stage,
# the update window and the download offer.
#
#   pwsh -File ci/ui_screens.ps1 -Exe "<path>\LanMonitoring.exe" -Version 1.7.2
param(
    [Parameter(Mandatory)][string]$Exe,
    [Parameter(Mandatory)][string]$Version,
    [int]$Port = 8087,
    [string]$OutDir = ''
)
$ErrorActionPreference = 'Stop'
if (-not $OutDir) { $OutDir = Join-Path $env:RUNNER_TEMP 'ui-out' }
New-Item -ItemType Directory -Force $OutDir | Out-Null
$data = Join-Path $env:RUNNER_TEMP 'ui-data'
Remove-Item -Recurse -Force $data -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force $data | Out-Null
if (-not (Test-Path $Exe)) { throw "missing exe: $Exe" }

Write-Host "starting $Exe on port $Port"
$proc = Start-Process -FilePath $Exe -ArgumentList @('--no-browser', '--port', "$Port", '--data-dir', $data) -PassThru -WindowStyle Hidden
$up = $false
for ($i = 0; $i -lt 120; $i++) {
    try {
        Invoke-WebRequest -Uri "http://127.0.0.1:$Port/api/auth-state" -TimeoutSec 3 -UseBasicParsing | Out-Null
        $up = $true
        break
    } catch { Start-Sleep -Milliseconds 700 }
}
if (-not $up) { throw "the app did not answer on port $Port" }

$fail = 0
try {
    foreach ($lang in @('en', 'ar')) {
        $dir = Join-Path $OutDir $lang
        Write-Host "--- $lang"
        python ci/ui_audit.py --base "http://127.0.0.1:$Port" --password "ui-audit-pass-1" --lang $lang --out $dir
        if ($LASTEXITCODE -ne 0) {
            Write-Host "FAIL the $lang UI audit (a string stayed in the wrong language)"
            $fail++
        }
    }
} finally {
    & taskkill.exe /T /F /PID $proc.Id 2>&1 | Out-Null
}

$shots = @(Get-ChildItem -Recurse $OutDir -Filter *.png)
foreach ($shot in $shots) {
    Write-Host ("screen: {0} ({1} bytes)" -f $shot.FullName.Substring($OutDir.Length), $shot.Length)
}
Write-Host "$($shots.Count) screenshots written under $OutDir"
if ($fail -gt 0) { exit 1 }
Write-Host "v$Version screens captured in both languages"
exit 0
