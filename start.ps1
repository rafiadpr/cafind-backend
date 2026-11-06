param(
    [switch]$Demo,
    [int]$Port = 8002
)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$localPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$existingPython = Join-Path $PSScriptRoot '..\pbl-sem-5_kel-2\backend\.venv\Scripts\python.exe'
if (Test-Path -LiteralPath $localPython) {
    $runtimePython = $localPython
} elseif (Test-Path -LiteralPath $existingPython) {
    $runtimePython = $existingPython
} else {
    $runtimePython = 'python'
}
if ($Demo) {
    Write-Host "Cafind demo: http://127.0.0.1:$Port/admin"
    & $runtimePython -m uvicorn preview:app --host 127.0.0.1 --port $Port
} else {
    if (-not (Test-Path -LiteralPath '.env')) {
        Write-Error 'Buat cafind-backend\.env dari .env.example dan isi konfigurasi database. Lihat README.md.'
    }
    Write-Host "Cafind dashboard: http://127.0.0.1:$Port/admin"
    & $runtimePython -m uvicorn app.main:app --host 127.0.0.1 --port $Port
}
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }