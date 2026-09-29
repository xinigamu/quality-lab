param([switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
$ready = $false
try { $ready = (Invoke-RestMethod 'http://127.0.0.1:8000/health' -TimeoutSec 4).status -eq 'ok' } catch { }
if (-not $ready) {
    & (Join-Path $PSScriptRoot 'Start-Local.ps1') -NoBrowser
}
if (-not $NoBrowser) { Start-Process 'http://127.0.0.1:8000/' }
Write-Host 'Quality Lab is ready: http://127.0.0.1:8000/'
