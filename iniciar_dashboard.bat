@echo off
title QUANTUM COMMAND CENTER
cd /d %~dp0
powershell -NoProfile -Command "$t=Get-ScheduledTask -TaskName 'Quantum Command Center' -ErrorAction SilentlyContinue; if($t){Start-ScheduledTask -InputObject $t}else{Start-Process pythonw -ArgumentList '-B -m command_center.server' -WorkingDirectory (Get-Location) -WindowStyle Hidden}; for($i=0;$i -lt 20;$i++){try{if((Invoke-WebRequest -UseBasicParsing -TimeoutSec 1 http://127.0.0.1:8765/api/session).StatusCode -eq 200){Start-Process 'http://127.0.0.1:8765';exit 0}}catch{}; Start-Sleep -Milliseconds 500}; Write-Error 'El servidor local no ha respondido';exit 1"
if errorlevel 1 pause
