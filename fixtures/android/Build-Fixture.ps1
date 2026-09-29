param([string]$JavaHome = $env:JAVA_HOME)
$ErrorActionPreference = 'Stop'
$workspace = Split-Path (Split-Path (Split-Path $PSScriptRoot))
$tools = Join-Path $workspace 'android-tools'
if (-not $JavaHome) { $JavaHome = Join-Path $tools 'jdk-17' }
foreach ($exe in @('javac.exe', 'jlink.exe')) {
    if (-not (Test-Path (Join-Path $JavaHome "bin\$exe"))) { throw "A full JDK is required: missing $exe in $JavaHome" }
}
$env:JAVA_HOME = $JavaHome
$env:ANDROID_HOME = Join-Path $tools 'sdk'
$env:ANDROID_SDK_ROOT = $env:ANDROID_HOME
$env:GRADLE_USER_HOME = Join-Path $tools 'gradle-cache'
$env:ANDROID_USER_HOME = Join-Path $tools 'android-user'
$gradle = Join-Path $tools 'gradle-8.11.1\bin\gradle.bat'
if (-not (Test-Path $gradle)) { throw 'Run scripts/prepare_fixture_tools.py first.' }
Push-Location $PSScriptRoot
try {
    & $gradle --no-daemon --console=plain --max-workers=2 :app:assembleBuggyDebug :app:assembleFixedDebug
    if ($LASTEXITCODE -ne 0) { throw 'Fixture build failed.' }
    $out = Join-Path $workspace 'apks\quality-lab'
    New-Item -ItemType Directory -Path $out -Force | Out-Null
    foreach ($variant in @('buggy','fixed')) {
        $source = Join-Path $PSScriptRoot "app\build\outputs\apk\$variant\debug\app-$variant-debug.apk"
        Copy-Item -LiteralPath $source -Destination (Join-Path $out "quality-lab-$variant.apk")
    }
    Get-FileHash -Algorithm SHA256 -Path (Join-Path $out '*.apk')
} finally { Pop-Location }
