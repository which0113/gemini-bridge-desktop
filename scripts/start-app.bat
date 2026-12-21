@echo off
chcp 65001 >nul
setlocal
REM 启动 / 停止 / 查看 Gemini Bridge 桌面程序（无需管理员权限）
REM 用法：start-app.bat [start | stop | status | restart]

set "PYW=%LOCALAPPDATA%\GeminiBridge\install\venv\Scripts\pythonw.exe"
set "SRC=%~dp0..\src\desktop"
set "PIDFILE=%LOCALAPPDATA%\GeminiBridgeDesktop\app.pid"
set "ACTION=%~1"
if "%ACTION%"=="" set "ACTION=start"

if /i "%ACTION%"=="start" goto start
if /i "%ACTION%"=="stop" goto stop
if /i "%ACTION%"=="status" goto status
if /i "%ACTION%"=="restart" goto restart

echo 用法：start-app.bat [start ^| stop ^| status ^| restart]
exit /b 1

:start
call :running
if not errorlevel 1 (
  echo Gemini Bridge 已在运行（PID %PID%）。
  exit /b 0
)
if not exist "%PYW%" (
  echo 错误：未找到桌面程序解释器：%PYW%
  pause
  exit /b 1
)
start "" /D "%SRC%" "%PYW%" -m bridge_desktop
echo 已启动 Gemini Bridge。
exit /b 0

:stop
call :running
if errorlevel 1 (
  echo Gemini Bridge 未在运行。
  exit /b 0
)
taskkill /PID %PID% /F >nul 2>&1
if exist "%PIDFILE%" del /F /Q "%PIDFILE%" >nul 2>&1
echo 已停止 Gemini Bridge（PID %PID%）。
exit /b 0

:status
call :running
if errorlevel 1 (
  echo Gemini Bridge 未在运行。
  exit /b 1
)
echo Gemini Bridge 正在运行（PID %PID%）。
exit /b 0

:restart
call "%~f0" stop
timeout /t 1 /nobreak >nul
call "%~f0" start
exit /b %errorlevel%

:running
set "PID="
if not exist "%PIDFILE%" exit /b 1
set /p PID=<"%PIDFILE%"
if "%PID%"=="" exit /b 1
tasklist /FI "PID eq %PID%" /NH 2>nul | findstr /I "%PID%" >nul
if errorlevel 1 exit /b 1
exit /b 0
