# Smoke test for a built Lan Monitoring exe. Used on the runner and inside a clean Windows container.
param(
  [Parameter(Mandatory)][string]$Exe,
  [ValidateSet('server','launcher','autostart')][string]$Mode = 'server',
  [Parameter(Mandatory)][string]$DataDir,
  [string]$ExpectVersion = ''
)
$ErrorActionPreference = 'Stop'

# كل خطوة لازم تبدأ وتخلّص من غير أي نسخة قديمة شغالة. الترايّ بيحجز mutex واحد
# للنظام كله (Local\LanMonitoringTray)، فترايّ فضل من خطوة سابقة بيخلي ترايّ
# الخطوة الجديدة يقفل في هدوء، ومفيش سيرفر بيقوم، والخطوة تفشل بسبب ملهوش علاقة
# بالبناء الجديد. القتل ده بيسيب الـmutex متسيّبة، وده بالظبط اللي الترايّ لازم
# يتعامل معاه.
function Clear-Old {
  Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.ProcessId -ne $PID -and $_.CommandLine -and $_.CommandLine -like '*tray.ps1*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
  Get-Process -ErrorAction SilentlyContinue |
    Where-Object { $_.ProcessName -like 'LanMonitoring*' } |
    ForEach-Object { & taskkill.exe /T /F /PID $_.Id | Out-Null }
  for ($i = 0; $i -lt 40; $i++) {
    $busy = $false
    try {
      $client = New-Object Net.Sockets.TcpClient
      $client.Connect('127.0.0.1', 8080)
      $client.Close()
      $busy = $true
    } catch { }
    if (-not $busy) { return }
    Start-Sleep -Milliseconds 500
  }
  throw 'port 8080 is still busy before the smoke test starts'
}

Clear-Old
$env:LANMONITORING_DATA_DIR = $DataDir
New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
Write-Host "exe: $Exe  mode: $Mode"
Write-Host ("vcruntime140.dll in System32: " + (Test-Path "$env:SystemRoot\System32\vcruntime140.dll"))

if ($Mode -eq 'server') { $p = Start-Process -FilePath $Exe -ArgumentList '--server','--no-browser','--no-tls' -PassThru }
elseif ($Mode -eq 'autostart') { $p = Start-Process -FilePath $Exe -ArgumentList '--autostart' -PassThru }
else { $p = Start-Process -FilePath $Exe -PassThru }
$isLauncher = $Mode -in 'launcher','autostart'

# v1.7.6: البرنامج بقى HTTPS بشهادة موقعة ذاتيًا لكل تسطيب. في وضع الخدمة/الترايّ
# بنكلمه على بورت TLS مباشرة ونقبل شهادته (ده فحص محلي على نفس الجهاز).
[System.Net.ServicePointManager]::ServerCertificateValidationCallback = { $true }
[System.Net.ServicePointManager]::SecurityProtocol = [System.Net.SecurityProtocolType]::Tls12
$base = if ($Mode -eq 'server') { 'http://127.0.0.1:8080' } else { 'https://127.0.0.1:8443' }
$up = $false
for ($i = 0; $i -lt 60; $i++) {
  Start-Sleep -Seconds 2
  try { $r = Invoke-RestMethod -Uri "$base/api/auth-state" -TimeoutSec 5; $up = $true; break } catch { }
}
$fail = $null
try {
  if (-not $up) { throw 'server did not answer on 8080 within 120s' }
  $page = Invoke-WebRequest -Uri "$base/" -UseBasicParsing -TimeoutSec 10 -MaximumRedirection 5
  if ($page.Content.Length -lt 1000) { throw 'login/setup page is too small' }
  $pw = 'CiTest-Passw0rd-123'
  $body = @{ password = $pw; password2 = $pw } | ConvertTo-Json
  Invoke-RestMethod -Uri "$base/api/setup" -Method Post -Body $body -ContentType 'application/json' -SessionVariable sess | Out-Null
  $state = Invoke-RestMethod -Uri "$base/api/state" -WebSession $sess -TimeoutSec 10
  if ($null -eq $state) { throw '/api/state returned nothing' }
  Write-Host ("/api/state OK, keys: " + (($state | Get-Member -MemberType NoteProperty | Select-Object -First 8 -ExpandProperty Name) -join ','))
  $homePage = Invoke-WebRequest -Uri "$base/" -WebSession $sess -UseBasicParsing -TimeoutSec 10 -MaximumRedirection 5
  # v1.7.6: النسخة الإنجليزية بقت جاية من القاموس (web/i18n.js)، فالصفحة المخدومة
  # فيها التسمية العربية بس. بنقراها من العنصر نفسه بنمط ASCII عشان ما نعتمدش على
  # ترميز الملف (Windows PowerShell بيقرا السكربت ANSI لو مفيش BOM).
  $labels = @([regex]::Matches($homePage.Content, 'id="updLabel"[^>]*>[^<]*?(\d+\.\d+\.\d+)') | ForEach-Object { $_.Groups[1].Value } | Select-Object -Unique)
  if ($labels.Count -eq 0) {
    $labels = @([regex]::Matches($homePage.Content, '(\d+\.\d+\.\d+)') | ForEach-Object { $_.Groups[1].Value } | Select-Object -Unique)
  }
  Write-Host ("footer version served by the running exe: " + ($labels -join ','))
  if ($labels.Count -ne 1) { throw 'footer version missing or inconsistent in the served page' }
  if ($ExpectVersion -and @($labels)[0] -ne $ExpectVersion) { throw "served footer $(@($labels)[0]) != expected $ExpectVersion" }
  # Use the same HTTP client and local TLS setup as the page checks above.
  $iconPath = [System.IO.Path]::GetTempFileName()
  try {
    Invoke-WebRequest -Uri "$base/favicon.ico" -UseBasicParsing -TimeoutSec 10 -OutFile $iconPath
    $icon = [System.IO.File]::ReadAllBytes($iconPath)
  } finally {
    Remove-Item -LiteralPath $iconPath -Force -ErrorAction SilentlyContinue
  }
  if ($icon.Length -lt 22 -or $icon[0] -ne 0 -or $icon[1] -ne 0 -or $icon[2] -ne 1 -or $icon[3] -ne 0 -or $icon[4] -lt 1) {
    throw 'the server did not serve a Windows icon'
  }
  Write-Host ("app icon bytes: " + $icon.Length)
  if ($isLauncher) {
    $tray = Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" | Where-Object { $_.CommandLine -like '*tray.ps1*' }
    if (-not $tray) { throw 'tray.ps1 process is not running' }
    Write-Host ("tray process pid: " + ($tray.ProcessId -join ','))

    $trayLog = Join-Path $DataDir 'logs\tray.log'
    $serverProcs = { @(Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'LanMonitoring*' -and $_.CommandLine -like '*--server*' }).Count }
    $trayProcs = { @(Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" | Where-Object { $_.CommandLine -like '*tray.ps1*' }).Count }
    if ($Mode -eq 'launcher') {
      # الخطوتين بيتكتبوا في نفس اللحظة تقريبًا، فلازم نستنى التانية كمان مش نقرأ مرة واحدة
      $seen = $false
      for ($i = 0; $i -lt 40; $i++) {
        if (Test-Path $trayLog) {
          $log = Get-Content $trayLog -Raw
          if ($log -match 'server answered, opening browser' -and $log -match 'browser open requested|cannot open browser') { $seen = $true; break }
        }
        Start-Sleep 1
      }
      if (-not $seen) { throw 'manual start: the browser-open step did not finish (see tray.log above)' }
      Write-Host 'manual start: browser-open step ran after the server answered'
      # a second start must not spawn another instance
      $s0 = & $serverProcs; $t0 = & $trayProcs
      $p2 = Start-Process -FilePath $Exe -PassThru
      if (-not $p2.WaitForExit(40000)) { throw 'second start did not exit by itself' }
      Start-Sleep 3
      $s1 = & $serverProcs; $t1 = & $trayProcs
      Write-Host "server procs before/after second start: $s0/$s1, tray procs: $t0/$t1"
      if ($s1 -ne $s0 -or $t1 -ne $t0) { throw 'second start spawned another instance' }
      $ll = Join-Path $DataDir 'logs\launcher.log'
      if (-not ((Test-Path $ll) -and ((Get-Content $ll -Raw) -match 'already running'))) { throw 'second start did not take the already-running path' }
      Write-Host 'second start: no new process, opened the running instance'
    } else {
      Start-Sleep 5
      $log = if (Test-Path $trayLog) { Get-Content $trayLog -Raw } else { '' }
      if ($log -match 'opening browser|browser open requested') { throw 'autostart opened a browser' }
      Write-Host 'autostart: server up, no browser opened'
    }
  }
} catch { $fail = $_.Exception.Message }

Write-Host '--- data dir ---'
Get-ChildItem -Recurse -ErrorAction SilentlyContinue $DataDir | ForEach-Object { Write-Host $_.FullName }
Write-Host '--- logs ---'
Get-ChildItem -Recurse -ErrorAction SilentlyContinue (Join-Path $DataDir 'logs') -Filter *.log | ForEach-Object { Write-Host "## $($_.Name)"; Get-Content $_.FullName -Tail 30 }
Get-Process | Where-Object { $_.MainWindowTitle } | ForEach-Object { Write-Host ("window: " + $_.ProcessName + ' | ' + $_.MainWindowTitle) }
Get-CimInstance Win32_Process | Where-Object { $_.Name -in 'LanMonitoring.exe','powershell.exe' } | ForEach-Object { Write-Host ("proc: " + $_.Name + ' ' + $_.CommandLine) }
if ($isLauncher) { & $Exe --stop; Start-Sleep 2 }
try { Clear-Old } catch { Write-Host ('cleanup: ' + $_.Exception.Message) }
if ($fail) { Write-Host "SMOKE FAILED: $fail"; exit 1 }
Write-Host 'SMOKE OK'
exit 0
