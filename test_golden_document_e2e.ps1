# ============================================================
# End-to-end test with the golden VL8 reference document:
# Login -> Upload device document -> Generate chunks ->
# Extract ontology -> Check ontology consistency
# ============================================================
# Fill in these three values before running:

$baseUrl  = "http://localhost:8000"
$email    = "sara@gmail.com"
$password = "123456782"
$filePath = "H:\Project\Ali Novin\doc-gen-system\test sample\generate\VL8_Software_Architectural_Design_VL8.docx"

# ---- Step 1: Login ----
$loginBody = @{ email = $email; password = $password } | ConvertTo-Json
$loginResponse = Invoke-RestMethod -Uri "$baseUrl/auth/login" -Method Post -Body $loginBody -ContentType "application/json"
$token = $loginResponse.access_token
$headers = @{ Authorization = "Bearer $token" }
Write-Host "Step 1 done: logged in, token acquired."

# ---- Step 2: Upload device document (multipart/form-data) ----
# Invoke-RestMethod on PowerShell 5.1 has no -Form parameter, so this
# step uses HttpClient directly to build the multipart body.
Add-Type -AssemblyName System.Net.Http
$httpClient = New-Object System.Net.Http.HttpClient
$httpClient.DefaultRequestHeaders.Authorization = New-Object System.Net.Http.Headers.AuthenticationHeaderValue("Bearer", $token)

$multipartContent = New-Object System.Net.Http.MultipartFormDataContent
$fileStream = [System.IO.File]::OpenRead($filePath)
$fileContent = New-Object System.Net.Http.StreamContent($fileStream)
$fileContent.Headers.ContentType = [System.Net.Http.Headers.MediaTypeHeaderValue]::Parse("application/vnd.openxmlformats-officedocument.wordprocessingml.document")
$multipartContent.Add($fileContent, "file", [System.IO.Path]::GetFileName($filePath))

$uploadResult = $httpClient.PostAsync("$baseUrl/devices/documents", $multipartContent).Result
$uploadJson = $uploadResult.Content.ReadAsStringAsync().Result
$fileStream.Close()

if (-not $uploadResult.IsSuccessStatusCode) {
    Write-Host "Upload failed (HTTP $([int]$uploadResult.StatusCode)):" -ForegroundColor Red
    Write-Host $uploadJson
    return
}

$device = $uploadJson | ConvertFrom-Json
$deviceId = $device.id
$documentId = $device.documents[0].id
Write-Host "Step 2 done: device_id = $deviceId"
Write-Host "             document_id = $documentId"

# ---- Step 3: Generate chunks ----
$chunksResponse = Invoke-RestMethod -Uri "$baseUrl/devices/documents/$documentId/chunks" -Method Post -Headers $headers
Write-Host "Step 3 done: chunk_count = $($chunksResponse.chunk_count)"

# ---- Step 4: Extract ontology (entities + relationships) ----
$ontologyResponse = Invoke-RestMethod -Uri "$baseUrl/devices/documents/$documentId/ontology" -Method Post -Headers $headers
Write-Host "Step 4 done: entities_upserted = $($ontologyResponse.entities_upserted), relationships_upserted = $($ontologyResponse.relationships_upserted)"

# ---- Step 5: Check ontology consistency (the new guardrail endpoint) ----
$consistencyResponse = Invoke-RestMethod -Uri "$baseUrl/devices/$deviceId/ontology/consistency" -Method Get -Headers $headers
Write-Host ""
Write-Host "=== Ontology consistency issues found: $($consistencyResponse.issues.Count) ==="
$consistencyResponse.issues | ForEach-Object {
    Write-Host "- Key: $($_.key)"
    Write-Host "  Conflicting values: $($_.values -join ' | ')"
}
