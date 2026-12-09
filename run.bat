@echo off
rem NetWatch - visible launcher (shows a console window; for debugging only).
rem The normal way to run NetWatch is start-hidden.vbs (no window at all).
rem Python is inside the python\ folder, so nothing has to be installed.
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"

if not exist "%~dp0python\python.exe" goto nopython
if not exist "%~dp0app.py" goto noapp

rem افتح المتصفح بعد 3 ثواني (عشان السيرفر يبقى قام)
start "" /min cmd /c "ping -n 4 127.0.0.1 >nul & start http://127.0.0.1:8080"

"%~dp0python\python.exe" "%~dp0app.py" --no-browser %*
goto done

:nopython
echo.
echo   python\python.exe مش موجود.
echo   فك ضغط الـ ZIP كله في فولدر الأول، ومتشغلهاش من جوّه الـ ZIP.
echo.
pause
exit /b 1

:noapp
echo.
echo   app.py مش موجود جنب run.bat. فك ضغط الـ ZIP كله من الأول.
echo.
pause
exit /b 1

:done
if errorlevel 1 pause
exit /b 0
