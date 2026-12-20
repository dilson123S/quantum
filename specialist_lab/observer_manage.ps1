param([ValidateSet("start","stop","status")][string]$Action="status")
$ErrorActionPreference="Stop"
$observerRoot=Split-Path $PSScriptRoot
$observerData=Join-Path $PSScriptRoot "prospective"
$stopRequest=Join-Path $observerData "stop.request"
if ($Action -eq "stop") {
    [IO.File]::WriteAllText($stopRequest,[DateTime]::UtcNow.ToString("o"))
    return
}
if ($Action -eq "start") {
    $binary=(Get-Command pythonw.exe).Source
    $arguments="-B -m specialist_lab.observer_supervisor serve"
    if (Test-Path -LiteralPath $stopRequest) { Remove-Item -LiteralPath $stopRequest }
    $shortcutPath=Join-Path ([Environment]::GetFolderPath("Startup")) "Quantum Specialist Shadow.lnk"
    $shell=New-Object -ComObject WScript.Shell
    $shortcut=$shell.CreateShortcut($shortcutPath)
    $shortcut.TargetPath=$binary
    $shortcut.Arguments=$arguments
    $shortcut.WorkingDirectory=$observerRoot
    $shortcut.Description="Observación hipotética Quantum Specialist"
    $shortcut.Save()
    $current=@(Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
        Where-Object CommandLine -match '\s-m\s+specialist_lab\.observer_supervisor\s+serve\s*$')
    if (!$current.Count) {
        $line='"'+$binary+'" '+$arguments
        $created=Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
            CommandLine=$line; CurrentDirectory=$observerRoot
        }
        if ($created.ReturnValue -ne 0) { throw "No se pudo iniciar el supervisor especialista: $($created.ReturnValue)" }
    }
}
foreach ($name in @("supervision.json","observer.json")) {
    $p=Join-Path $observerData $name
    if (Test-Path -LiteralPath $p) { Get-Content -LiteralPath $p -Raw }
}
