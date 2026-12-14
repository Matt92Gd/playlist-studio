@echo off
cd /d "%~dp0"
set "PY313=%LOCALAPPDATA%\Programs\Python\Python313\pythonw.exe"
if exist "%PY313%" (
  start "" "%PY313%" app.py %*
  exit /b 0
)
where pythonw >nul 2>nul
if %errorlevel%==0 (
  start "" pythonw app.py %*
) else (
  python app.py %*
)
