import json
import threading
import time
from typing import Any, Callable, Dict, Optional

import paho.mqtt.client as mqtt

import config


class IoTMqttClient:

    def __init__(self, client_id_prefix: str = "python_ai_node") -> None:
        unique_id = f"{client_id_prefix}_{int(time.time())}"
        if hasattr(mqtt, "CallbackAPIVersion"):
            self._client = mqtt.Client(
                callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
                client_id=unique_id,
            )
        else:
            self._client = mqtt.Client(client_id=unique_id)

        if config.MQTT_USERNAME and config.MQTT_PASSWORD:
            self._client.username_pw_set(config.MQTT_USERNAME, config.MQTT_PASSWORD)

        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._client.on_message = self._on_message
        self._client.reconnect_delay_set(min_delay=1, max_delay=15)

        self._lock = threading.Lock()
        self.connected: bool = False
        self.latest_sensor_data: Dict[str, Any] = {}
        self.latest_cam_status: Dict[str, Any] = {}
        self._on_cam_url_callback: Optional[Callable[[str], None]] = None

    def set_cam_url_callback(self, callback: Callable[[str], None]) -> None:
        self._on_cam_url_callback = callback

    def connect(self) -> bool:
        try:
            self._client.connect_async(config.MQTT_BROKER, config.MQTT_PORT, keepalive=60)
            self._client.loop_start()
            print(f"[MQTT] Menghubungkan ke {config.MQTT_BROKER}:{config.MQTT_PORT}...")
            return True
        except Exception as exc:
            print(f"[MQTT] Gagal inisialisasi koneksi ({exc}). AI tetap berjalan tanpa MQTT.")
            return False

    def disconnect(self) -> None:
        try:
            self._client.loop_stop()
            self._client.disconnect()
        except Exception:
            pass

    def _on_connect(self, client, userdata, flags, reason_code, properties=None) -> None:
        if reason_code == 0:
            self.connected = True
            print(f"[MQTT] Terhubung ke broker {config.MQTT_BROKER}!")
            client.subscribe(config.TOPIC_ESP32_SENSOR)
            client.subscribe(config.TOPIC_CAM_STATUS)
        else:
            self.connected = False
            print(f"[MQTT] Gagal terhubung, kode alasan: {reason_code}")

    def _on_disconnect(self, client, userdata, disconnect_flags, reason_code=None, properties=None) -> None:
        self.connected = False
        print("[MQTT] Terputus dari broker. Mencoba reconnect otomatis...")

    def _on_message(self, client, userdata, msg) -> None:
        topic = msg.topic
        raw_payload = msg.payload.decode("utf-8", errors="ignore").strip()
        try:
            data = json.loads(raw_payload)
        except json.JSONDecodeError:
            data = {"raw": raw_payload}

        with self._lock:
            if topic == config.TOPIC_ESP32_SENSOR:
                self.latest_sensor_data = data
            elif topic == config.TOPIC_CAM_STATUS:
                self.latest_cam_status = data
                stream_url = data.get("stream_url")
                if stream_url and self._on_cam_url_callback:
                    self._on_cam_url_callback(str(stream_url))

    def get_sensor_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self.latest_sensor_data)

    def get_cam_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self.latest_cam_status)

    def publish_json(self, topic: str, payload: Dict[str, Any]) -> bool:
        if not self.connected:
            return False
        try:
            result = self._client.publish(topic, json.dumps(payload), qos=0)
            return result.rc == mqtt.MQTT_ERR_SUCCESS
        except Exception as exc:
            print(f"[MQTT] Gagal publish ke {topic}: {exc}")
            return False

    def publish_detection(self, label: str, confidence: float, count: int) -> bool:
        payload = {
            "object": label,
            "confidence": round(float(confidence), 3),
            "count": int(count),
            "target_matched": (
                len(config.TARGET_OBJECTS) == 0 or label.lower() in config.TARGET_OBJECTS
            ),
            "ts": int(time.time()),
        }
        return self.publish_json(config.TOPIC_AI_DETECTION, payload)

    def send_cam_command(self, cmd: str, value: Any = None) -> bool:
        payload: Dict[str, Any] = {"cmd": cmd}
        if value is not None:
            payload["value"] = value
        return self.publish_json(config.TOPIC_CAM_COMMAND, payload)

    def send_esp32_command(self, cmd: str, value: Any = None) -> bool:
        payload: Dict[str, Any] = {"cmd": cmd}
        if value is not None:
            payload["value"] = value
        return self.publish_json(config.TOPIC_ESP32_ACTUATOR, payload)
