# Collects backend files needed to plan the new generation flow.
# Run from the project root:
#   powershell -ExecutionPolicy Bypass -File .\collect_backend_files.ps1
# Output: backend_files.txt (also copied to the clipboard). It contains no .env data.

$root = $PSScriptRoot
$backend = Join-Path $root "backend"
$out = Join-Path $root "backend_files.txt"

function Get-RelPath($p) { return $p.Substring($root.Length + 1) }

$all = Get-ChildItem $backend -Recurse -Filter *.py |
    Where-Object { $_.FullName -notmatch "__pycache__|\\tests\\|\\.venv\\" }

$lines = New-Object System.Collections.Generic.List[string]

$lines.Add("=== backend file tree ===")
foreach ($f in $all) { $lines.Add((Get-RelPath $f.FullName)) }
$lines.Add("")

$migrations = Get-ChildItem $backend -Recurse -Filter *.py |
    Where-Object { $_.FullName -match "migrations\\versions" } |
    Sort-Object LastWriteTime
$lines.Add("=== alembic versions (oldest to newest) ===")
foreach ($m in $migrations) { $lines.Add($m.Name) }
$lines.Add("")

$selected = $all | Where-Object {
    $_.FullName -notmatch "migrations\\versions" -and (
        $_.FullName -match "\\models\\" -or
        $_.Name -match "job|generat|docx_builder|retriev"
    )
} | Sort-Object FullName -Unique

foreach ($f in $selected) {
    $lines.Add("=== " + (Get-RelPath $f.FullName) + " ===")
    foreach ($l in (Get-Content $f.FullName -Encoding UTF8)) { $lines.Add($l) }
    $lines.Add("")
}

$lines.Add("=== backend endpoints (openapi paths) ===")
try {
    $api = Invoke-RestMethod "http://localhost:8000/openapi.json" -TimeoutSec 10
    foreach ($p in $api.paths.PSObject.Properties) {
        $methods = ($p.Value.PSObject.Properties.Name | ForEach-Object { $_.ToUpper() }) -join ","
        $lines.Add("$methods $($p.Name)")
    }
} catch {
    $lines.Add("(could not read openapi.json: $($_.Exception.Message))")
}

$lines | Out-File $out -Encoding utf8
$lines | Set-Clipboard
Write-Host "Done. $($lines.Count) lines written to $out and copied to the clipboard."
