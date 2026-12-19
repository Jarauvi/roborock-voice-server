@echo off
setlocal
cd /d "%~dp0"
if not defined ROPSO_VENV_DIR set "ROPSO_VENV_DIR=%CD%\.venv"
if not exist "%ROPSO_VENV_DIR%\Scripts\python.exe" (
  if not defined ROPSO_BOOTSTRAP_PYTHON set "ROPSO_BOOTSTRAP_PYTHON=py -3.11"
  %ROPSO_BOOTSTRAP_PYTHON% -m venv "%ROPSO_VENV_DIR%" || exit /b 1
)
"%ROPSO_VENV_DIR%\Scripts\python.exe" -m pip install -r requirements.txt || exit /b 1
"%ROPSO_VENV_DIR%\Scripts\python.exe" server_setup.py %*
