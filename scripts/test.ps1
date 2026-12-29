# Runs the test suites. Each service is tested in its own Python process,
# because every service's top-level package is named `app`.
#
#   .\scripts\test.ps1                 unit + contract tests, lint (no infrastructure needed)
#   .\scripts\test.ps1 -Suite integration   needs the compose stack (docker compose up -d --wait)
#   .\scripts\test.ps1 -Suite smoke         end-to-end through the gateway
#   .\scripts\test.ps1 -Suite all           everything above
param(
    [ValidateSet('unit', 'integration', 'smoke', 'all')]
    [string]$Suite = 'unit'
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$services = @('user_management_service', 'product_catalog_service', 'cart_service',
              'order_service', 'payment_service', 'notification_service')
$python = Join-Path $root '.venv\Scripts\python.exe'

if (-not (Test-Path $python)) {
    Write-Host 'Creating .venv'
    py -3 -m venv (Join-Path $root '.venv')
}
$stamp = Join-Path $root '.venv\requirements.stamp'
$requirements = $services | ForEach-Object { Join-Path $root "ecommerce-platform\$_\requirements.txt" }
$newest = ($requirements | ForEach-Object { (Get-Item $_).LastWriteTimeUtc } | Measure-Object -Maximum).Maximum
if (-not (Test-Path $stamp) -or (Get-Item $stamp).LastWriteTimeUtc -lt $newest) {
    Write-Host 'Installing dependencies into .venv'
    $installArgs = @('-m', 'pip', 'install', '--quiet', 'pytest', 'ruff', 'httpx')
    foreach ($r in $requirements) { $installArgs += @('-r', $r) }
    & $python @installArgs
    if ($LASTEXITCODE -ne 0) { throw 'dependency installation failed' }
    Set-Content -Path $stamp -Value (Get-Date).ToString('o') -Encoding utf8
}

$results = [ordered]@{}

function Invoke-Suite([string]$name, [string[]]$pytestArgs) {
    foreach ($service in $services) {
        Push-Location (Join-Path $root "ecommerce-platform\$service")
        try {
            & $python -m pytest -q @pytestArgs
            $results["$name $service"] = $LASTEXITCODE
        } finally {
            Pop-Location
        }
    }
}

if ($Suite -in @('unit', 'all')) {
    & $python -m ruff check (Join-Path $root 'ecommerce-platform') (Join-Path $root 'scripts') (Join-Path $root 'infra') --select E,F,W --line-length 120
    $results['lint'] = $LASTEXITCODE
    & $python (Join-Path $root 'scripts\gen_events_doc.py') --check
    $results['docs/EVENTS.md up to date'] = $LASTEXITCODE
    & $python (Join-Path $root 'scripts\export_openapi.py') --check
    $results['docs/openapi up to date'] = $LASTEXITCODE
    Invoke-Suite 'unit+contract' @()
}
if ($Suite -in @('integration', 'all')) {
    Invoke-Suite 'integration' @('-m', 'integration')
}
if ($Suite -in @('smoke', 'all')) {
    & $python (Join-Path $root 'scripts\smoke_test.py')
    $results['smoke'] = $LASTEXITCODE
}

Write-Host ''
Write-Host 'Summary'
$failed = 0
foreach ($entry in $results.GetEnumerator()) {
    # pytest exits 5 when no test was collected, which is not a failure here.
    $ok = $entry.Value -eq 0 -or $entry.Value -eq 5
    if (-not $ok) { $failed++ }
    Write-Host ('  {0,-6} {1}' -f ($(if ($ok) { 'ok' } else { 'FAIL' })), $entry.Key)
}
if ($failed -gt 0) { exit 1 }
exit 0
