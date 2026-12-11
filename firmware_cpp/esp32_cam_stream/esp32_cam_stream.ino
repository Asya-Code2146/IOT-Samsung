#include "esp_camera.h"
#include "esp_http_server.h"
#include "soc/soc.h"
#include "soc/rtc_cntl_reg.h"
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
const char* TOPIC_CAM_STATUS  = TOPIC_PREFIX "/cam/status";
const char* TOPIC_CAM_COMMAND = TOPIC_PREFIX "/cam/cmd";

const framesize_t CAMERA_FRAME_SIZE = FRAMESIZE_QVGA;
const int CAMERA_JPEG_QUALITY = 15;
const unsigned long STATUS_INTERVAL_MS = 5000;

const int UART_RX_PIN  = 14;
const int UART_TX_PIN  = 15;
const long UART_BAUD   = 115200;

#define PWDN_GPIO_NUM     32
#define RESET_GPIO_NUM    -1
#define XCLK_GPIO_NUM      0
#define SIOD_GPIO_NUM     26
#define SIOC_GPIO_NUM     27

#define Y9_GPIO_NUM       35
#define Y8_GPIO_NUM       34
#define Y7_GPIO_NUM       39
#define Y6_GPIO_NUM       36
#define Y5_GPIO_NUM       21
#define Y4_GPIO_NUM       19
#define Y3_GPIO_NUM       18
#define Y2_GPIO_NUM        5
#define VSYNC_GPIO_NUM    25
#define HREF_GPIO_NUM     23
#define PCLK_GPIO_NUM     22

#define FLASH_LED_PIN      4

WiFiClient espClient;
PubSubClient mqtt(espClient);
httpd_handle_t stream_httpd = NULL;
httpd_handle_t index_httpd  = NULL;

unsigned long lastStatusSend = 0;
unsigned long lastMqttRetry  = 0;
unsigned long lastWifiRetry  = 0;
bool flashOn = false;
String uartBuffer = "";

#define PART_BOUNDARY "123456789000000000000987654321"
static const char* STREAM_CONTENT_TYPE = "multipart/x-mixed-replace;boundary=" PART_BOUNDARY;
static const char* STREAM_BOUNDARY     = "\r\n--" PART_BOUNDARY "\r\n";
static const char* STREAM_PART         = "Content-Type: image/jpeg\r\nContent-Length: %u\r\n\r\n";

static esp_err_t stream_handler(httpd_req_t* req) {
  camera_fb_t* fb = NULL;
  esp_err_t res   = ESP_OK;
  char part_buf[64];

  res = httpd_resp_set_type(req, STREAM_CONTENT_TYPE);
  if (res != ESP_OK) return res;
  httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");

  while (true) {
    fb = esp_camera_fb_get();
    if (!fb) {
      Serial.println("[CAM] Gagal mengambil frame");
      res = ESP_FAIL;
      break;
    }

    size_t hlen = snprintf(part_buf, sizeof(part_buf), STREAM_PART, fb->len);
    res = httpd_resp_send_chunk(req, STREAM_BOUNDARY, strlen(STREAM_BOUNDARY));
    if (res == ESP_OK) res = httpd_resp_send_chunk(req, part_buf, hlen);
    if (res == ESP_OK) res = httpd_resp_send_chunk(req, (const char*)fb->buf, fb->len);

    esp_camera_fb_return(fb);
    if (res != ESP_OK) break;
    vTaskDelay(1);
  }
  return res;
}

static esp_err_t capture_handler(httpd_req_t* req) {
  camera_fb_t* fb = esp_camera_fb_get();
  if (!fb) {
    httpd_resp_send_500(req);
    return ESP_FAIL;
  }
  httpd_resp_set_type(req, "image/jpeg");
  httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
  esp_err_t res = httpd_resp_send(req, (const char*)fb->buf, fb->len);
  esp_camera_fb_return(fb);
  return res;
}

static esp_err_t index_handler(httpd_req_t* req) {
  String ip = WiFi.localIP().toString();
  String html = "<html><body><h3>ESP32-CAM Aktif</h3>"
                "<p>Stream URL: <code>http://" + ip + ":81/stream</code></p>"
                "<img src='http://" + ip + ":81/stream' style='max-width:100%;'/>"
                "</body></html>";
  httpd_resp_set_type(req, "text/html");
  return httpd_resp_send(req, html.c_str(), html.length());
}

void startCameraServers() {
  httpd_config_t config_http = HTTPD_DEFAULT_CONFIG();
  config_http.server_port = 80;
  if (httpd_start(&index_httpd, &config_http) == ESP_OK) {
    httpd_uri_t index_uri   = { "/", HTTP_GET, index_handler, NULL };
    httpd_uri_t capture_uri = { "/capture", HTTP_GET, capture_handler, NULL };
    httpd_register_uri_handler(index_httpd, &index_uri);
    httpd_register_uri_handler(index_httpd, &capture_uri);
  }

  httpd_config_t config_stream = HTTPD_DEFAULT_CONFIG();
  config_stream.server_port = 81;
  config_stream.ctrl_port   = 32769;
  if (httpd_start(&stream_httpd, &config_stream) == ESP_OK) {
    httpd_uri_t stream_uri = { "/stream", HTTP_GET, stream_handler, NULL };
    httpd_register_uri_handler(stream_httpd, &stream_uri);
  }
}

bool initCamera() {
  camera_config_t config;
  config.ledc_channel = LEDC_CHANNEL_0;
  config.ledc_timer   = LEDC_TIMER_0;
  config.pin_d0       = Y2_GPIO_NUM;
  config.pin_d1       = Y3_GPIO_NUM;
  config.pin_d2       = Y4_GPIO_NUM;
  config.pin_d3       = Y5_GPIO_NUM;
  config.pin_d4       = Y6_GPIO_NUM;
  config.pin_d5       = Y7_GPIO_NUM;
  config.pin_d6       = Y8_GPIO_NUM;
  config.pin_d7       = Y9_GPIO_NUM;
  config.pin_xclk     = XCLK_GPIO_NUM;
  config.pin_pclk     = PCLK_GPIO_NUM;
  config.pin_vsync    = VSYNC_GPIO_NUM;
  config.pin_href     = HREF_GPIO_NUM;
  config.pin_sccb_sda = SIOD_GPIO_NUM;
  config.pin_sccb_scl = SIOC_GPIO_NUM;
  config.pin_pwdn     = PWDN_GPIO_NUM;
  config.pin_reset    = RESET_GPIO_NUM;
  config.xclk_freq_hz = 20000000;
  config.pixel_format = PIXFORMAT_JPEG;

  if (psramFound()) {
    config.frame_size   = CAMERA_FRAME_SIZE;
    config.jpeg_quality = CAMERA_JPEG_QUALITY;
    config.fb_count     = 2;
    config.grab_mode    = CAMERA_GRAB_LATEST;
  } else {
    config.frame_size   = FRAMESIZE_QVGA;
    config.jpeg_quality = 16;
    config.fb_count     = 1;
  }

  esp_err_t err = esp_camera_init(&config);
  if (err != ESP_OK) {
    Serial.printf("[CAM] Init gagal, error 0x%x\n", err);
    return false;
  }
  return true;
}

void capturePhotoFromUart() {
  digitalWrite(FLASH_LED_PIN, HIGH);
  delay(40);
  camera_fb_t* fb = esp_camera_fb_get();
  if (!flashOn) {
    digitalWrite(FLASH_LED_PIN, LOW);
  }
  if (!fb) {
    Serial.println("[UART] Gagal jepret foto");
    Serial2.println("FOTO_ERR");
    return;
  }
  Serial.printf("[UART] Perintah FOTO diterima -> Foto dijepret (%u bytes)\n", (unsigned int)fb->len);
  esp_camera_fb_return(fb);
  Serial2.println("FOTO_OK");
}

void handleUartCommand() {
  while (Serial2.available() > 0) {
    char c = (char)Serial2.read();
    if (c == '\r') continue;
    if (c == '\n') {
      uartBuffer.trim();
      if (uartBuffer.equalsIgnoreCase("FOTO")) {
        capturePhotoFromUart();
      }
      uartBuffer = "";
    } else {
      uartBuffer += c;
      if (uartBuffer.length() > 64) {
        uartBuffer = "";
      }
    }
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
  if (deserializeJson(doc, msg)) return;

  String cmd = doc["cmd"] | "";
  int val    = doc["value"] | 0;

  if (cmd == "flash") {
    flashOn = (val == 1);
    digitalWrite(FLASH_LED_PIN, flashOn ? HIGH : LOW);
    Serial.printf("[CAM] Flash LED -> %s\n", flashOn ? "ON" : "OFF");
  } else if (cmd == "restart") {
    Serial.println("[CAM] Restart oleh perintah MQTT...");
    delay(200);
    ESP.restart();
  }
}

void publishCamStatus() {
  if (!mqtt.connected() || WiFi.status() != WL_CONNECTED) return;

#if ARDUINOJSON_VERSION_MAJOR >= 7
  JsonDocument doc;
#else
  StaticJsonDocument<256> doc;
#endif
  String ip = WiFi.localIP().toString();
  doc["status"]     = "online";
  doc["ip"]         = ip;
  doc["stream_url"] = "http://" + ip + ":81/stream";
  doc["flash"]      = flashOn;

  char out[256];
  serializeJson(doc, out);
  mqtt.publish(TOPIC_CAM_STATUS, out);
}

void connectWiFi() {
  if (WiFi.status() == WL_CONNECTED) return;
  unsigned long now = millis();
  if (lastWifiRetry != 0 && now - lastWifiRetry < 10000) return;

  lastWifiRetry = now;
  Serial.printf("[WIFI] Menghubungkan ke %s...\n", WIFI_SSID);
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
}

void ensureMqttConnected() {
  if (mqtt.connected() || WiFi.status() != WL_CONNECTED) return;
  if (millis() - lastMqttRetry < 3000) return;

  lastMqttRetry = millis();
  String clientId = "esp32_cam_" + String((uint32_t)ESP.getEfuseMac(), HEX);

  bool ok = (strlen(MQTT_USER) > 0)
    ? mqtt.connect(clientId.c_str(), MQTT_USER, MQTT_PASS)
    : mqtt.connect(clientId.c_str());

  if (ok) {
    Serial.println("[MQTT] Terhubung!");
    mqtt.subscribe(TOPIC_CAM_COMMAND);
    publishCamStatus();
  }
}

void setup() {
  WRITE_PERI_REG(RTC_CNTL_BROWN_OUT_REG, 0);

  Serial.begin(115200);
  Serial2.begin(UART_BAUD, SERIAL_8N1, UART_RX_PIN, UART_TX_PIN);
  delay(300);
  Serial.println("\n=== ESP32-CAM Stream, MQTT & UART ===");

  pinMode(FLASH_LED_PIN, OUTPUT);
  digitalWrite(FLASH_LED_PIN, LOW);

  if (!initCamera()) {
    Serial.println("[ERROR] Kamera gagal start. Cek kabel fleksibel kamera & PSRAM!");
    return;
  }

  connectWiFi();
  startCameraServers();

  mqtt.setServer(MQTT_BROKER, MQTT_PORT);
  mqtt.setBufferSize(512);
  mqtt.setCallback(onMqttMessage);
}

void loop() {
  handleUartCommand();
  connectWiFi();
  ensureMqttConnected();
  mqtt.loop();

  if (mqtt.connected() && (millis() - lastStatusSend >= STATUS_INTERVAL_MS)) {
    lastStatusSend = millis();
    publishCamStatus();
  }
}
