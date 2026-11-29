# Collects the UI files needed for editing into ui_files.txt and the clipboard.
# Run from the project root:
#   powershell -ExecutionPolicy Bypass -File .\collect_ui_files.ps1

$root = $PSScriptRoot
$out = Join-Path $root "ui_files.txt"

$files = @(
    "frontend\src\layouts\Sidebar.tsx",
    "frontend\src\routes\index.tsx",
    "frontend\src\pages\Devices.tsx",
    "frontend\src\pages\Generate.tsx",
    "frontend\src\pages\Dashboard.tsx",
    "frontend\src\services\api.ts",
    "frontend\src\types\index.ts",
    "frontend\src\api\axios.ts",
    "frontend\nginx.conf"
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

$lines.Add("=== backend endpoints (openapi paths) ===")
try {
    $api = Invoke-RestMethod "http://localhost:8000/openapi.json" -TimeoutSec 10
    foreach ($p in $api.paths.PSObject.Properties) {
        $methods = ($p.Value.PSObject.Properties.Name | ForEach-Object { $_.ToUpper() }) -join ","
        $lines.Add("$methods $($p.Name)")
    }
} catch {
    $lines.Add("(could not read http://localhost:8000/openapi.json: $($_.Exception.Message))")
}

$lines | Out-File $out -Encoding utf8
$lines | Set-Clipboard

Write-Host "Done. Wrote $($lines.Count) lines to $out and copied them to the clipboard."
