@echo off
REM  Run this ONCE as administrator (right-click > Run as administrator).
REM  It makes RISE start by itself every time the lab PC is switched on, even before anyone logs in.
REM  It changes NO network or firewall setting.
schtasks /Create /TN "RISE server" /TR "\"C:\RISE\app\packaging\lab_pc\start_rise_server.bat\"" /SC ONSTART /RU SYSTEM /RL HIGHEST /F
if errorlevel 1 (
  echo.
  echo Could not create the task. Right-click this file and choose "Run as administrator".
  pause
  exit /b 1
)
schtasks /Run /TN "RISE server"
echo.
echo Done. RISE is starting now and will start by itself whenever this PC is switched on.
echo Check it: open http://localhost:8080 in a browser on this PC.
pause
