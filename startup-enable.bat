@echo off
rem NetWatch - enable auto-start with Windows (optional).
chcp 65001 >nul
cd /d "%~dp0"
wscript "%~dp0startup-enable.vbs"
