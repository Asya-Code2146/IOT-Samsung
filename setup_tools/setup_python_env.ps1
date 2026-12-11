<#
.SYNOPSIS
    Membuat virtual environment Python 3.10 (.venv) dan memasang semua library AI + MQTT.
#>
$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$VenvDir = Join-Path $ProjectRoot ".venv"
$ReqFile = Join-Path $ProjectRoot "ai_python\requirements.txt"

Write-Host "=== SETUP PYTHON VIRTUAL ENVIRONMENT (.venv) ===" -ForegroundColor Cyan

# Gunakan Python 3.10 jika tersedia (paling stabil untuk TensorFlow Lite / LiteRT di Windows)
$hasPy310 = $false
try {
    & py -3.10 --version | Out-Null
    $hasPy310 = $true
} catch {
    $hasPy310 = $false
}

if (-not (Test-Path $VenvDir)) {
    if ($hasPy310) {
        Write-Host "[1/3] Membuat .venv menggunakan Python 3.10..." -ForegroundColor Green
        & py -3.10 -m venv $VenvDir
    } else {
        Write-Host "[1/3] Python 3.10 tidak ditemukan, memakai python default..." -ForegroundColor Yellow
        & python -m venv $VenvDir
    }
} else {
    Write-Host "[1/3] Folder .venv sudah ada, melanjutkan instalasi paket..." -ForegroundColor Green
}

$VenvPython = Join-Path $VenvDir "Scripts\python.exe"

Write-Host "[2/3] Meng-upgrade pip & memasang library AI (ai-edge-litert, opencv, paho-mqtt)..." -ForegroundColor Cyan
& $VenvPython -m pip install --upgrade pip
& $VenvPython -m pip install -r $ReqFile

Write-Host "[3/3] Memverifikasi modul Python..." -ForegroundColor Cyan
& $VenvPython -c "import cv2, numpy, paho.mqtt.client; from ai_edge_litert.interpreter import Interpreter; print('SEMUA LIBRARY SIAP! OpenCV:', cv2.__version__)"

Write-Host "`nSetup selesai! Jalankan AI dengan:" -ForegroundColor Green
Write-Host "  .\.venv\Scripts\python.exe .\ai_python\main.py --webcam   (uji cepat webcam)"
Write-Host "  .\.venv\Scripts\python.exe .\ai_python\main.py            (pakai ESP32-CAM)"
