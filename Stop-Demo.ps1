$ErrorActionPreference = 'Stop'
$record = Join-Path $PSScriptRoot 'data\workbench-processes.json'
if (-not (Test-Path -LiteralPath $record)) { $record = Join-Path $PSScriptRoot 'data\demo-processes.json' }
if (-not (Test-Path -LiteralPath $record)) { Write-Host 'No recorded demo processes.'; exit }
$all = @(Get-CimInstance Win32_Process)
foreach ($entry in (Get-Content -Raw -LiteralPath $record | ConvertFrom-Json)) {
    $process = Get-Process -Id $entry.id -ErrorAction SilentlyContinue
    $recordedStart = ([datetime]$entry.start).ToUniversalTime()
    if ($process -and $process.StartTime.ToUniversalTime().Ticks -eq $recordedStart.Ticks) {
        $root = $all | Where-Object ProcessId -eq $entry.id
        if ($root.Name -notlike 'python*' -or $root.CommandLine -notmatch '-m\s+(uvicorn\s+platform_app\.api:create_app|platform_app\.worker)(\s|$)') {
            Write-Warning ('Skipped unexpected process '+$entry.id)
            continue
        }
        # Windows virtualenv launchers can have a Python child. Stop only a
        # verified direct child with exactly the same command, never broad names.
        foreach ($child in $all | Where-Object { $_.ParentProcessId -eq $entry.id -and $_.Name -like 'python*' -and $_.CommandLine -eq $root.CommandLine }) {
            $live = Get-Process -Id $child.ProcessId -ErrorAction SilentlyContinue
            if ($live -and [Math]::Abs($live.StartTime.ToUniversalTime().Ticks - ([datetime]$child.CreationDate).ToUniversalTime().Ticks) -lt 10000) {
                Stop-Process -Id $child.ProcessId -ErrorAction SilentlyContinue
            }
        }
        Stop-Process -Id $process.Id -ErrorAction SilentlyContinue
        $process.WaitForExit(5000) | Out-Null
        Write-Host ('Stopped demo process ' + $process.Id)
    }
}
Write-Host 'Demo data and evidence have been retained.'
