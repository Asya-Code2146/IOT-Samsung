from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
MODELS_DIR = BASE_DIR / "models"

CAMERA_SOURCE = "http://192.168.1.18:81/stream"

FALLBACK_TO_WEBCAM = True

PREVIEW_WIDTH = 640
PREVIEW_HEIGHT = 480

MODEL_PATH = MODELS_DIR / "detect.tflite"
LABELS_PATH = MODELS_DIR / "labelmap.txt"

AUTO_DOWNLOAD_MODEL = True
DEFAULT_MODEL_URL = (
    "https://storage.googleapis.com/download.tensorflow.org/models/tflite/"
    "coco_ssd_mobilenet_v1_1.0_quant_2018_06_29.zip"
)

CONFIDENCE_THRESHOLD = 0.50

TARGET_OBJECTS = {"person", "bottle", "cell phone", "cup"}

NUM_THREADS = 4

MQTT_BROKER = "broker.hivemq.com"
MQTT_PORT = 1883

MQTT_USERNAME = None
MQTT_PASSWORD = None

MQTT_TOPIC_PREFIX = "ai_iot/lks_project"

TOPIC_AI_DETECTION = f"{MQTT_TOPIC_PREFIX}/ai/detection"
TOPIC_ESP32_SENSOR = f"{MQTT_TOPIC_PREFIX}/esp32/sensor"
TOPIC_ESP32_ACTUATOR = f"{MQTT_TOPIC_PREFIX}/esp32/cmd"
TOPIC_CAM_STATUS = f"{MQTT_TOPIC_PREFIX}/cam/status"
TOPIC_CAM_COMMAND = f"{MQTT_TOPIC_PREFIX}/cam/cmd"

MQTT_PUBLISH_COOLDOWN_SEC = 1.0
