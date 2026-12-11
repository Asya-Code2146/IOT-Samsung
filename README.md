# Proyek AI Object Detection (TensorFlow Lite) + IoT (ESP32 30-Pin & ESP32-CAM)

Sistem integrasi AI deteksi objek ringan di Python (**TensorFlow Lite / LiteRT**) yang terhubung ke mikrokontroler **ESP32 (30-pin)** dan **ESP32-CAM** melalui **MQTT** dan **HTTP MJPEG Stream**.

Semua baris yang perlu disesuaikan (WiFi, Broker MQTT, Pin, Threshold, dll.) sudah diberi tag **`[UBAH DISINI]`** di kode Python maupun C++.

---

## Struktur Proyek

```text
ai-samsung/
├── ai_python/
│   ├── config.py              # Semua pengaturan AI, Kamera & MQTT (# [UBAH DISINI])
│   ├── detector.py            # Deteksi objek ringan (ai-edge-litert / TFLite)
│   ├── mqtt_client.py         # Klien MQTT dua arah (kirim AI, terima sensor)
│   ├── main.py                # Program utama AI + tampilan preview & HUD
│   ├── requirements.txt       # Daftar library Python
│   └── models/                # Tempat model detect.tflite & labelmap.txt (auto-download)
├── firmware_cpp/
│   ├── esp32_30pin_sensor/
│   │   └── esp32_30pin_sensor.ino   # Firmware C++ ESP32 30-pin (sensor + relay/buzzer)
│   └── esp32_cam_stream/
│       └── esp32_cam_stream.ino     # Firmware C++ ESP32-CAM (MJPEG stream + MQTT flash)
└── setup_tools/
    ├── check_drivers_and_ports.ps1  # Cek driver USB (CH340/CP2102/FTDI) & COM port
    └── setup_python_env.ps1         # Buat .venv Python 3.10 & install library tanpa error
```

---

## Langkah 1: Cek Driver USB Laptop <-> ESP32

Jalankan di PowerShell:
```powershell
.\setup_tools\check_drivers_and_ports.ps1
```
- **Driver CH340 (`ch341ser.inf`)** digunakan oleh mayoritas ESP32-CAM-MB dan sebagian ESP32 30-pin.
- Jika ESP32 30-pin Anda memakai chip **CP2102**, jalankan dengan parameter berikut untuk mengunduh driver resmi Silicon Labs:
  ```powershell
  .\setup_tools\check_drivers_and_ports.ps1 -DownloadDrivers
  ```

---

## Langkah 2: Setup Python AI (Anti-Error dengan Python 3.10 `.venv`)

Jalankan sekali saja:
```powershell
.\setup_tools\setup_python_env.ps1
```
Script ini akan membuat `.venv` memakai **Python 3.10** dan menginstal `ai-edge-litert` (runtime resmi TensorFlow Lite paling ringan), `opencv-python`, `numpy`, `paho-mqtt`, dan `requests`.

Uji cepat pakai webcam laptop (tanpa perlu ESP32 menyala):
```powershell
.\.venv\Scripts\python.exe .\ai_python\main.py --webcam
```

---

## Langkah 3: Upload Firmware C++ ke ESP32 & ESP32-CAM

Di **Arduino IDE** (tambahkan URL Board ESP32 di *File > Preferences > Additional Boards Manager URLs*: `https://espressif.github.io/arduino-esp32/package_esp32_index.json`, lalu install **esp32 by Espressif Systems** di Boards Manager):

1. Install Library dari **Library Manager**:
   - `PubSubClient` (by Nick O'Leary)
   - `ArduinoJson` (by Benoit Blanchon)
2. Edit bagian **`// [UBAH DISINI]`** di kedua file `.ino`:
   - `WIFI_SSID` & `WIFI_PASSWORD` (wajib WiFi **2.4 GHz**, harus satu jaringan atau punya akses internet ke broker yang sama dengan laptop).
   - `MQTT_BROKER` & `TOPIC_PREFIX` (harus sama dengan `ai_python/config.py`).
3. **Upload ke ESP32-CAM**:
   - Board: `AI Thinker ESP32-CAM`
   - Partition Scheme: `Huge APP (3MB No OTA/1MB SPIFFS)`
   - PSRAM: `Enabled`
   - Catat IP yang muncul di Serial Monitor (baud `115200`), atau biarkan otomatis terdeteksi lewat MQTT!
4. **Upload ke ESP32 30-Pin**:
   - Board: `DOIT ESP32 DEVKIT V1` (atau `ESP32 Dev Module`)
   - Pin default (aman untuk WiFi): Ultrasonic Trig `GPIO 5`, Echo `GPIO 18`, Analog `GPIO 34`, Relay `GPIO 19`, Buzzer `GPIO 21`, LED `GPIO 2`.

---

## Peta Topik MQTT Default

| Topik | Arah | Isi Data |
| --- | --- | --- |
| `ai_iot/lks_project/ai/detection` | Python -> ESP32 30-pin | `{"object":"person","confidence":0.87,"count":1,"target_matched":true}` |
| `ai_iot/lks_project/esp32/sensor` | ESP32 30-pin -> Python | `{"distance_cm":24.5,"analog_raw":512,"near_alert":true,"relay_on":true}` |
| `ai_iot/lks_project/esp32/cmd` | Python -> ESP32 30-pin | `{"cmd":"relay","value":1}` atau `{"cmd":"auto"}` |
| `ai_iot/lks_project/cam/status` | ESP32-CAM -> Python | `{"status":"online","ip":"192.168.1.50","stream_url":"http://192.168.1.50:81/stream"}` |
| `ai_iot/lks_project/cam/cmd` | Python -> ESP32-CAM | `{"cmd":"flash","value":1}` |
