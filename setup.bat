@echo off
setlocal
cd /d "%~dp0"
if not defined ROBOROCK_VOICE_VENV_DIR set "ROBOROCK_VOICE_VENV_DIR=%CD%\.venv"
if not exist "%ROBOROCK_VOICE_VENV_DIR%\Scripts\python.exe" (
  if not defined ROBOROCK_VOICE_BOOTSTRAP_PYTHON set "ROBOROCK_VOICE_BOOTSTRAP_PYTHON=py -3.11"
  %ROBOROCK_VOICE_BOOTSTRAP_PYTHON% -m venv "%ROBOROCK_VOICE_VENV_DIR%" || exit /b 1
)
"%ROBOROCK_VOICE_VENV_DIR%\Scripts\python.exe" -m pip install -r requirements.txt || exit /b 1
"%ROBOROCK_VOICE_VENV_DIR%\Scripts\python.exe" server_setup.py %*
