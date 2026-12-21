@echo off
chcp 65001 >nul
setlocal
REM 启动/停止灵动岛，不需要管理员权限。

set "PYW=%LOCALAPPDATA%\GeminiBridge\install\venv\Scripts\pythonw.exe"
set "SRC=%~dp0..\src\desktop"

if "%1"=="stop" (
  echo 正在停止灵动岛...
  taskkill /F /IM pythonw.exe /FI "WINDOWTITLE eq bridge_desktop*" >nul 2>&1
  echo 已停止。
  exit /b 0
)

if not exist "%PYW%" (
  echo 错误：未找到后端 venv：%PYW%
  pause
  exit /b 1
)

echo 正在从 %SRC% 启动灵动岛
start "" /D "%SRC%" "%PYW%" -m bridge_desktop %*
exit /b 0
