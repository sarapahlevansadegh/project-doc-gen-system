# Collects the existing SRS pipeline files and the job/progress routes.
# Run from the project root:
#   powershell -ExecutionPolicy Bypass -File .\collect_srs_files.ps1
# Output: srs_files.txt (also copied to the clipboard). It contains no .env data.

$root = $PSScriptRoot
$out = Join-Path $root "srs_files.txt"

$files = @(
    "backend\services\srs_inputs.py",
    "backend\services\srs_recipes.py",
    "backend\services\srs_validator.py",
    "backend\services\srs_template.py",
    "backend\schemas\srs.py",
    "backend\schemas\device.py",
    "backend\api\routes\documents.py",
    "backend\api\routes\ws.py",
    "backend\app.py"
)

$lines = New-Object System.Collections.Generic.List[string]

$lines.Add("=== git status of the SRS skeleton files ===")
Push-Location $root
foreach ($l in (git status --short backend/services/srs_template.py backend/tests/test_srs_template.py 2>&1)) {
    $lines.Add([string]$l)
}
$lines.Add("--- git log of srs files (last 8) ---")
foreach ($l in (git log --oneline -8 -- backend/services/srs_template.py backend/services/srs_recipes.py backend/services/srs_generator.py 2>&1)) {
    $lines.Add([string]$l)
}
Pop-Location
$lines.Add("")

foreach ($f in $files) {
    $path = Join-Path $root $f
    $lines.Add("=== $f ===")
    if (Test-Path $path) {
        foreach ($l in (Get-Content $path -Encoding UTF8)) { $lines.Add($l) }
    } else {
        $lines.Add("(file not found)")
    }
    $lines.Add("")
}

$lines | Out-File $out -Encoding utf8
$lines | Set-Clipboard
Write-Host "Done. $($lines.Count) lines written to $out and copied to the clipboard."
