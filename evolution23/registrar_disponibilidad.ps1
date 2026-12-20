$ErrorActionPreference='Stop'
$name='Quantum - Disponibilidad local'
if(Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue){throw 'La tarea ya existe'}
$user=[Security.Principal.WindowsIdentity]::GetCurrent().Name
$python=(Resolve-Path (Join-Path (Split-Path (Get-Command python.exe).Source -Parent) 'pythonw.exe')).Path
$script=(Resolve-Path (Join-Path $PSScriptRoot 'local_performance.py')).Path
$pilot=Join-Path $PSScriptRoot 'results\reports\local\actual.json'
if (!(Test-Path -LiteralPath $pilot)){throw 'Primero ejecutar local_performance.py --publicar'}
$principal=New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$action=New-ScheduledTaskAction -Execute $python -Argument ('-I -B "'+$script+'"') -WorkingDirectory $PSScriptRoot
$at=(Get-Date).Date.AddMinutes([Math]::Floor((Get-Date).TimeOfDay.TotalMinutes)).AddSeconds(35)
while ($at -le (Get-Date).AddSeconds(6)) {$at=$at.AddMinutes(1)}
$interval=New-ScheduledTaskTrigger -Once -At $at -RepetitionInterval (New-TimeSpan -Minutes 1)
$onlogin=New-ScheduledTaskTrigger -AtLogOn -User $user
$settings=New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Seconds 50)
Register-ScheduledTask -TaskName $name -Principal $principal -Action $action -Trigger @($interval,$onlogin) -Settings $settings -Description 'Seguimiento local de los libros y disponibilidad. Sin acceso de trading. No despierta el equipo.' | Select-Object TaskName,State
Start-ScheduledTask -TaskName $name
