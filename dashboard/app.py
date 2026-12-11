from datetime import datetime
from pathlib import Path
import json
import random
import threading
import time
from typing import Any, Dict

import joblib
import paho.mqtt.client as mqtt
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from train_model import main as train_and_save_model

BASE_DIR = Path(__file__).resolve().parent
MODEL_PATH = BASE_DIR / "model_risiko.joblib"

MQTT_BROKER = "broker.hivemq.com"
MQTT_PORT = 1883
TOPIC_PREFIX = "ai_iot/lks_project"
TOPIC_ESP32_SENSOR = f"{TOPIC_PREFIX}/esp32/sensor"
TOPIC_AI_DETECTION = f"{TOPIC_PREFIX}/ai/detection"
TOPIC_CAM_STATUS = f"{TOPIC_PREFIX}/cam/status"
TOPIC_ESP32_CMD = f"{TOPIC_PREFIX}/esp32/cmd"
TOPIC_CAM_CMD = f"{TOPIC_PREFIX}/cam/cmd"

STATUS_STYLES = {
    "AMAN": {
        "bg": "#ecfdf5",
        "border": "#16a34a",
        "text": "#14532d",
        "desc": "Jarak aman (>= 120 cm). Tidak ada ancaman terdeteksi.",
    },
    "WASPADA": {
        "bg": "#fffbeb",
        "border": "#d97706",
        "text": "#78350f",
        "desc": "Objek memasuki zona waspada (> 50 cm hingga < 120 cm).",
    },
    "BAHAYA": {
        "bg": "#fef2f2",
        "border": "#dc2626",
        "text": "#7f1d1d",
        "desc": "Jarak kritis (<= 50 cm) atau objek target sangat dekat.",
    },
}


class MqttMonitorBridge:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.connected = False
        self.sensor_data: Dict[str, Any] = {}
        self.ai_data: Dict[str, Any] = {}
        self.cam_data: Dict[str, Any] = {}
        self.last_rx_time: str = "-"

        client_id = f"streamlit_dash_{int(time.time())}"
        if hasattr(mqtt, "CallbackAPIVersion"):
            self._client = mqtt.Client(
                callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
                client_id=client_id,
            )
        else:
            self._client = mqtt.Client(client_id=client_id)

        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._client.on_message = self._on_message
        self._client.reconnect_delay_set(min_delay=1, max_delay=10)
        self._client.connect_async(MQTT_BROKER, MQTT_PORT, keepalive=60)
        self._client.loop_start()

    def _on_connect(self, client, userdata, flags, reason_code, properties=None) -> None:
        if reason_code == 0:
            self.connected = True
            client.subscribe(TOPIC_ESP32_SENSOR)
            client.subscribe(TOPIC_AI_DETECTION)
            client.subscribe(TOPIC_CAM_STATUS)
        else:
            self.connected = False

    def _on_disconnect(self, client, userdata, disconnect_flags, reason_code=None, properties=None) -> None:
        self.connected = False

    def _on_message(self, client, userdata, msg) -> None:
        try:
            payload = json.loads(msg.payload.decode("utf-8", errors="ignore"))
        except json.JSONDecodeError:
            return

        with self._lock:
            self.last_rx_time = datetime.now().strftime("%H:%M:%S")
            if msg.topic == TOPIC_ESP32_SENSOR:
                self.sensor_data = payload
            elif msg.topic == TOPIC_AI_DETECTION:
                self.ai_data = payload
            elif msg.topic == TOPIC_CAM_STATUS:
                self.cam_data = payload

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "connected": self.connected,
                "sensor": dict(self.sensor_data),
                "ai": dict(self.ai_data),
                "cam": dict(self.cam_data),
                "last_rx": self.last_rx_time,
            }

    def publish_cmd(self, topic: str, cmd: str, value: int) -> None:
        if self.connected:
            self._client.publish(topic, json.dumps({"cmd": cmd, "value": value}), qos=0)


@st.cache_resource
def load_ml_model():
    if not MODEL_PATH.exists():
        train_and_save_model()
    return joblib.load(MODEL_PATH)


@st.cache_resource
def get_mqtt_bridge() -> MqttMonitorBridge:
    return MqttMonitorBridge()


def generate_simulated_reading(prev_dist: float) -> Dict[str, Any]:
    step = random.uniform(-22.0, 22.0)
    dist_cm = max(12.0, min(180.0, prev_dist + step))
    person = 1 if (dist_cm < 110.0 and random.random() < 0.75) or random.random() < 0.25 else 0
    obj = "person" if person == 1 else random.choice(["-", "bottle", "cup"])
    conf = round(random.uniform(0.60, 0.96), 3) if person == 1 else round(random.uniform(0.0, 0.40), 3)
    return {
        "distance_cm": round(dist_cm, 1),
        "distance_m": round(dist_cm / 100.0, 2),
        "relay_on": dist_cm <= 50.0,
        "object": obj,
        "person_detected": person,
        "confidence": conf,
        "timestamp": datetime.now().strftime("%H:%M:%S"),
    }


def main() -> None:
    st.set_page_config(
        page_title="Pantau IoT & AI Keamanan Jarak",
        layout="wide",
    )

    model = load_ml_model()
    bridge = get_mqtt_bridge()

    if "history" not in st.session_state:
        st.session_state.history = []
    if "sim_last_dist" not in st.session_state:
        st.session_state.sim_last_dist = 95.0

    with st.sidebar:
        st.header("Pengaturan Koneksi")
        sim_mode = st.toggle("Simulation Mode (Tanpa Hardware)", value=False)
        auto_refresh = st.toggle("Auto-Refresh (2 detik)", value=True)

        st.divider()
        snap = bridge.snapshot()
        if sim_mode:
            st.info("Sumber Data: Simulasi Acak Terkendali")
        else:
            status_conn = "Terhubung" if snap["connected"] else "Menghubungkan..."
            st.write(f"**Broker MQTT:** `{MQTT_BROKER}:{MQTT_PORT}`")
            st.write(f"**Status Koneksi:** {status_conn}")
            st.write(f"**Data Terakhir:** {snap['last_rx']}")

            cam_info = snap["cam"]
            if cam_info.get("ip"):
                st.write(f"**IP ESP32-CAM:** `{cam_info['ip']}`")

            st.divider()
            st.subheader("Kontrol Perangkat")
            c1, c2 = st.columns(2)
            with c1:
                if st.button("Relay ON", use_container_width=True):
                    bridge.publish_cmd(TOPIC_ESP32_CMD, "relay", 1)
                if st.button("Flash ON", use_container_width=True):
                    bridge.publish_cmd(TOPIC_CAM_CMD, "flash", 1)
            with c2:
                if st.button("Relay OFF", use_container_width=True):
                    bridge.publish_cmd(TOPIC_ESP32_CMD, "relay", 0)
                if st.button("Flash OFF", use_container_width=True):
                    bridge.publish_cmd(TOPIC_CAM_CMD, "flash", 0)

        st.divider()
        if st.button("Reset Riwayat Grafik", use_container_width=True):
            st.session_state.history = []
            st.rerun()

    st.title("Dashboard Pemantauan IoT & AI Deteksi Risiko")
    st.caption("Pemantauan sensor jarak ultrasonik ESP32, deteksi kamera AI, dan klasifikasi risiko real-time (RandomForest).")

    if sim_mode:
        reading = generate_simulated_reading(st.session_state.sim_last_dist)
        st.session_state.sim_last_dist = reading["distance_cm"]
        has_valid_data = True
    else:
        sensor = snap["sensor"]
        ai = snap["ai"]
        raw_dist = sensor.get("distance_cm", -1)
        has_valid_data = isinstance(raw_dist, (int, float)) and raw_dist >= 0
        obj_name = str(ai.get("object", "-"))
        conf_val = float(ai.get("confidence", 0.0))
        person_flag = 1 if obj_name.lower() == "person" else 0
        reading = {
            "distance_cm": float(raw_dist) if has_valid_data else 0.0,
            "distance_m": float(sensor.get("distance_m", 0.0)) if has_valid_data else 0.0,
            "relay_on": bool(sensor.get("relay_on", False)),
            "object": obj_name,
            "person_detected": person_flag,
            "confidence": conf_val,
            "timestamp": snap["last_rx"] if snap["last_rx"] != "-" else datetime.now().strftime("%H:%M:%S"),
        }

    if has_valid_data:
        features = pd.DataFrame(
            [
                {
                    "distance_cm": reading["distance_cm"],
                    "person_detected": reading["person_detected"],
                    "confidence": reading["confidence"],
                }
            ]
        )
        pred_class = str(model.predict(features)[0])
        probs = model.predict_proba(features)[0]
        class_idx = list(model.classes_).index(pred_class)
        pred_prob = float(probs[class_idx]) * 100.0

        st.session_state.history.append(
            {
                "Waktu": reading["timestamp"],
                "Jarak (cm)": reading["distance_cm"],
                "Confidence AI (%)": round(reading["confidence"] * 100.0, 1),
                "Objek": reading["object"],
                "Prediksi": pred_class,
            }
        )
        if len(st.session_state.history) > 100:
            st.session_state.history = st.session_state.history[-100:]
    else:
        pred_class = "AMAN"
        pred_prob = 0.0

    style = STATUS_STYLES.get(pred_class, STATUS_STYLES["AMAN"])
    if has_valid_data:
        st.markdown(
            f"""
            <div style="background-color:{style['bg']};border-left:6px solid {style['border']};
                        padding:14px 18px;border-radius:6px;margin-bottom:16px;">
                <div style="font-size:13px;font-weight:600;color:{style['text']};text-transform:uppercase;">
                    Status Prediksi Model AI
                </div>
                <div style="font-size:26px;font-weight:700;color:{style['text']};margin:2px 0;">
                    {pred_class} ({pred_prob:.1f}%)
                </div>
                <div style="font-size:14px;color:{style['text']};">
                    {style['desc']}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    else:
        st.warning("Menunggu data sensor masuk dari broker MQTT. Aktifkan Simulation Mode di sidebar jika ingin uji coba tanpa hardware.")

    col1, col2, col3, col4 = st.columns(4)
    with col1:
        delta_cm = round(reading["distance_cm"] - 120.0, 1) if has_valid_data else None
        st.metric(
            label="Jarak Sensor",
            value=f"{reading['distance_cm']:.1f} cm" if has_valid_data else "-",
            delta=f"{delta_cm:+.1f} cm dari batas aman" if delta_cm is not None else None,
        )
    with col2:
        st.metric(
            label="Jarak (Meter)",
            value=f"{reading['distance_m']:.2f} m" if has_valid_data else "-",
            delta="Relay ON" if reading["relay_on"] else "Relay OFF",
            delta_color="inverse" if reading["relay_on"] else "normal",
        )
    with col3:
        st.metric(
            label="Objek Kamera AI",
            value=reading["object"].upper() if reading["object"] != "-" else "TIDAK ADA",
            delta=f"Keyakinan {reading['confidence'] * 100:.1f}%" if reading["confidence"] > 0 else "Standby",
        )
    with col4:
        st.metric(
            label="Kelas Risiko (ML)",
            value=pred_class if has_valid_data else "-",
            delta=f"Probabilitas {pred_prob:.1f}%" if has_valid_data else None,
        )

    st.subheader("Grafik Historis Jarak Sensor")
    if st.session_state.history:
        df_hist = pd.DataFrame(st.session_state.history)
        fig = go.Figure()
        fig.add_trace(
            go.Scatter(
                x=list(range(len(df_hist))),
                y=df_hist["Jarak (cm)"],
                mode="lines+markers",
                name="Jarak (cm)",
                line=dict(color="#2563eb", width=2.5),
                marker=dict(size=6),
                text=df_hist["Waktu"] + " | " + df_hist["Prediksi"],
                hovertemplate="Waktu: %{text}<br>Jarak: %{y:.1f} cm<extra></extra>",
            )
        )
        fig.add_hline(y=50.0, line_dash="dash", line_color="#dc2626", annotation_text="Batas Bahaya (50 cm)")
        fig.add_hline(y=120.0, line_dash="dash", line_color="#16a34a", annotation_text="Batas Aman (120 cm)")
        fig.update_layout(
            xaxis_title="Urutan Pembacaan",
            yaxis_title="Jarak (cm)",
            height=360,
            margin=dict(l=20, r=20, t=20, b=20),
            yaxis=dict(range=[0, max(160, float(df_hist["Jarak (cm)"].max()) + 20)]),
        )
        st.plotly_chart(fig, use_container_width=True)

        with st.expander("Tabel Riwayat Pembacaan Terbaru", expanded=False):
            st.dataframe(df_hist.iloc[::-1].reset_index(drop=True), use_container_width=True, height=220)
    else:
        st.info("Belum ada riwayat pembacaan untuk ditampilkan.")

    if auto_refresh:
        time.sleep(2)
        st.rerun()


if __name__ == "__main__":
    main()
