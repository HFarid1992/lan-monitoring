# Static check: the built artifacts must carry python312.dll and the runtime DLLs it depends on.
param([Parameter(Mandatory)][string]$OneDirInternal, [Parameter(Mandatory)][string]$OneFileExe)
$ErrorActionPreference = 'Stop'
$need = @('python312.dll','vcruntime140.dll','vcruntime140_1.dll','ucrtbase.dll','libcrypto-3.dll','libssl-3.dll','_ctypes.pyd','_socket.pyd','tray.ps1','task.ps1','logo.png','lanmonitoring.ico','seed.json','web/index.html','web/login.html','web/i18n.js','certifi/cacert.pem')
$bad = $false
Write-Host "== onedir: $OneDirInternal"
$files = Get-ChildItem -Recurse -File $OneDirInternal | ForEach-Object { $_.FullName.Substring($OneDirInternal.Length).TrimStart('\','/').Replace('\','/') }
foreach ($n in $need) { if ($files -contains $n) { Write-Host "ok   $n" } else { Write-Host "MISSING $n"; $bad = $true } }
Write-Host "== onefile: $OneFileExe"
$list = ((python -m PyInstaller.utils.cliutils.archive_viewer -l -r $OneFileExe) -join "`n") -replace '\\\\','/' -replace '\\','/'
foreach ($n in $need) { if ($list.IndexOf("'$n'", [StringComparison]::OrdinalIgnoreCase) -ge 0) { Write-Host "ok   $n" } else { Write-Host "MISSING $n"; $bad = $true } }
if ($bad) { throw 'bundle is missing required files' }
Write-Host 'BUNDLE OK'
