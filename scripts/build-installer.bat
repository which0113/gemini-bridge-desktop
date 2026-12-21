@echo off
chcp 65001 >nul
setlocal EnableExtensions
REM 构建 Gemini Bridge Desktop 发布版与 NSIS 安装包
REM 需要：Rust 工具链（cargo）、Node.js 22+、MSVC Build Tools（C++ 工作负载）与 Windows SDK
REM 用法：build-installer.bat

set "HERE=%~dp0"
set "DESKTOP=%HERE%..\src\desktop"
set "TARGET=%~1"
if "%TARGET%"=="" set "TARGET=release"

REM ---- 定位 MSVC 工具链（按需修改这两处路径）----
set "VCROOT=C:\BuildTools\VC\Tools\MSVC"
set "SDKROOT=E:\Windows Kits\10"
set "SDKVER=10.0.26100.0"

set "MSVCVER="
for /d %%D in ("%VCROOT%\*") do if not defined MSVCVER set "MSVCVER=%%~nxD"
if not defined MSVCVER (
  echo 错误：未找到 MSVC 工具链：%VCROOT%
  exit /b 1
)

set "PATH=%VCROOT%\%MSVCVER%\bin\Hostx64\x64;%SDKROOT%\bin\%SDKVER%\x64;%PATH%"
set "LIB=%VCROOT%\%MSVCVER%\lib\x64;%SDKROOT%\Lib\%SDKVER%\um\x64;%SDKROOT%\Lib\%SDKVER%\ucrt\x64"
set "INCLUDE=%VCROOT%\%MSVCVER%\include;%SDKROOT%\Include\%SDKVER%\um;%SDKROOT%\Include\%SDKVER%\ucrt;%SDKROOT%\Include\%SDKVER%\shared"

cd /d "%DESKTOP%"
if not exist node_modules (
  echo [1/2] 安装前端构建依赖...
  call npm install
  if errorlevel 1 exit /b 1
)

echo [2/2] 运行 tauri build ^(%TARGET%^)...
if /i "%TARGET%"=="debug" (
  call npx tauri build --debug
) else (
  call npx tauri build
)
if errorlevel 1 exit /b 1

echo.
echo 构建完成。安装包位于：%DESKTOP%\src-tauri\target\release\bundle\nsis\
dir /b "%DESKTOP%\src-tauri\target\release\bundle\nsis\*.exe" 2>nul
exit /b 0
