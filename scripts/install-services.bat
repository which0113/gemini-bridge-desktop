@echo off
chcp 65001 >nul
setlocal
REM 安装两个 Windows 服务，必须以管理员身份运行。

set "BASE=%LOCALAPPDATA%\GeminiBridge"
set "WINSW=%BASE%\winsw\GeminiBridgeMCPService.exe"
set "CF=%BASE%\install\bin\cloudflared.exe"

net session >nul 2>&1
if errorlevel 1 (
  echo 错误：请以管理员身份运行本脚本。
  pause
  exit /b 1
)

echo [1/2] 安装 MCP 服务...
sc query GeminiBridgeMCPService >nul 2>&1
if errorlevel 1 (
  "%WINSW%" install
  if errorlevel 1 goto fail
) else (
  echo   已安装，跳过
)

echo [2/2] 安装 cloudflared 隧道服务...
sc query GeminiBridgeCFService >nul 2>&1
if errorlevel 1 (
  sc create GeminiBridgeCFService binPath= "\"%CF%\" tunnel run --token-file C:/ProgramData/cloudflared/token" start= auto DisplayName= "Gemini-Bridge Cloudflare Service"
  if errorlevel 1 goto fail
) else (
  echo   已安装，跳过
)

echo 启动服务...
sc start GeminiBridgeMCPService >nul 2>&1
sc start GeminiBridgeCFService >nul 2>&1
echo 完成。运行 scripts\verify.bat 检查。
pause
exit /b 0

:fail
echo 错误：安装失败。
pause
exit /b 1
