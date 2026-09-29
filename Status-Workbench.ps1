param([switch]$Json)
$ErrorActionPreference = 'Stop'
$status = [ordered]@{ url='http://127.0.0.1:8000/'; api='offline'; message=''; processes=@(); devices=@() }
try {
    $health = Invoke-RestMethod 'http://127.0.0.1:8000/health' -TimeoutSec 4
    $status.api = $health.status
} catch { $status.message = $_.Exception.Message }
$record = Join-Path $PSScriptRoot 'data\workbench-processes.json'
if (-not (Test-Path -LiteralPath $record)) { $record = Join-Path $PSScriptRoot 'data\workbench-processes.json'
if (-not (Test-Path -LiteralPath $record)) { $record = Join-Path $PSScriptRoot 'data\demo-processes.json' } }
if (Test-Path -LiteralPath $record) {
    foreach ($entry in @(Get-Content -Raw -LiteralPath $record | ConvertFrom-Json)) {
        $process = Get-Process -Id $entry.id -ErrorAction SilentlyContinue
        $matched = $process -and $process.StartTime.ToUniversalTime().Ticks -eq ([datetime]$entry.start).ToUniversalTime().Ticks
        $status.processes += @{id=$entry.id; recorded_process_running=[bool]$matched}
    }
}
$configFile = Join-Path $PSScriptRoot 'data\local-config.json'
if (-not (Test-Path -LiteralPath $configFile)) { $configFile = Join-Path $PSScriptRoot 'data\local-config.json'
if (-not (Test-Path -LiteralPath $configFile)) { $configFile = Join-Path $PSScriptRoot 'data\demo-config.json' } }
if ($status.api -eq 'ok' -and (Test-Path -LiteralPath $configFile)) {
    try {
        $config = Get-Content -Raw -LiteralPath $configFile | ConvertFrom-Json
        $headers = @{Authorization='Bearer '+$config.admin_token}
        $devices = Invoke-RestMethod 'http://127.0.0.1:8000/api/devices' -Headers $headers -TimeoutSec 4
        $status.devices = @($devices | Select-Object model,online,connection_status,status_reason,busy_run_id)
    } catch { $status.message = 'API is reachable; authenticated diagnostics failed. Check the local configuration.' }
}
if ($Json) { $status | ConvertTo-Json -Depth 5 }
else {
    Write-Host ('Quality Lab: '+$status.url+' / API: '+$status.api)
    if ($status.message) { Write-Host $status.message }
    $status.processes | ForEach-Object { [pscustomobject]$_ } | Format-Table
    $status.devices | Format-Table -Wrap
    if ($status.api -ne 'ok') { Write-Host 'Restore with: .\Open-Workbench.ps1' }
}
