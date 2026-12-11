<#
.SYNOPSIS
    Cek status driver USB-to-Serial (CH340, CP210x, FTDI) & port COM untuk ESP32 dan ESP32-CAM.
.DESCRIPTION
    Jalankan di PowerShell:
      .\setup_tools\check_drivers_and_ports.ps1
    Untuk mengunduh & memasang driver CP210x (jika ESP32 30-pin Anda memakai chip CP2102):
      .\setup_tools\check_drivers_and_ports.ps1 -DownloadDrivers
#>
param(
    [switch]$DownloadDrivers
)

Write-Host "=== 1. CEK DRIVER USB-TO-SERIAL DI WINDOWS ===" -ForegroundColor Cyan
$drivers = pnputil /enum-drivers 2>$null | Out-String

$hasCH340  = $drivers -match "ch341|wch\.cn"
$hasCP210x = $drivers -match "silab|cp210"
$hasFTDI   = $drivers -match "ftdi"

Write-Host ("  [CH340 / CH341]  : " + $(if ($hasCH340)  { "TERPASANG (Siap)" } else { "BELUM TERPASANG" })) -ForegroundColor $(if ($hasCH340) { "Green" } else { "Yellow" })
Write-Host ("  [CP2102 / CP210x]: " + $(if ($hasCP210x) { "TERPASANG (Siap)" } else { "BELUM TERPASANG (Butuh jika ESP32 pakai chip CP2102)" })) -ForegroundColor $(if ($hasCP210x) { "Green" } else { "Yellow" })
Write-Host ("  [FTDI FT232RL]   : " + $(if ($hasFTDI)   { "TERPASANG (Siap)" } else { "BELUM TERPASANG (Opsional untuk modul FTDI)" })) -ForegroundColor $(if ($hasFTDI) { "Green" } else { "Yellow" })

Write-Host "`n=== 2. CEK PORT COM & PERANGKAT TERCOLOK ===" -ForegroundColor Cyan
$ports = Get-PnpDevice -Class Ports -ErrorAction SilentlyContinue
if (-not $ports) {
    Write-Host "  Belum ada riwayat perangkat COM." -ForegroundColor Yellow
} else {
    foreach ($p in $ports) {
        $stateText = if ($p.Status -eq "OK") { "TERCOLOK & SIAP" } else { "TIDAK TERCOLOK / STANDBY ($($p.Status))" }
        $color = if ($p.Status -eq "OK") { "Green" } else { "Gray" }
        Write-Host "  - $($p.FriendlyName) -> $stateText" -ForegroundColor $color
    }
}

$unknownUsb = Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue | Where-Object {
    $_.Status -ne "OK" -and ($_.FriendlyName -match "UART|CP210|CH340|FT232|Serial|USB2\.0-Ser")
}
if ($unknownUsb) {
    Write-Host "`n[PERINGATAN] Ada perangkat USB Serial yang driver-nya bermasalah:" -ForegroundColor Red
    $unknownUsb | Format-Table Status, FriendlyName, InstanceId -AutoSize
}

if ($DownloadDrivers) {
    $dlDir = Join-Path $PSScriptRoot "drivers"
    New-Item -ItemType Directory -Force -Path $dlDir | Out-Null

    if (-not $hasCP210x) {
        $cpUrl = "https://www.silabs.com/documents/public/software/CP210x_Universal_Windows_Driver.zip"
        $cpZip = Join-Path $dlDir "CP210x_Universal_Windows_Driver.zip"
        $cpOut = Join-Path $dlDir "CP210x"
        Write-Host "`nMengunduh driver resmi Silicon Labs CP210x..." -ForegroundColor Cyan
        try {
            Invoke-WebRequest -Uri $cpUrl -OutFile $cpZip -UseBasicParsing
            Expand-Archive -Path $cpZip -DestinationPath $cpOut -Force
            Write-Host "  Driver CP210x diekstrak ke: $cpOut" -ForegroundColor Green
            Write-Host "  Untuk memasang, klik kanan 'silabser.inf' -> Install (atau jalankan pnputil /add-driver sebagai Admin)." -ForegroundColor Yellow
        } catch {
            Write-Host "  Gagal mengunduh otomatis: $($_.Exception.Message)" -ForegroundColor Red
            Write-Host "  Unduh manual dari: $cpUrl" -ForegroundColor Yellow
        }
    }

    if (-not $hasCH340) {
        Write-Host "  Unduh driver CH340 resmi dari: https://www.wch-ic.com/downloads/CH341SER_EXE.html" -ForegroundColor Yellow
    }
}

Write-Host "`n=== 3. TIPS ANTI-ERROR KONEKSI LAPTOP <-> ESP32 ===" -ForegroundColor Cyan
Write-Host "  1. Pastikan pakai kabel USB DATA (bukan kabel charger saja)."
Write-Host "  2. Jika muncul 'Failed to connect to ESP32: Timed out', tahan tombol BOOT saat 'Connecting...'."
Write-Host "  3. Untuk ESP32-CAM via modul USB-TTL biasa, jumper GPIO 0 ke GND saat upload, lalu lepas saat run."
Write-Host "  4. Tutup Serial Monitor sebelum menjalankan script Python jika memakai port yang sama."
