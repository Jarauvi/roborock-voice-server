@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"
if not defined ROBOROCK_VOICE_VENV_DIR set "ROBOROCK_VOICE_VENV_DIR=%CD%\.venv"
if not defined ROBOROCK_VOICE_BOOTSTRAP_PYTHON set "ROBOROCK_VOICE_BOOTSTRAP_PYTHON=py -3.13"
set "PY=%ROBOROCK_VOICE_VENV_DIR%\Scripts\python.exe"
if exist "%PY%" (
  for /f %%V in ('"%PY%" -c "import sys; print(sys.version_info.major,sys.version_info.minor,sep=chr(46))"') do set "CURRENT_PYTHON=%%V"
  if not "!CURRENT_PYTHON!"=="3.13" (
    echo Upgrading existing virtual environment from Python !CURRENT_PYTHON! to 3.13.
    %ROBOROCK_VOICE_BOOTSTRAP_PYTHON% -m venv --upgrade "%ROBOROCK_VOICE_VENV_DIR%" || exit /b 1
  )
) else (
  if exist "%ROBOROCK_VOICE_VENV_DIR%" (
    echo Virtual environment path exists but has no Python executable.
    exit /b 1
  )
  %ROBOROCK_VOICE_BOOTSTRAP_PYTHON% -m venv "%ROBOROCK_VOICE_VENV_DIR%" || exit /b 1
)
"%PY%" -m pip install --upgrade --force-reinstall -r requirements.txt || exit /b 1
"%PY%" server_setup.py %*
