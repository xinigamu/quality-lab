$ErrorActionPreference = 'Stop'
$entries = @()
foreach ($name in @('workbench-processes.json','demo-processes.json')) {
    $record = Join-Path $PSScriptRoot ('data\'+$name)
    if (Test-Path -LiteralPath $record) { $entries += @(Get-Content -Raw -LiteralPath $record | ConvertFrom-Json) }
}
if (-not $entries.Count) { Write-Host 'No recorded workbench processes.'; return }
$all = @(Get-CimInstance Win32_Process)
foreach ($entry in $entries) {
    $process = Get-Process -Id $entry.id -ErrorAction SilentlyContinue
    $recordedStart = ([datetime]$entry.start).ToUniversalTime()
    if ($process -and $null -ne $process.StartTime -and $process.StartTime.ToUniversalTime().Ticks -eq $recordedStart.Ticks) {
        $root = $all | Where-Object ProcessId -eq $entry.id
        if ($root.Name -notlike 'python*' -or $root.CommandLine -notmatch '-m\s+(uvicorn\s+platform_app\.api:create_app|platform_app\.worker)(\s|$)') {
            Write-Warning ('Skipped unexpected process '+$entry.id)
            continue
        }
        # Windows virtualenv launchers can have a Python child. Stop only a
        # verified direct child with exactly the same command, never broad names.
        foreach ($child in $all | Where-Object { $_.ParentProcessId -eq $entry.id -and $_.Name -like 'python*' -and $_.CommandLine -eq $root.CommandLine }) {
            $live = Get-Process -Id $child.ProcessId -ErrorAction SilentlyContinue
            if ($live -and $null -ne $live.StartTime -and [Math]::Abs($live.StartTime.ToUniversalTime().Ticks - ([datetime]$child.CreationDate).ToUniversalTime().Ticks) -lt 10000) {
                Stop-Process -Id $child.ProcessId -ErrorAction SilentlyContinue
            }
        }
        Stop-Process -Id $process.Id -ErrorAction SilentlyContinue
        $process.WaitForExit(5000) | Out-Null
        Write-Host ('Stopped workbench process ' + $process.Id)
    }
}
Write-Host 'Workbench data and evidence have been retained.'
