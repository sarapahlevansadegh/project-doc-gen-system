# Collects the last files needed to wire SRS generation into the API and UI.
# Run from the project root:
#   powershell -ExecutionPolicy Bypass -File .\collect_final.ps1
# Output: final_files.txt (also copied to the clipboard). It contains no .env data.

$root = $PSScriptRoot
$out = Join-Path $root "final_files.txt"

$files = @(
    "scripts\generate_srs.py",
    "backend\api\routes\__init__.py",
    "backend\api\deps.py",
    "backend\core\database.py",
    "backend\db\migrations\versions\0012_generation_job_device_document.py",
    "backend\db\migrations\versions\0013_device_document_input_type.py",
    "backend\tests\conftest.py",
    "backend\tests\test_srs_generator.py"
)

$lines = New-Object System.Collections.Generic.List[string]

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
