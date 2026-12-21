@echo off
chcp 65001 >nul
setlocal EnableExtensions
REM Build Gemini Bridge Desktop release and NSIS installer.
REM Requirements: Rust toolchain, Node.js 22+, MSVC Build Tools, Windows SDK.
REM Usage: build-installer.bat [release | debug]

set "HERE=%~dp0"
set "DESKTOP=%HERE%..\src\desktop"
set "TARGET=%~1"
if "%TARGET%"=="" set "TARGET=release"

REM ---- MSVC toolchain paths: adjust these if building on another machine ----
set "VCROOT=C:\BuildTools\VC\Tools\MSVC"
set "SDKROOT=E:\Windows Kits\10"
set "SDKVER=10.0.26100.0"

set "MSVCVER="
for /d %%D in ("%VCROOT%\*") do if not defined MSVCVER set "MSVCVER=%%~nxD"
if not defined MSVCVER (
  echo ERROR: MSVC toolchain not found under %VCROOT%
  exit /b 1
)

set "PATH=%VCROOT%\%MSVCVER%\bin\Hostx64\x64;%SDKROOT%\bin\%SDKVER%\x64;%PATH%"
set "LIB=%VCROOT%\%MSVCVER%\lib\x64;%SDKROOT%\Lib\%SDKVER%\um\x64;%SDKROOT%\Lib\%SDKVER%\ucrt\x64"
set "INCLUDE=%VCROOT%\%MSVCVER%\include;%SDKROOT%\Include\%SDKVER%\um;%SDKROOT%\Include\%SDKVER%\ucrt;%SDKROOT%\Include\%SDKVER%\shared"

cd /d "%DESKTOP%"
if not exist node_modules (
  echo [1/2] Installing npm dependencies...
  call npm install
  if errorlevel 1 exit /b 1
)

echo [2/2] Running tauri build (%TARGET%)...
if /i "%TARGET%"=="debug" (
  call npx tauri build --debug
) else (
  call npx tauri build
)
if errorlevel 1 exit /b 1

echo.
echo Build complete. Installer:
dir /b "%DESKTOP%\src-tauri\target\release\bundle\nsis\*.exe" 2>nul
exit /b 0
