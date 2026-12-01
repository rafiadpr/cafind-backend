param(
    [switch]$Demo,
    [int]$Port = 8002
)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$localPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $localPython)) {
    Write-Error 'Buat .venv milik cafind-backend dan instal requirements.txt sesuai README.md.'
}
if ($Demo) {
    Write-Host "Cafind demo: http://127.0.0.1:$Port/admin"
    & $localPython -m uvicorn preview:app --host 127.0.0.1 --port $Port
} else {
    if (-not (Test-Path -LiteralPath '.env')) {
        Write-Error 'Buat cafind-backend\.env dari .env.example dan isi konfigurasi database. Lihat README.md.'
    }
    Write-Host "Cafind dashboard: http://127.0.0.1:$Port/admin"
    & $localPython -m uvicorn app.main:app --host 127.0.0.1 --port $Port
}
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
