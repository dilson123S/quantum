param([switch]$TestCurrent)
$ErrorActionPreference = 'Stop'
$base = Join-Path $PSScriptRoot 'results'
$settings = Get-Content (Join-Path $base 'next-boot-check.json') -Raw | ConvertFrom-Json
$boot = (Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToUniversalTime()
if (!$TestCurrent -and $boot -le [DateTimeOffset]::Parse($settings.after_boot_utc).UtcDateTime) { return }
$filename = if ($TestCurrent) { 'startup-check-test.json' } else { 'startup-check.json' }
$target = Join-Path $base $filename
$deadline = [datetime]::UtcNow.AddMinutes(10)
do {
    $report = [ordered]@{boot_utc=$boot.ToString('o'); checked_utc=[datetime]::UtcNow.ToString('o'); current_session_test=[bool]$TestCurrent; passed=$false}
    try {
        $h = Get-Content (Join-Path $base 'observer.json') -Raw | ConvertFrom-Json
        $s = Get-Content (Join-Path $base 'supervision.json') -Raw | ConvertFrom-Json
        $workers = @(Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'")
        $execs = @($workers | Where-Object CommandLine -match '\s-m\s+evolution\.runner\s+demo\s*$')
        $parents = @($workers | Where-Object CommandLine -match '\s-m\s+evolution\.supervisor\s+logon\s*$')
        if ($TestCurrent) { $parents = @($workers | Where-Object CommandLine -match '\s-m\s+evolution\.supervisor\s+(serve|logon)\s*$') }
        $report.executor_count = $execs.Count
        if ($execs.Count -ne 1 -or $parents.Count -ne 1 -or $execs[0].ProcessId -ne $h.pid -or $s.executor_pid -ne $h.pid -or $execs[0].ParentProcessId -ne $parents[0].ProcessId -or $s.supervisor_pid -ne $parents[0].ProcessId) {throw 'Procesos o identidad del supervisor pendientes'}
        $report.executor_pid = $h.pid
        if ($h.mode -ne 'demo_autorizada' -or $h.connection -ne 'Deriv-Demo') {throw 'Conexion demo pendiente'}
        $soloGestion=($h.management_only -eq $true -and $h.entries_enabled -eq $false -and @($h.active_strategies).Count -eq 0 -and -not $h.four_demo_armed)
        $cuatro=($h.management_only -eq $false -and $h.four_demo_armed -eq $true -and
            (@($h.active_strategies | Sort-Object) -join ',') -ceq 'K0_GOLD,K0_NASDAQ,QI_NASDAQ,QI_SP500')
        if (-not ($soloGestion -or $cuatro)) {throw 'Modalidad sin verificar'}
        $report.active_strategies=@($h.active_strategies)
        $report.ready_sources=@($h.ready_sources)
        $report.entries_enabled=$h.entries_enabled
        $html = Get-Content (Join-Path $base 'dashboard.html') -Raw -Encoding UTF8
        $pattern = 'Heartbeat UTC</td><td>([^<]+)</td>'
        if ($html -notmatch $pattern) {throw 'El panel aún no muestra el heartbeat'}
        $report.dashboard_heartbeat = $Matches[1]
        if ($html -notmatch ("PID observado</td><td>"+$h.pid+"</td>") -or $html -notmatch 'demo_autorizada' -or $html -notmatch 'Deriv-Demo') {throw 'El panel aún no refleja el nuevo ejecutor'}
        foreach ($stamp in @($h.at_utc,$report.dashboard_heartbeat,$s.utc)) {
            if ($stamp -is [datetime]) { $t=$stamp.ToUniversalTime() }
            else { $t=[DateTimeOffset]::Parse([string]$stamp).UtcDateTime }
            $age=([datetime]::UtcNow-$t).TotalSeconds
            if ($age -lt 0 -or $age -gt 90 -or $t -lt $execs[0].CreationDate.ToUniversalTime() -or $t -lt $boot) {throw 'Heartbeat anterior al arranque o fuera de vigencia'}
        }
        Push-Location (Split-Path $PSScriptRoot)
        try {
            $check=@'
import sys,json,sqlite3,psutil
from contextlib import closing
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
from evolution import four_demo as f
import MetaTrader5 as m
p=Path(r'C:\Program Files\MetaTrader 5\terminal64.exe')
f.check(sum(Path(x.info['exe'] or '')==p for x in psutil.process_iter(['exe']))==1,'terminal')
f.check(m.initialize(path=str(p),timeout=5000),'conexion')
try:
    with closing(f.ro(f.live.LIVE_DB)) as c:
        c.row_factory=sqlite3.Row
        a=m.account_info()
        f.check(a and a.server=='Deriv-Demo' and a.trade_mode==m.ACCOUNT_TRADE_MODE_DEMO and str(a.login)==f.PIN,'demo')
        f.check(tuple(c.execute('select login,candidate from authority where id=1').fetchone())==(f.PIN,'evolution-b1-ne-v1'),'cuenta')
        h=f.read(f.demo.ROOT/'results/observer.json')
        f.check(h['pid']==int(sys.argv[1]) and h['connection']==a.server,'identidad')
        if sys.argv[2]=='True':
            f.identity(c,m)
            f.sources()
            gr=f.auth(c)
            f.check(gr and gr['since']==h['four_demo_since'] and gr['code']==h['four_demo_hash'] and gr['risk']==h['four_demo_limits'],'autorizacion')
            f.check(h['four_demo_armed'] is True and h['management_only'] is False and sorted(h['active_strategies'])==sorted(f.ARMS),'estrategias')
            src=h['demo_sources']
            f.check(set(src)==set(f.ARMS) and all(not v.get('error') for v in src.values()),'fuentes')
            f.check(sorted(k for k,v in src.items() if v['eligible'])==sorted(h['ready_sources']) and h['entries_enabled'] is bool(h['ready_sources']),'admision')
        else:
            f.check(h['management_only'] is True and h['entries_enabled'] is False and not h['active_strategies'] and not h.get('four_demo_armed'),'gestion')
finally:
    m.shutdown()
'@
            $check | & $settings.python -I -B -X utf8 - $h.pid $cuatro.ToString() 2>&1 | Out-Null
            if ($LASTEXITCODE -ne 0) {throw 'Identidad de MT5 sin confirmar'}
        } finally { Pop-Location }
        $report.passed=$true
        $report.connection=$h.connection
    } catch { $report.detail=$_.Exception.Message }
    if ($report.passed -or $TestCurrent -or [datetime]::UtcNow -ge $deadline) { break }
    Start-Sleep -Seconds 10
} while ($true)
$report | ConvertTo-Json | Set-Content -LiteralPath $target -Encoding UTF8
if (!$report.passed) {exit 1}
