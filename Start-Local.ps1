param([switch]$NoBrowser, [switch]$NoWorker, [string]$WorkerId)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { $python = Join-Path (Split-Path $PSScriptRoot) '.venv\Scripts\python.exe' }
if (-not (Test-Path -LiteralPath $python)) { throw 'Create .venv and install requirements.lock.txt first.' }
$tools = Join-Path (Split-Path $PSScriptRoot) 'android-tools'
foreach ($dir in @((Join-Path $tools 'platform-tools'), (Join-Path $tools 'aapt2'))) {
    if (Test-Path -LiteralPath $dir) { $env:Path = $dir + ';' + $env:Path }
}
$sdk = if ($env:ANDROID_HOME) { $env:ANDROID_HOME } elseif ($env:ANDROID_SDK_ROOT) { $env:ANDROID_SDK_ROOT } else { Join-Path $env:LOCALAPPDATA 'Android\Sdk' }
if (Test-Path -LiteralPath (Join-Path $sdk 'platform-tools')) { $env:Path = (Join-Path $sdk 'platform-tools') + ';' + $env:Path }
if (Test-Path -LiteralPath (Join-Path $sdk 'build-tools')) {
    $build = Get-ChildItem -LiteralPath (Join-Path $sdk 'build-tools') -Directory | Sort-Object Name -Descending | Select-Object -First 1
    if ($build) { $env:Path = $build.FullName + ';' + $env:Path }
}
if (-not $NoWorker -and -not (Get-Command adb -ErrorAction SilentlyContinue)) { throw 'ADB missing. Set ANDROID_HOME or PATH; use -NoWorker for the API alone.' }
if (-not (Get-Command aapt2,aapt -ErrorAction SilentlyContinue)) { throw 'APK parser missing. Install Android Build Tools and set ANDROID_HOME or PATH.' }
$listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback,8000)
try { $listener.Start() } catch { throw 'Port 8000 is occupied. Inspect the existing service first.' } finally { $listener.Stop() }
$data = Join-Path $PSScriptRoot 'data'
New-Item -ItemType Directory -Path $data -Force | Out-Null
$configPath = Join-Path $data 'local-config.json'
if (-not (Test-Path -LiteralPath $configPath)) {
    $legacy = Join-Path $data 'demo-config.json'
    if (Test-Path -LiteralPath $legacy) { Copy-Item -LiteralPath $legacy -Destination $configPath }
    else { @{admin_token=(& $python -c 'import secrets;print(secrets.token_urlsafe(32))');worker_token=(& $python -c 'import secrets;print(secrets.token_urlsafe(32))')} | ConvertTo-Json | Set-Content -LiteralPath $configPath -Encoding utf8 }
}
$config = Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json
if (-not $WorkerId) { $WorkerId = if ($config.worker_id) { $config.worker_id } else { $env:COMPUTERNAME } }
if ($WorkerId -notmatch '^[\w.-]+$') { throw 'Use a WorkerId containing letters, numbers, dot, underscore or hyphen.' }
$config | Add-Member -NotePropertyName worker_id -NotePropertyValue $WorkerId -Force
$config | ConvertTo-Json | Set-Content -LiteralPath $configPath -Encoding utf8
$env:ADMIN_TOKEN=$config.admin_token; $env:WORKER_TOKEN=$config.worker_token
$env:PLATFORM_MODE='local'; $env:DEMO_MODE='0'; $env:PYTHONUTF8='1'; $env:PYTHONUNBUFFERED='1'
$env:DATABASE_URL='sqlite:///' + (Join-Path $data 'platform.sqlite3').Replace('\','/')
$env:STORAGE_DIR=$data; $env:WORKER_DATA_DIR=Join-Path $data 'worker'; $env:PLATFORM_URL='http://127.0.0.1:8000'
& $python -c 'from sqlalchemy import create_engine;from platform_app.config import Settings;from platform_app.migrate import ensure_database;ensure_database(create_engine(Settings().database_url))'
if ($LASTEXITCODE -ne 0) { throw 'Database check failed. Services are stopped. Run: python -m platform_app.migrate ; then start again.' }
$api=$null; $worker=$null
try {
    $api=Start-Process -FilePath $python -ArgumentList '-m','uvicorn','platform_app.api:create_app','--factory','--host','127.0.0.1','--port','8000' -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $data 'api.log') -RedirectStandardError (Join-Path $data 'api.err.log')
    $ready=$false
    for($i=0;$i -lt 30;$i++){try{if((Invoke-RestMethod 'http://127.0.0.1:8000/health' -TimeoutSec 2).status -eq 'ok'){$ready=$true;break}}catch{Start-Sleep -Seconds 1}}
    if(-not $ready){throw 'API startup failed. Inspect data/api.err.log.'}
    $processes=@(@{id=$api.Id;start=$api.StartTime.ToUniversalTime().ToString('o')})
    if(-not $NoWorker){
        $worker=Start-Process -FilePath $python -ArgumentList '-m','platform_app.worker','--id',$WorkerId -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $data 'real-worker.log') -RedirectStandardError (Join-Path $data 'real-worker.err.log')
        $processes+=@{id=$worker.Id;start=$worker.StartTime.ToUniversalTime().ToString('o')}
    }
    $processes|ConvertTo-Json|Set-Content -LiteralPath (Join-Path $data 'workbench-processes.json') -Encoding utf8
    Write-Host 'Quality Lab: http://127.0.0.1:8000/ (local mode; no demo jobs submitted)'
    Write-Host ('Login token file: '+$configPath)
    if(-not $NoBrowser){Start-Process 'http://127.0.0.1:8000/'}
}catch{
    if($worker){Stop-Process -Id $worker.Id -ErrorAction SilentlyContinue}
    if($api){Stop-Process -Id $api.Id -ErrorAction SilentlyContinue}
    throw
}
