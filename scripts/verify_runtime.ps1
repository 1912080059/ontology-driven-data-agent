param(
    [string]$Python = "",
    [string]$ReportDirectory = "benchmark/reports/behavior_current"
)

# Offline regression gate. Does not install dependencies or start real services.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
if (-not $Python) { $Python = Join-Path $root ".venv/Scripts/python.exe" }
if (-not (Test-Path $Python)) { throw "Python not found: $Python" }
$Python = (Resolve-Path $Python).Path
$npm = (Get-Command npm.cmd -ErrorAction Stop).Source
$oldRedis = $env:REDIS_ENABLED
$oldBackend = $env:TOOL_BACKEND
Push-Location $root
try {
    $env:REDIS_ENABLED = "false"
    $env:TOOL_BACKEND = "local"
    Write-Host "[1/5] Python offline regression"
    & $Python -B -m pytest -q
    if ($LASTEXITCODE -ne 0) { throw "Python regression failed" }

    Write-Host "[2/5] Python syntax and API import"
    $check = "from pathlib import Path; roots=['api.py','main.py','core','benchmark','tests']; files=[p for root in roots for p in ([Path(root)] if Path(root).is_file() else Path(root).rglob('*.py'))]; [compile(p.read_bytes(),str(p),'exec') for p in files]; import api; print('Syntax OK:',len(files),'files; API routes:',len(api.app.routes))"
    & $Python -B -c $check
    if ($LASTEXITCODE -ne 0) { throw "Syntax/import check failed" }

    Write-Host "[3/5] Real AgentLoop scripted evaluation + diagnostic ablation"
    & $Python -B -m benchmark.run_behavior_eval --ablation --output $ReportDirectory
    if ($LASTEXITCODE -ne 0) { throw "Enabled-control behavior evaluation failed" }

    Write-Host "[4/5] Frontend regression"
    & $npm --prefix frontend test
    if ($LASTEXITCODE -ne 0) { throw "Frontend regression failed" }

    Write-Host "[5/5] Frontend typecheck + production build"
    & $npm --prefix frontend run build
    if ($LASTEXITCODE -ne 0) { throw "Frontend build failed" }
    Write-Host "All offline gates passed. This does NOT prove real LLM/DB E2E or NL2SQL accuracy."
}
finally {
    $env:REDIS_ENABLED = $oldRedis
    $env:TOOL_BACKEND = $oldBackend
    Pop-Location
}