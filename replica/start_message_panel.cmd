@echo off
cd /d "%~dp0"
"..\.venv\Scripts\python.exe" -m message_panel.server --open
if errorlevel 1 pause
