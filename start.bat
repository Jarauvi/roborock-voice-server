@echo off
setlocal
cd /d "%~dp0"
if not defined ROBOROCK_VOICE_VENV_DIR set "ROBOROCK_VOICE_VENV_DIR=%CD%\.venv"
if not defined ROBOROCK_VOICE_DATA_DIR set "ROBOROCK_VOICE_DATA_DIR=%CD%\data"
set "PY=%ROBOROCK_VOICE_VENV_DIR%\Scripts\python.exe"
if not exist "%PY%" (echo Run setup.bat first.& exit /b 1)
if not exist "%ROBOROCK_VOICE_DATA_DIR%\pids" mkdir "%ROBOROCK_VOICE_DATA_DIR%\pids"
if not exist "%ROBOROCK_VOICE_DATA_DIR%\logs" mkdir "%ROBOROCK_VOICE_DATA_DIR%\logs"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$root=(Get-Location).Path; $py=$env:ROBOROCK_VOICE_VENV_DIR+'\Scripts\python.exe'; $data=$env:ROBOROCK_VOICE_DATA_DIR; foreach($item in @(@('api','--host','0.0.0.0','--port','8090'),@('monitor','--monitor'))){$name=$item[0]; $pidfile=Join-Path $data ('pids\'+$name+'.pid'); if(Test-Path $pidfile){$old=Get-Content $pidfile; if(Get-Process -Id $old -ErrorAction SilentlyContinue){Write-Output ($name+' already running'); continue}}; $args=@('-u',(Join-Path $root 'voice_service.py'))+$item[1..($item.Length-1)]; $proc=Start-Process -FilePath $py -ArgumentList $args -WorkingDirectory $root -RedirectStandardOutput (Join-Path $data ('logs\'+$name+'.log')) -RedirectStandardError (Join-Path $data ('logs\'+$name+'.err.log')) -PassThru -WindowStyle Hidden; Set-Content -Path $pidfile -Value $proc.Id; Write-Output ('Started '+$name+' PID '+$proc.Id)}"
