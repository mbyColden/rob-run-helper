@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Setting up for the first time...
  py -3 -m venv .venv 2>nul || python -m venv .venv
  if not exist .venv\Scripts\python.exe (
    echo Could not create the Python environment. Install Python 3.10+ from python.org and tick "Add python.exe to PATH".
    pause
    exit /b 1
  )
  .venv\Scripts\python -m pip install --upgrade pip -q
)
rem quick no-op when everything is already installed; picks up new requirements after an update
.venv\Scripts\python -m pip install -r requirements.txt -q --disable-pip-version-check
.venv\Scripts\python -m robrun_helper %*
if errorlevel 1 pause
