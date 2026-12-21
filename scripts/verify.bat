@echo off
chcp 65001 >nul
setlocal
REM 验证整条链路：服务、端口、隧道、公网端点。

echo === 服务状态 ===
sc query GeminiBridgeMCPService | findstr STATE
sc query GeminiBridgeCFService | findstr STATE

echo.
echo === 端口 47645 ===
netstat -ano | findstr ":47645" | findstr LISTENING

echo.
echo === 公网端点 ===
curl -s -o NUL -w "mcp: %%{http_code}\n" --max-time 15 https://gemini.which.us.ci/mcp
curl -s -o NUL -w "oauth: %%{http_code}\n" --max-time 15 https://gemini.which.us.ci/.well-known/oauth-authorization-server

echo.
echo 预期：两个服务均 RUNNING、端口 LISTENING、mcp=405、oauth=200。
pause
