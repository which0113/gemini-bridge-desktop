@echo off
chcp 65001 >nul
setlocal
REM Verify services, local port 47645, and optional public HTTPS origin.
REM Usage: verify.bat [https://your-domain.example]
REM Or set GB_PUBLIC_ORIGIN=https://your-domain.example

set "ORIGIN=%~1"
if "%ORIGIN%"=="" set "ORIGIN=%GB_PUBLIC_ORIGIN%"
if "%ORIGIN%"=="" set "ORIGIN=http://127.0.0.1:47645"
if "%ORIGIN:~-1%"=="/" set "ORIGIN=%ORIGIN:~0,-1%"

echo === Services ===
sc query GeminiBridgeMCPService | findstr STATE
sc query GeminiBridgeCFService | findstr STATE

echo.
echo === Port 47645 ===
netstat -ano | findstr ":47645" | findstr LISTENING

echo.
echo === Endpoints (%ORIGIN%) ===
curl -s -o NUL -w "mcp: %%{http_code}\n" --max-time 15 "%ORIGIN%/mcp"
curl -s -o NUL -w "oauth: %%{http_code}\n" --max-time 15 "%ORIGIN%/.well-known/oauth-authorization-server"

echo.
echo Expected: both services RUNNING, port LISTENING, mcp=405 (or 401), oauth=200.
echo Tip: pass your public HTTPS origin as arg 1 or GB_PUBLIC_ORIGIN to verify the tunnel externally.
pause
