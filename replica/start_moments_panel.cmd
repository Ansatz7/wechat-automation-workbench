@echo off
cd /d "%~dp0"
rem 如需 Tailscale，请在外部设置 MOMENTS_TAILSCALE_ORIGIN 为自己的 HTTPS 地址。
"..\.venv\Scripts\python.exe" -m moments_panel.server
if errorlevel 1 pause
