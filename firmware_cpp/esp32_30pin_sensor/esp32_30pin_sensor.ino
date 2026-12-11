#include <WiFi.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>

const char* WIFI_SSID     = "YOUR_WIFI_SSID";
const char* WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";

const char* MQTT_BROKER   = "broker.hivemq.com";
const int   MQTT_PORT     = 1883;
const char* MQTT_USER     = "";
const char* MQTT_PASS     = "";

#define TOPIC_PREFIX "ai_iot/lks_project"
const char* TOPIC_AI_DETECTION   = TOPIC_PREFIX "/ai/detection";
const char* TOPIC_ESP32_SENSOR   = TOPIC_PREFIX "/esp32/sensor";
const char* TOPIC_ESP32_ACTUATOR = TOPIC_PREFIX "/esp32/cmd";

const int PIN_TRIG       = 5;
const int PIN_ECHO       = 18;
const int PIN_ANALOG     = 34;

const int PIN_RELAY      = 19;
const int PIN_BUZZER     = 32;
const int PIN_LED        = 2;
const int PIN_LED_MERAH  = 27;
const int PIN_LED_KUNING = 26;
const int PIN_LED_HIJAU  = 25;

const int UART_RX_PIN    = 16;
const int UART_TX_PIN    = 17;
const long UART_BAUD     = 115200;

const bool RELAY_ACTIVE_LOW  = true;
const bool LED_ACTIVE_LOW    = true;
const bool BUZZER_ACTIVE_LOW = true;
const bool BUZZER_PASSIVE    = false;

const char* TARGET_OBJECT = "person";

const float DISTANCE_DANGER_CM = 50.0;
const float DISTANCE_SAFE_CM   = 120.0;

const unsigned long AUTO_HOLD_MS          = 3000;
const unsigned long SENSOR_INTERVAL_MS    = 500;
const unsigned long UART_FOTO_INTERVAL_MS = 2000;

WiFiClient espClient;
PubSubClient mqtt(espClient);

unsigned long lastSensorSend = 0;
unsigned long lastMqttRetry  = 0;
unsigned long lastWifiRetry  = 0;
unsigned long lastUartFoto   = 0;
unsigned long autoTriggerEnd = 0;
bool manualRelayOverride = false;
bool manualRelayState    = false;
bool wasBahaya           = false;
String currentStatus     = "AMAN";

void setLedPin(int pin, bool on) {
  if (LED_ACTIVE_LOW) {
    digitalWrite(pin, on ? LOW : HIGH);
  } else {
    digitalWrite(pin, on ? HIGH : LOW);
  }
}

void setBuzzerLevel(int level) {
  if (BUZZER_PASSIVE) {
    if (level >= 2) {
      tone(PIN_BUZZER, 2500);
    } else if (level == 1) {
      tone(PIN_BUZZER, 1000);
    } else {
      noTone(PIN_BUZZER);
    }
  } else {
    if (level >= 2) {
      analogWrite(PIN_BUZZER, BUZZER_ACTIVE_LOW ? 0 : 255);
    } else if (level == 1) {
      analogWrite(PIN_BUZZER, BUZZER_ACTIVE_LOW ? 180 : 80);
    } else {
      analogWrite(PIN_BUZZER, BUZZER_ACTIVE_LOW ? 255 : 0);
    }
  }
}

int getBuzzerLevelForStatus(const String& status) {
  if (status == "BAHAYA") return 2;
  if (status == "WASPADA") return 1;
  return 0;
}

void updateWarningOutputs(const char* status) {
  currentStatus = String(status);
  bool isAman    = (strcmp(status, "AMAN") == 0);
  bool isWaspada = (strcmp(status, "WASPADA") == 0);
  bool isBahaya  = (strcmp(status, "BAHAYA") == 0);

  setLedPin(PIN_LED_HIJAU,  isAman);
  setLedPin(PIN_LED_KUNING, isWaspada);
  setLedPin(PIN_LED_MERAH,  isBahaya);

  setBuzzerLevel(getBuzzerLevelForStatus(currentStatus));
}

void setRelay(bool on) {
  if (RELAY_ACTIVE_LOW) {
    digitalWrite(PIN_RELAY, on ? LOW : HIGH);
  } else {
    digitalWrite(PIN_RELAY, on ? HIGH : LOW);
  }
  digitalWrite(PIN_LED, on ? HIGH : LOW);
}

float readSingleDistanceCm() {
  digitalWrite(PIN_TRIG, LOW);
  delayMicroseconds(2);
  digitalWrite(PIN_TRIG, HIGH);
  delayMicroseconds(10);
  digitalWrite(PIN_TRIG, LOW);

  long duration = pulseIn(PIN_ECHO, HIGH, 25000);
  if (duration == 0) {
    return -1.0;
  }
  return (duration * 0.0343f) / 2.0f;
}

float readDistanceCm() {
  float samples[3];
  int validCount = 0;
  for (int i = 0; i < 3; i++) {
    float d = readSingleDistanceCm();
    if (d >= 0.0f) {
      samples[validCount++] = d;
    }
    if (i < 2) delay(15);
  }
  if (validCount == 0) return -1.0;
  if (validCount == 1) return samples[0];
  if (validCount == 2) return (samples[0] + samples[1]) / 2.0f;

  if (samples[0] > samples[1]) { float t = samples[0]; samples[0] = samples[1]; samples[1] = t; }
  if (samples[1] > samples[2]) { float t = samples[1]; samples[1] = samples[2]; samples[2] = t; }
  if (samples[0] > samples[1]) { float t = samples[0]; samples[0] = samples[1]; samples[1] = t; }
  return samples[1];
}

const char* getDistanceStatus(float distCm) {
  if (distCm < 0.0f) {
    return "NO_SENSOR";
  } else if (distCm <= DISTANCE_DANGER_CM) {
    return "BAHAYA";
  } else if (distCm < DISTANCE_SAFE_CM) {
    return "WASPADA";
  } else {
    return "AMAN";
  }
}

void onMqttMessage(char* topic, byte* payload, unsigned int length) {
  String msg;
  msg.reserve(length + 1);
  for (unsigned int i = 0; i < length; i++) {
    msg += (char)payload[i];
  }

#if ARDUINOJSON_VERSION_MAJOR >= 7
  JsonDocument doc;
#else
  StaticJsonDocument<256> doc;
#endif

  DeserializationError err = deserializeJson(doc, msg);
  if (err) {
    Serial.print("[MQTT] JSON tidak valid: ");
    Serial.println(err.c_str());
    return;
  }

  String topicStr(topic);

  if (topicStr == TOPIC_AI_DETECTION) {
    const char* obj = doc["object"] | "";
    float conf      = doc["confidence"] | 0.0f;
    bool matched    = doc["target_matched"] | false;

    Serial.printf("[AI] Terdeteksi: %s (%.1f%%)\n", obj, conf * 100.0f);

    if (matched || String(obj).equalsIgnoreCase(TARGET_OBJECT)) {
      if (currentStatus != "AMAN") {
        autoTriggerEnd = millis() + AUTO_HOLD_MS;
        if (!manualRelayOverride) {
          setRelay(true);
          setBuzzerLevel(2);
          delay(80);
          setBuzzerLevel(getBuzzerLevelForStatus(currentStatus));
        }
      }
    }
  } else if (topicStr == TOPIC_ESP32_ACTUATOR) {
    const char* cmd = doc["cmd"] | "";
    int val         = doc["value"] | 0;

    if (String(cmd) == "relay") {
      manualRelayOverride = true;
      manualRelayState    = (val == 1);
      setRelay(manualRelayState);
      Serial.printf("[CMD] Relay manual -> %s\n", manualRelayState ? "ON" : "OFF");
    } else if (String(cmd) == "auto") {
      manualRelayOverride = false;
      Serial.println("[CMD] Kembali ke mode otomatis AI");
    }
  }
}

void connectWiFi() {
  if (WiFi.status() == WL_CONNECTED) return;
  unsigned long now = millis();
  if (lastWifiRetry != 0 && now - lastWifiRetry < 10000) return;

  lastWifiRetry = now;
  Serial.printf("[WIFI] Menghubungkan ke %s...\n", WIFI_SSID);
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
}

void ensureMqttConnected() {
  if (mqtt.connected()) return;
  if (WiFi.status() != WL_CONNECTED) return;
  if (millis() - lastMqttRetry < 3000) return;

  lastMqttRetry = millis();
  String clientId = "esp32_30pin_" + String((uint32_t)ESP.getEfuseMac(), HEX);
  Serial.printf("[MQTT] Menghubungkan ke %s...\n", MQTT_BROKER);

  bool ok = false;
  if (strlen(MQTT_USER) > 0) {
    ok = mqtt.connect(clientId.c_str(), MQTT_USER, MQTT_PASS);
  } else {
    ok = mqtt.connect(clientId.c_str());
  }

  if (ok) {
    Serial.println("[MQTT] Terhubung!");
    mqtt.subscribe(TOPIC_AI_DETECTION);
    mqtt.subscribe(TOPIC_ESP32_ACTUATOR);
  } else {
    Serial.printf("[MQTT] Gagal, rc=%d\n", mqtt.state());
  }
}

void setup() {
  Serial.begin(115200);
  Serial2.begin(UART_BAUD, SERIAL_8N1, UART_RX_PIN, UART_TX_PIN);
  delay(300);
  Serial.println("\n=== ESP32 30-Pin Sensor, Aktuator & UART ===");

  pinMode(PIN_TRIG, OUTPUT);
  pinMode(PIN_ECHO, INPUT);
  pinMode(PIN_ANALOG, INPUT);
  pinMode(PIN_RELAY, OUTPUT);
  pinMode(PIN_BUZZER, OUTPUT);
  pinMode(PIN_LED, OUTPUT);
  pinMode(PIN_LED_MERAH, OUTPUT);
  pinMode(PIN_LED_KUNING, OUTPUT);
  pinMode(PIN_LED_HIJAU, OUTPUT);

  setRelay(false);
  setBuzzerLevel(0);
  setLedPin(PIN_LED_MERAH, false);
  setLedPin(PIN_LED_KUNING, false);
  setLedPin(PIN_LED_HIJAU, false);

  connectWiFi();
  mqtt.setServer(MQTT_BROKER, MQTT_PORT);
  mqtt.setBufferSize(512);
  mqtt.setCallback(onMqttMessage);
}

void loop() {
  connectWiFi();
  ensureMqttConnected();
  mqtt.loop();

  unsigned long now = millis();

  if (!manualRelayOverride && autoTriggerEnd > 0 && (long)(now - autoTriggerEnd) >= 0) {
    autoTriggerEnd = 0;
    setRelay(false);
  }

  if (now - lastSensorSend >= SENSOR_INTERVAL_MS) {
    lastSensorSend = now;

    float distCm       = readDistanceCm();
    float distM        = (distCm < 0.0f) ? -1.0f : (distCm / 100.0f);
    const char* status = getDistanceStatus(distCm);
    bool isAman        = (strcmp(status, "AMAN") == 0);
    bool isDanger      = (strcmp(status, "BAHAYA") == 0);

    updateWarningOutputs(status);

    if (isDanger) {
      if (!wasBahaya || (now - lastUartFoto >= UART_FOTO_INTERVAL_MS)) {
        Serial2.println("FOTO");
        lastUartFoto = now;
        Serial.println("[UART] Kirim perintah: FOTO");
      }
    }
    wasBahaya = isDanger;

    if (!manualRelayOverride) {
      if (isAman) {
        autoTriggerEnd = 0;
        setRelay(false);
      } else if (autoTriggerEnd == 0) {
        setRelay(isDanger);
      }
    }

    if (distCm >= 0.0f) {
      Serial.printf("[SENSOR] Jarak: %.2f m (%.1f cm) -> %s\n", distM, distCm, status);
    } else {
      Serial.println("[SENSOR] Ultrasonik tidak terbaca (-1), cek kabel VCC/TRIG/ECHO/GND");
    }

    if (mqtt.connected()) {
#if ARDUINOJSON_VERSION_MAJOR >= 7
      JsonDocument doc;
#else
      StaticJsonDocument<256> doc;
#endif
      doc["distance_cm"] = (distCm < 0.0f) ? -1 : round(distCm * 10.0f) / 10.0f;
      doc["distance_m"]  = (distM < 0.0f) ? -1 : round(distM * 100.0f) / 100.0f;
      doc["status"]      = status;
      doc["near_alert"]  = isDanger;
      doc["relay_on"]    = (digitalRead(PIN_LED) == HIGH);

      char out[256];
      serializeJson(doc, out);
      mqtt.publish(TOPIC_ESP32_SENSOR, out);
    }
  }
}
