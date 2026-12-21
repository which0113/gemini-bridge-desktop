@echo off
chcp 65001 >nul
setlocal EnableExtensions
REM 启动 / 停止 / 查看 Gemini Bridge Desktop（Tauri 2 + WebView2，无需管理员权限）
REM 用法：start-app.bat [start | start-minimized | stop | status | restart]

set "ACTION=%~1"
if "%ACTION%"=="" set "ACTION=start"

if /i "%ACTION%"=="start" goto start
if /i "%ACTION%"=="start-minimized" goto startmin
if /i "%ACTION%"=="stop" goto stop
if /i "%ACTION%"=="status" goto status
if /i "%ACTION%"=="restart" goto restart

echo 用法：start-app.bat [start ^| start-minimized ^| stop ^| status ^| restart]
exit /b 1

:start
call :find_exe
if errorlevel 1 goto noexe
call :running
if not errorlevel 1 (
  REM 单实例：再次启动会把已打开的窗口唤到前台
  start "" "%EXE%"
  echo Gemini Bridge 已在运行，已尝试唤到前台。
  exit /b 0
)
start "" /D "%~dp0.." "%EXE%"
echo 已启动 Gemini Bridge：%EXE%
exit /b 0

:startmin
call :find_exe
if errorlevel 1 goto noexe
call :running
if not errorlevel 1 (
  echo Gemini Bridge 已在运行。
  exit /b 0
)
start "" /D "%~dp0.." "%EXE%" --minimized
echo 已最小化启动 Gemini Bridge：%EXE%
exit /b 0

:stop
call :running
if errorlevel 1 (
  echo Gemini Bridge 未在运行。
  exit /b 0
)
taskkill /IM gemini-bridge-desktop.exe /F >nul 2>&1
taskkill /IM "Gemini Bridge.exe" /F >nul 2>&1
echo 已停止 Gemini Bridge。
exit /b 0

:status
call :running
if errorlevel 1 (
  echo Gemini Bridge 未在运行。
  exit /b 1
)
echo Gemini Bridge 正在运行。
exit /b 0

:restart
call "%~f0" stop
timeout /t 1 /nobreak >nul
call "%~f0" start
exit /b %errorlevel%

:noexe
echo 错误：未找到 Gemini Bridge 可执行文件。
echo   请先安装安装包，或在 src\desktop 下执行 npm run build 生成发布版。
exit /b 1

:running
tasklist /FI "IMAGENAME eq gemini-bridge-desktop.exe" /NH 2>nul | findstr /I "gemini-bridge-desktop.exe" >nul
if not errorlevel 1 exit /b 0
tasklist /FI "IMAGENAME eq Gemini Bridge.exe" /NH 2>nul | findstr /I "Gemini Bridge.exe" >nul
if not errorlevel 1 exit /b 0
exit /b 1

:find_exe
set "EXE="
for %%P in (
  "%LOCALAPPDATA%\Gemini Bridge\gemini-bridge-desktop.exe"
  "%LOCALAPPDATA%\Programs\Gemini Bridge\gemini-bridge-desktop.exe"
  "%LOCALAPPDATA%\Program Files\Gemini Bridge\gemini-bridge-desktop.exe"
  "%PROGRAMFILES%\Gemini Bridge\gemini-bridge-desktop.exe"
  "%~dp0..\src\desktop\src-tauri\target\release\gemini-bridge-desktop.exe"
  "%~dp0..\src\desktop\src-tauri\target\release\Gemini Bridge.exe"
  "%~dp0..\src\desktop\src-tauri\target\debug\gemini-bridge-desktop.exe"
) do (
  if not defined EXE if exist "%%~P" set "EXE=%%~P"
)
if not defined EXE exit /b 1
exit /b 0
