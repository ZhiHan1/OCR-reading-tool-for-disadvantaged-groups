# QML (Win11 Fluent) build entry: actual logic lives in build_web.py.
#   .\build_qml.ps1               full build + self-test
#   .\build_qml.ps1 -NoCuda       CPU-only build (saves CUDA runtime)
#   .\build_qml.ps1 -SkipTests    build only
#   .\build_qml.ps1 -SyncModels   copy local external models into output
#   .\build_qml.ps1 -Tag nightly  custom output name suffix
param(
    [switch]$NoCuda,
    [switch]$SkipTests,
    [switch]$SyncModels,
    [string]$Tag = ''
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$arguments = @((Join-Path $root 'build_web.py'), '--ui', 'qml')
if ($NoCuda) { $arguments += '--no-cuda' }
if ($SkipTests) { $arguments += '--skip-tests' }
if ($SyncModels) { $arguments += '--sync-models' }
if ($Tag) { $arguments += @('--tag', $Tag) }
Push-Location $root
try {
    $env:PYTHONIOENCODING = 'utf-8'
    py -3.14 @arguments
    if ($LASTEXITCODE -ne 0) { throw "build_web.py exited with $LASTEXITCODE" }
} finally { Pop-Location }
