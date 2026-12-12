# Version guard, run against BUILT artifacts (not the source tree).
# Every version label in the packaged web files must equal APP_VERSION, and APP_VERSION must equal the tag.
param(
  [Parameter(Mandatory)][string]$OneDirInternal,
  [Parameter(Mandatory)][string]$OneFileExe,
  [string]$Tag = ''
)
$ErrorActionPreference = 'Stop'
$ver = (Select-String -Path app.py -Pattern '^APP_VERSION\s*=\s*"([^"]+)"').Matches[0].Groups[1].Value
Write-Host "APP_VERSION = $ver"
$bad = $false
if ($Tag) {
  if ($Tag -ne "v$ver") { Write-Host "TAG MISMATCH: tag $Tag, APP_VERSION $ver"; $bad = $true } else { Write-Host "tag $Tag matches APP_VERSION" }
}
$pat = '(?:الإصدار|Version)\s+(\d+\.\d+\.\d+)'
function Check-Text($label, $text) {
  $m = [regex]::Matches($text, $pat)
  if ($m.Count -lt 2) { Write-Host "FAIL $label : expected the Arabic and English version labels, found $($m.Count)"; return $false }
  $ok = $true
  foreach ($x in $m) {
    if ($x.Groups[1].Value -ne $ver) { Write-Host "FAIL $label : '$($x.Value)' differs from $ver"; $ok = $false }
  }
  if ($ok) { Write-Host "ok   $label : $($m.Count) labels, all $ver" }
  return $ok
}
function Check-TextMin($label, $text, $min) {
  $m = [regex]::Matches($text, $pat)
  if ($m.Count -lt $min) { Write-Host "FAIL $label : expected at least $min version label(s), found $($m.Count)"; return $false }
  $ok = $true
  foreach ($x in $m) {
    if ($x.Groups[1].Value -ne $ver) { Write-Host "FAIL $label : '$($x.Value)' differs from $ver"; $ok = $false }
  }
  if ($ok) { Write-Host "ok   $label : $($m.Count) label(s), all $ver" }
  return $ok
}
$idx = Join-Path $OneDirInternal 'web/index.html'
$t = [IO.File]::ReadAllText($idx, [Text.Encoding]::UTF8)
if (-not (Check-Text "onedir web/index.html" $t)) { $bad = $true }
# v1.7.6: النص الإنجليزي في الصفحة بقى جاي من القاموس، فالحارس لازم يقراه كمان
# وإلا نسخة قديمة في web/i18n.js تعدي من غير ما حد ياخد باله.
$i18n = Join-Path $OneDirInternal 'web/i18n.js'
if (-not (Test-Path $i18n)) {
  Write-Host "FAIL web/i18n.js is missing from the bundle"
  $bad = $true
} else {
  $ti = [IO.File]::ReadAllText($i18n, [Text.Encoding]::UTF8)
  if (-not (Check-TextMin "onedir web/i18n.js" $ti 1)) { $bad = $true }
}
# onefile: extract web/index.html out of the archive itself
$py = @'
import sys
from PyInstaller.archive.readers import CArchiveReader
r = CArchiveReader(sys.argv[1])
for n in r.toc:
    if n.replace("\\", "/") == "web/index.html":
        open(sys.argv[2], "wb").write(r.extract(n)); break
else:
    sys.exit("web/index.html not in archive")
'@
$tmp = Join-Path $env:RUNNER_TEMP 'onefile-index.html'
$py | python - $OneFileExe $tmp
if ($LASTEXITCODE -ne 0) { throw 'could not extract web/index.html from the onefile archive' }
$t2 = [IO.File]::ReadAllText($tmp, [Text.Encoding]::UTF8)
if (-not (Check-Text "onefile web/index.html" $t2)) { $bad = $true }
# exe metadata
$fv = (Get-Item (Join-Path (Split-Path $OneDirInternal) 'LanMonitoring.exe')).VersionInfo.FileVersion
if ($fv -ne $ver) { Write-Host "FAIL exe FileVersion $fv differs from $ver"; $bad = $true } else { Write-Host "ok   exe FileVersion $fv" }
if ($bad) { throw 'version guard failed' }
Write-Host 'VERSION OK'
