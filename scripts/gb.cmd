@echo off
setlocal
set PYTHONUTF8=1
where python >nul 2>nul
if %errorlevel%==0 (
  python "%~dp0gb.py" %*
  exit /b %errorlevel%
)
py -3 "%~dp0gb.py" %*
exit /b %errorlevel%
