@echo off
rem NetWatch - disable auto-start with Windows.
chcp 65001 >nul
cd /d "%~dp0"
wscript "%~dp0startup-disable.vbs"
