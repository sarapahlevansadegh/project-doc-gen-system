# Run this from the ROOT of your doc-gen-system repo checkout, with this
# extracted "step2_duplication_logging" folder sitting next to it.
#
# Usage:
#   cd path\to\doc-gen-system
#   .\step2_duplication_logging\apply.ps1
#
# This is LOGGING ONLY - no behavior change, no commit, no push. Review
# with `git diff` after applying if you want to confirm that for yourself
# before running anything.

param(
    [string]$Source = $PSScriptRoot,
    [string]$RepoRoot = (Get-Location).Path
)

$files = @(
    "backend/services/document_generator.py",
    "backend/services/document_diff_planner.py",
    "backend/debug_repro_run.py"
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
Write-Host "Next: run the DB query in chat to resolve the real device_document_id" -ForegroundColor Cyan
Write-Host "for job 259eb505's device_id as of its created_at. Then:" -ForegroundColor Cyan
Write-Host ""
Write-Host "  docker compose cp backend/debug_repro_run.py backend:/app/backend/debug_repro_run.py"
Write-Host "  docker compose cp backend/services/document_generator.py backend:/app/backend/services/document_generator.py"
Write-Host "  docker compose cp backend/services/document_diff_planner.py backend:/app/backend/services/document_diff_planner.py"
Write-Host ""
Write-Host "  docker compose exec backend env DOCGEN_DEBUG_DUPLICATION_LOG=1 python3 backend/debug_repro_run.py <reference_doc_id> <device_document_id> 2>&1 | Tee-Object trial_run.log"
