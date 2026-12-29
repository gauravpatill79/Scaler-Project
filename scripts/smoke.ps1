# Runs scripts/smoke_test.py against the running docker compose stack.
# Creates a local virtual environment on first use so httpx is available.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$venv = Join-Path $root '.venv'
$python = Join-Path $venv 'Scripts\python.exe'
if (-not (Test-Path $python)) {
    py -3 -m venv $venv
    & $python -m pip install --quiet httpx
}
& $python (Join-Path $PSScriptRoot 'smoke_test.py') @args
exit $LASTEXITCODE
