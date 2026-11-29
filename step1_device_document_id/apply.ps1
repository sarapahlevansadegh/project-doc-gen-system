# Run this from the ROOT of your doc-gen-system repo checkout, with this
# extracted "step1_device_document_id" folder sitting next to it (or pass
# -Source to point at wherever you extracted it).
#
# Usage:
#   cd path\to\doc-gen-system
#   .\step1_device_document_id\apply.ps1
#
# Copies each changed/new file to its real path in the repo, creating any
# missing directories. Existing files are overwritten in place - same as
# manually replacing them, just without doing it one by one.

param(
    [string]$Source = $PSScriptRoot,
    [string]$RepoRoot = (Get-Location).Path
)

$files = @(
    "backend/db/migrations/versions/0012_generation_job_device_document.py",
    "backend/models/document.py",
    "backend/services/document_generator.py",
    "backend/services/generation_service.py",
    "backend/api/routes/documents.py",
    "frontend/src/services/api.ts",
    "frontend/src/pages/Generate.tsx"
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
Write-Host "Done. Next steps:" -ForegroundColor Cyan
Write-Host "  docker compose exec backend alembic upgrade head"
Write-Host "  docker compose exec backend pytest backend/tests/ -v"
