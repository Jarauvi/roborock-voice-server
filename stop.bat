@echo off
setlocal
cd /d "%~dp0"
if not defined ROBOROCK_VOICE_DATA_DIR set "ROBOROCK_VOICE_DATA_DIR=%CD%\data"
powershell -NoProfile -ExecutionPolicy Bypass -Command "foreach($name in @('monitor','api')){$pidfile=Join-Path $env:ROBOROCK_VOICE_DATA_DIR ('pids\'+$name+'.pid'); if(Test-Path $pidfile){$id=Get-Content $pidfile; Stop-Process -Id $id -ErrorAction SilentlyContinue; Remove-Item $pidfile -Force; Write-Output ('Stopped '+$name)}}"
