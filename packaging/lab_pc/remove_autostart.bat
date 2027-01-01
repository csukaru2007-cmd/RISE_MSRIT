@echo off
REM  Run as administrator. Stops RISE and removes the start-with-Windows task. Your data stays in C:\RISE\data.
schtasks /End /TN "RISE server"
schtasks /Delete /TN "RISE server" /F
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*run.py --server*' -or $_.CommandLine -like '*start_rise_server.bat*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
echo RISE will no longer start by itself. Your data is still in C:\RISE\data.
pause
