$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

# Python 3.14 is required: llama-cpp-python (local GGUF translation) is installed there only.
$hasPython = $false
try {
    & py -3.14 -c "import sys" 2>$null | Out-Null
    $hasPython = ($LASTEXITCODE -eq 0)
} catch {
    $hasPython = $false
}
if (-not $hasPython) {
    Write-Host "[ERROR] Python 3.14 not found (py -3.14)." -ForegroundColor Red
    exit 1
}

$env:PYTHONIOENCODING = "utf-8"
try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) } catch { }
Write-Host "Starting OCR Reader (QML UI, Python 3.14)..." -ForegroundColor Cyan
Write-Host "Tip: quit from the tray menu; closing this console terminates the app." -ForegroundColor DarkGray
& py -3.14 -m qt_qml.main
$code = $LASTEXITCODE
if ($code -ne 0) {
    Write-Host "Application exited with code $code." -ForegroundColor Red
    exit $code
}
