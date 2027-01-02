@echo off
chcp 65001 >nul
setlocal EnableExtensions
REM Build Gemini Bridge Desktop release or debug binaries and NSIS installer.
REM Requirements: Rust toolchain, Node.js 22+, MSVC Build Tools, Windows SDK.
REM Optional env overrides: GB_VCROOT, GB_SDKROOT, GB_SDKVER
REM Usage: build-installer.bat [release | debug]

set "HERE=%~dp0"
set "DESKTOP=%HERE%..\src\desktop"
set "TARGET=%~1"
if "%TARGET%"=="" set "TARGET=release"

if /i not "%TARGET%"=="release" if /i not "%TARGET%"=="debug" (
  echo ERROR: Invalid target "%TARGET%". Expected "release" or "debug".
  exit /b 1
)

REM ---- Discover MSVC Build Tools ----
set "VCROOT=%GB_VCROOT%"
if not defined VCROOT (
  set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
  if exist "%VSWHERE%" (
    for /f "usebackq delims=" %%I in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do (
      if exist "%%I\VC\Tools\MSVC" set "VCROOT=%%I\VC\Tools\MSVC"
    )
  )
)
if not defined VCROOT (
  for %%P in (
    "C:\BuildTools\VC\Tools\MSVC"
    "C:\Program Files\Microsoft Visual Studio\2022\BuildTools\VC\Tools\MSVC"
    "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Tools\MSVC"
    "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Tools\MSVC"
  ) do (
    if not defined VCROOT if exist "%%~P" set "VCROOT=%%~P"
  )
)

set "MSVCVER="
if defined VCROOT (
  for /f "delims=" %%D in ('dir /b /ad /o-n "%VCROOT%" 2^>nul') do if not defined MSVCVER set "MSVCVER=%%D"
)
if not defined MSVCVER (
  where link.exe >nul 2>&1
  if errorlevel 1 (
    echo ERROR: MSVC toolchain not found. Install Build Tools or set GB_VCROOT.
    exit /b 1
  )
)

REM ---- Discover Windows 10/11 SDK ----
set "SDKROOT=%GB_SDKROOT%"
if not defined SDKROOT (
  for %%S in (
    "%ProgramFiles(x86)%\Windows Kits\10"
    "%ProgramFiles%\Windows Kits\10"
    "E:\Windows Kits\10"
  ) do (
    if not defined SDKROOT if exist "%%~S\Include" set "SDKROOT=%%~S"
  )
)

set "SDKVER=%GB_SDKVER%"
if defined SDKROOT if not defined SDKVER (
  for /f "delims=" %%V in ('dir /b /ad /o-n "%SDKROOT%\Include\10.*" 2^>nul') do if not defined SDKVER set "SDKVER=%%V"
)

if defined MSVCVER if defined SDKROOT if defined SDKVER (
  set "PATH=%VCROOT%\%MSVCVER%\bin\Hostx64\x64;%SDKROOT%\bin\%SDKVER%\x64;%PATH%"
  set "LIB=%VCROOT%\%MSVCVER%\lib\x64;%SDKROOT%\Lib\%SDKVER%\um\x64;%SDKROOT%\Lib\%SDKVER%\ucrt\x64"
  set "INCLUDE=%VCROOT%\%MSVCVER%\include;%SDKROOT%\Include\%SDKVER%\um;%SDKROOT%\Include\%SDKVER%\ucrt;%SDKROOT%\Include\%SDKVER%\shared"
)

cd /d "%DESKTOP%"
if errorlevel 1 (
  echo ERROR: Failed to enter %DESKTOP%
  exit /b 1
)

if not exist node_modules (
  echo [1/2] Installing npm dependencies...
  if exist package-lock.json (
    call npm ci
  ) else (
    call npm install
  )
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
echo Build complete. Artifacts (%TARGET%):
dir /b "%DESKTOP%\src-tauri\target\%TARGET%\bundle\nsis\*.exe" 2>nul
dir /b "%DESKTOP%\src-tauri\target\%TARGET%\gemini-bridge-desktop.exe" 2>nul
exit /b 0
