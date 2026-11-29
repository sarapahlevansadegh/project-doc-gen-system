# Run this from the ROOT of your doc-gen-system repo checkout, with this
# extracted "step1_test_fixes" folder sitting next to it.
#
# Usage:
#   cd path\to\doc-gen-system
#   .\step1_test_fixes\apply.ps1

param(
    [string]$Source = $PSScriptRoot,
    [string]$RepoRoot = (Get-Location).Path
)

$files = @(
    "backend/tests/test_agent.py",
    "backend/tests/test_journey.py"
)

foreach ($rel in $files) {
    $src = Join-Path $Source $rel
    $dst = Join-Path $RepoRoot $rel

    if (-not (Test-Path $src)) {
        Write-Host "MISSING SOURCE: $src" -ForegroundColor Red
        continue
    }

    $dstDir = Split-Path $dst -Parent
    if (-not (Test-Path $dstDir)) {
        New-Item -ItemType Directory -Path $dstDir -Force | Out-Null
    }

    Copy-Item -Path $src -Destination $dst -Force
    Write-Host "OK: $rel" -ForegroundColor Green
}

Write-Host ""
Write-Host "backend/tests/ is in .dockerignore - copy these into the container too:" -ForegroundColor Cyan
Write-Host "  docker compose cp backend/tests/test_agent.py backend:/app/backend/tests/test_agent.py"
Write-Host "  docker compose cp backend/tests/test_journey.py backend:/app/backend/tests/test_journey.py"
Write-Host ""
Write-Host "Then:" -ForegroundColor Cyan
Write-Host "  docker compose exec backend pytest backend/tests/test_auth.py -v"
Write-Host "  docker compose exec backend pytest backend/tests/ -v"
