$ErrorActionPreference = "Stop"
$BackendDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    Write-Host "Membuat virtual environment Python 3.12 di $BackendDir\.venv ..." -ForegroundColor Cyan
    py -3.12 -m venv (Join-Path $BackendDir ".venv")
    & $VenvPython -m pip install -r (Join-Path $BackendDir "requirements.txt")
}

Write-Host ""
Write-Host "FishSlide Dashboard aktif di: http://127.0.0.1:8000" -ForegroundColor Green
Write-Host "Swagger API Docs tersedia di: http://127.0.0.1:8000/docs" -ForegroundColor Cyan
Write-Host "Tekan Ctrl+C untuk menghentikan server." -ForegroundColor Yellow
Write-Host ""

Set-Location $BackendDir
& $VenvPython -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload
