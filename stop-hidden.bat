@echo off
rem NetWatch - stop everything: the tray icon and the hidden app.
chcp 65001 >nul
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$n=0; Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe'\" -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -like '*app.py*' } | ForEach-Object { Write-Host ('Stopping app PID ' + $_.ProcessId); Stop-Process -Id $_.ProcessId -Force; $n++ }; Get-CimInstance Win32_Process -Filter \"Name='powershell.exe'\" -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -like '*tray.ps1*' } | ForEach-Object { Write-Host ('Stopping tray PID ' + $_.ProcessId); Stop-Process -Id $_.ProcessId -Force; $n++ }; if($n -eq 0){ Write-Host 'NetWatch was not running.' } else { Write-Host ('Stopped ' + $n + ' process(es).') }"
echo.
pause
