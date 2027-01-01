@echo off
REM ---------------------------------------------------------------------------
REM  RISE on the lab PC: starts RISE for everyone on the college network (port 8080).
REM  The "RISE server" task runs this when Windows starts (install_autostart.bat).
REM  If RISE ever stops, it starts again after 10 seconds.
REM ---------------------------------------------------------------------------
set RISE_HOME=C:\RISE
set RISE_DATA_DIR=%RISE_HOME%\data
REM  Daily backup folder. Best OUTSIDE this PC's C: drive: a pen drive (E:\RISE_backups),
REM  another drive, or a OneDrive folder (C:\Users\ADMIN\OneDrive\RISE_backups).
if "%RISE_BACKUP_DIR%"=="" set RISE_BACKUP_DIR=%RISE_HOME%\backups
set RISE_PORT=8080

if not exist "%RISE_DATA_DIR%" mkdir "%RISE_DATA_DIR%"
cd /d "%RISE_HOME%\app"
:again
echo %date% %time%  RISE starting >> "%RISE_DATA_DIR%\server_log.txt"
"%RISE_HOME%\venv\Scripts\python.exe" run.py --server >> "%RISE_DATA_DIR%\server_log.txt" 2>&1
echo %date% %time%  RISE stopped, starting again in 10 seconds >> "%RISE_DATA_DIR%\server_log.txt"
timeout /t 10 /nobreak > nul
goto again
