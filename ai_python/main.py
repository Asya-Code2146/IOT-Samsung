import argparse
import threading
import time
from typing import Optional, Union

import cv2
import numpy as np
import requests

import config
from detector import TFLiteObjectDetector
from mqtt_client import IoTMqttClient


class Esp32MjpegStream:

    def __init__(self, url: str) -> None:
        self.url = url
        self._stop = False
        self._lock = threading.Lock()
        self._latest_frame: Optional[np.ndarray] = None
        self._connected = False
        self._thread = threading.Thread(target=self._reader_loop, daemon=True)
        self._thread.start()

    def isOpened(self) -> bool:
        return not self._stop

    def _reader_loop(self) -> None:
        while not self._stop:
            try:
                with requests.get(self.url, stream=True, timeout=(4, 6)) as resp:
                    resp.raise_for_status()
                    self._connected = True
                    buf = bytearray()
                    for chunk in resp.iter_content(chunk_size=1024):
                        if self._stop:
                            break
                        if not chunk:
                            continue
                        buf.extend(chunk)
                        while True:
                            start = buf.find(b"\xff\xd8")
                            if start == -1:
                                if len(buf) > 65536:
                                    buf.clear()
                                break
                            end = buf.find(b"\xff\xd9", start + 2)
                            if end == -1:
                                if start > 0:
                                    del buf[:start]
                                break

                            jpg_bytes = bytes(buf[start : end + 2])
                            del buf[: end + 2]

                            img = cv2.imdecode(
                                np.frombuffer(jpg_bytes, dtype=np.uint8),
                                cv2.IMREAD_COLOR,
                            )
                            if img is not None:
                                with self._lock:
                                    self._latest_frame = img
            except Exception:
                self._connected = False
                if not self._stop:
                    time.sleep(0.5)

    def read(self):
        with self._lock:
            if self._latest_frame is None:
                return False, None
            frame = self._latest_frame
            self._latest_frame = None
            return True, frame

    def release(self) -> None:
        self._stop = True


def open_camera(source: Union[int, str]):
    if isinstance(source, str) and source.startswith("http"):
        stream = Esp32MjpegStream(source)
        deadline = time.time() + 8.0
        while time.time() < deadline:
            with stream._lock:
                if stream._latest_frame is not None:
                    return stream
            time.sleep(0.1)
        stream.release()
        return None

    cap = cv2.VideoCapture(source)
    if isinstance(source, int):
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, config.PREVIEW_WIDTH)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, config.PREVIEW_HEIGHT)
    if not cap.isOpened():
        cap.release()
        return None
    return cap


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="AI Object Detection + IoT MQTT Controller")
    parser.add_argument(
        "--webcam",
        action="store_true",
        help="Gunakan webcam laptop (indeks 0) untuk uji coba cepat tanpa ESP32-CAM",
    )
    parser.add_argument(
        "--source",
        type=str,
        default=None,
        help="Override sumber kamera (URL ESP32-CAM atau indeks angka webcam, misal 0)",
    )
    parser.add_argument(
        "--no-gui",
        action="store_true",
        help="Jalankan tanpa jendela tampilan OpenCV (mode headless)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    if args.webcam:
        camera_source: Union[int, str] = 0
    elif args.source is not None:
        camera_source = int(args.source) if args.source.isdigit() else args.source
    else:
        camera_source = config.CAMERA_SOURCE

    detector = TFLiteObjectDetector()

    mqtt_client = IoTMqttClient()
    last_announced_url: Optional[str] = None
    pending_cam_url: Optional[str] = None
    cam_url_lock = threading.Lock()

    def on_cam_discovered(url: str) -> None:
        nonlocal last_announced_url, pending_cam_url
        with cam_url_lock:
            if url != last_announced_url:
                last_announced_url = url
                pending_cam_url = url
                print(f"[CAM] ESP32-CAM terdeteksi di jaringan via MQTT: {url}")

    mqtt_client.set_cam_url_callback(on_cam_discovered)
    mqtt_client.connect()

    print(f"[CAM] Membuka kamera: {camera_source}")
    cap = open_camera(camera_source)
    if cap is None and isinstance(camera_source, str) and config.FALLBACK_TO_WEBCAM:
        print(
            "[CAM] Gagal terhubung ke URL ESP32-CAM. "
            "Beralih ke webcam laptop (0) agar AI tetap berjalan..."
        )
        camera_source = 0
        cap = open_camera(camera_source)

    if cap is None:
        print(
            "[ERROR] Tidak ada kamera/stream yang bisa dibuka.\n"
            "        Pastikan IP ESP32-CAM benar di config.py atau pasang webcam."
        )
        mqtt_client.disconnect()
        return

    flash_state = False
    actuator_state = False
    last_mqtt_send = 0.0
    prev_time = time.time()

    print("[SISTEM] Berjalan! Tekan 'q' pada jendela video untuk keluar.")
    print("         Shortcut: [f] Toggle Flash ESP32-CAM | [r] Toggle Aktuator ESP32")

    try:
        while True:
            with cam_url_lock:
                new_url = pending_cam_url
                pending_cam_url = None
            if new_url and not args.webcam and camera_source == 0 and isinstance(config.CAMERA_SOURCE, str):
                print(f"[CAM] Berpindah ke stream ESP32-CAM: {new_url}")
                new_cap = open_camera(new_url)
                if new_cap is not None:
                    cap.release()
                    cap = new_cap
                    camera_source = new_url

            ret, frame = cap.read()
            if not ret or frame is None:
                if not args.no_gui and (cv2.waitKey(10) & 0xFF) == ord("q"):
                    break
                else:
                    time.sleep(0.01)
                continue

            detections = detector.detect(frame)

            now = time.time()
            if detections and (now - last_mqtt_send >= config.MQTT_PUBLISH_COOLDOWN_SEC):
                target_hits = [
                    d for d in detections
                    if not config.TARGET_OBJECTS or d.label.lower() in config.TARGET_OBJECTS
                ]
                chosen = target_hits[0] if target_hits else detections[0]
                mqtt_client.publish_detection(
                    label=chosen.label,
                    confidence=chosen.confidence,
                    count=len(detections),
                )
                last_mqtt_send = now

            fps = 1.0 / max(now - prev_time, 1e-6)
            prev_time = now

            if not args.no_gui:
                annotated = detector.draw_detections(frame.copy(), detections)
                sensor_data = mqtt_client.get_sensor_snapshot()

                mqtt_label = "MQTT: OK" if mqtt_client.connected else "MQTT: OFFLINE"
                mqtt_color = (0, 220, 0) if mqtt_client.connected else (0, 80, 255)
                cv2.putText(
                    annotated,
                    f"FPS: {fps:.1f} | {mqtt_label}",
                    (10, 26),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.65,
                    mqtt_color,
                    2,
                )

                if sensor_data:
                    dist_cm = sensor_data.get("distance_cm", -1)
                    dist_m = sensor_data.get("distance_m", -1)
                    status = str(sensor_data.get("status", "AMAN")).upper()
                    status_colors = {
                        "AMAN": (0, 220, 0),
                        "WASPADA": (0, 200, 255),
                        "BAHAYA": (0, 0, 255),
                    }
                    s_color = status_colors.get(status, (200, 200, 200))
                    if isinstance(dist_cm, (int, float)) and dist_cm >= 0:
                        sensor_text = f"Jarak: {dist_m:.2f} m ({dist_cm:.1f} cm) | Status: {status}"
                    else:
                        sensor_text = f"Sensor: {status} (cek kabel ultrasonik)"
                    cv2.putText(
                        annotated,
                        sensor_text,
                        (10, 54),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.60,
                        s_color,
                        2,
                    )

                cv2.imshow("AI Object Detection + IoT (Tekan Q untuk Keluar)", annotated)
                key = cv2.waitKey(1) & 0xFF
                if key == ord("q"):
                    break
                elif key == ord("f"):
                    flash_state = not flash_state
                    mqtt_client.send_cam_command("flash", 1 if flash_state else 0)
                    print(f"[CAM] Flash -> {'ON' if flash_state else 'OFF'}")
                elif key == ord("r"):
                    actuator_state = not actuator_state
                    mqtt_client.send_esp32_command("relay", 1 if actuator_state else 0)
                    print(f"[ESP32] Aktuator Manual -> {'ON' if actuator_state else 'OFF'}")
            else:
                if detections:
                    top = detections[0]
                    print(f"[AI] {top.label} ({top.confidence*100:.1f}%) | FPS: {fps:.1f}")

    except KeyboardInterrupt:
        print("\n[SISTEM] Dihentikan oleh pengguna.")
    finally:
        if cap is not None:
            cap.release()
        if not args.no_gui:
            cv2.destroyAllWindows()
        mqtt_client.disconnect()
        print("[SISTEM] Selesai dengan bersih.")


if __name__ == "__main__":
    main()
