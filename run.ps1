param(
    [int]$Port = 8000,
    [string]$HostName = "127.0.0.1"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$BundledPython = Join-Path $env:USERPROFILE ".cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"

if (Get-Command python -ErrorAction SilentlyContinue) {
    $Python = "python"
} elseif (Test-Path -LiteralPath $BundledPython) {
    $Python = $BundledPython
} else {
    throw "Python was not found. Install Python 3.11+ and run: python -m pip install -r requirements.txt"
}

Set-Location $Root
& $Python .\server.py --host $HostName --port $Port
