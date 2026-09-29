param([switch]$NoBrowser, [switch]$RealDevice, [string]$RealWorkerId = $env:COMPUTERNAME)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
# Workspace-local Android tools, without changing the machine-wide PATH.
$androidTools = Join-Path (Split-Path $PSScriptRoot) 'android-tools'
foreach ($folder in @('platform-tools', 'aapt2')) {
    $toolPath = Join-Path $androidTools $folder
    if (Test-Path -LiteralPath $toolPath) { $env:Path = $toolPath + ';' + $env:Path }
}
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { $python = Join-Path (Split-Path $PSScriptRoot) '.venv\Scripts\python.exe' }
if (-not (Test-Path -LiteralPath $python)) { throw 'Create a .venv and install requirements.lock.txt first. See README.md.' }
$data = Join-Path $PSScriptRoot 'data'
New-Item -ItemType Directory -Path $data -Force | Out-Null
$configFile = Join-Path $data 'demo-config.json'
if (-not (Test-Path -LiteralPath $configFile)) {
    $config = @{ admin_token = (& $python -c "import secrets; print(secrets.token_urlsafe(32))"); worker_token = (& $python -c "import secrets; print(secrets.token_urlsafe(32))") }
    $config | ConvertTo-Json | Set-Content -LiteralPath $configFile -Encoding utf8
}
$config = Get-Content -Raw -LiteralPath $configFile | ConvertFrom-Json
$env:ADMIN_TOKEN = $config.admin_token
$env:WORKER_TOKEN = $config.worker_token
$env:DEMO_MODE = '1'
$env:DATABASE_URL = 'sqlite:///' + (Join-Path $data 'platform.sqlite3').Replace('\','/')
$env:STORAGE_DIR = $data
$env:WORKER_DATA_DIR = Join-Path $data 'worker'
$env:WORKER_ID = 'demo-local'
$env:PYTHONUTF8 = '1'
$env:PYTHONUNBUFFERED = '1'
# Do not accidentally connect to an unrelated process already listening on this port.
$listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 8000)
try { $listener.Start() } catch { throw 'Port 8000 is already in use. Stop the previous demo before starting another.' } finally { $listener.Stop() }
$api = Start-Process -FilePath $python -ArgumentList '-m','uvicorn','platform_app.api:create_app','--factory','--host','127.0.0.1','--port','8000' -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $data 'api.log') -RedirectStandardError (Join-Path $data 'api.err.log')
$worker = $null
$realWorker = $null
try {
    $ready = $false
    for ($i=0; $i -lt 30; $i++) {
        try { $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/health' -TimeoutSec 2; if ($health.status -eq 'ok') { $ready=$true; break } } catch { Start-Sleep -Seconds 1 }
    }
    if (-not $ready) { throw 'API startup timed out. Check data/api.err.log.' }
    $worker = Start-Process -FilePath $python -ArgumentList '-m','platform_app.worker','--demo' -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $data 'worker.log') -RedirectStandardError (Join-Path $data 'worker.err.log')
    $processes = @(@{id=$api.Id;start=$api.StartTime.ToUniversalTime().ToString('o')},@{id=$worker.Id;start=$worker.StartTime.ToUniversalTime().ToString('o')})
    if ($RealDevice) {
        if ($RealWorkerId -notmatch '^[\w.-]+$') { throw 'Invalid real Worker id.' }
        $realWorker = Start-Process -FilePath $python -ArgumentList '-m','platform_app.worker','--id',$RealWorkerId -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $data 'real-worker.log') -RedirectStandardError (Join-Path $data 'real-worker.err.log')
        $processes += @{id=$realWorker.Id;start=$realWorker.StartTime.ToUniversalTime().ToString('o')}
    }
    $processes | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $data 'demo-processes.json')
    & $python scripts/seed_demo.py
    if ($LASTEXITCODE -ne 0) { throw 'Demo seed failed; inspect worker log.' }
    Write-Host 'Quality Lab: http://127.0.0.1:8000'
    Write-Host ('Admin token is stored locally in: ' + $configFile)
    Write-Host 'Stop with: .\Stop-Demo.ps1'
    if (-not $NoBrowser) { Start-Process 'http://127.0.0.1:8000' }
} catch {
    if ($realWorker) { Stop-Process -Id $realWorker.Id -ErrorAction SilentlyContinue }
    if ($worker) { Stop-Process -Id $worker.Id -ErrorAction SilentlyContinue }
    Stop-Process -Id $api.Id -ErrorAction SilentlyContinue
    throw
}
