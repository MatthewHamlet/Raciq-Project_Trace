/*
 * =====================================================================
 *  RACIQ — Camera Bridge (ESP32-S3-CAM N16R8)
 *  ESP32 = "mata + leher". Otak AI (YOLO) ada di laptop.
 * =====================================================================
 *
 *  ALUR
 *  ----
 *  ESP32 --(USB, frame JPEG + sudut servo saat foto diambil)--> Laptop
 *  Laptop: YOLO deteksi wajah & rempah -> hitung sudut baru
 *  Laptop --(USB, perintah teks "PT 102.5 88.0")--> ESP32 -> servo bergerak halus
 *
 *  PROTOKOL ESP32 -> LAPTOP (biner, supaya JPEG tidak rusak)
 *  ------------------------------------------------------
 *  [0xA5][0x5A][type:1][len:4, little-endian][payload:len]
 *    type 1 = FRAME : int16 pan*10, int16 tilt*10, lalu data JPEG
 *    type 2 = JSON  : teks status / error
 *  Stream hanya jalan setelah laptop mengirim START, jadi Serial Monitor
 *  biasa tetap bisa dipakai untuk kalibrasi servo.
 *
 *  PERINTAH LAPTOP -> ESP32 (teks, akhiri newline)
 *  ----------------------------------------------
 *  START / STOP          mulai / hentikan stream gambar
 *  PT <pan> <tilt>       target sudut servo (derajat), mis. PT 100 90
 *  CENTER                ke posisi netral
 *  SPEED <deg/s>         kecepatan maksimum servo (default 125)
 *  SIZE QVGA|VGA         resolusi kamera (QVGA 320x240 paling lancar)
 *  QUALITY <10..40>      kualitas JPEG (angka besar = file kecil)
 *  SAVE <1|2>            simpan posisi sekarang sebagai preset
 *  PRESET <1|2>          pindah ke preset
 *  OLED <baris1>|<baris2>  tulis teks di OLED (dari aplikasi laptop)
 *  STATUS / PING
 *
 *  Keamanan: kalau laptop diam > 3 detik saat streaming (kabel lepas /
 *  program crash), stream berhenti dan servo diam di posisi terakhir.
 *
 *  SETTING ARDUINO IDE
 *  -------------------
 *  esp32 by Espressif 2.0.17 (atau 3.x juga bisa, sketch ini tidak pakai ESP-DL)
 *  Board: ESP32S3 Dev Module | USB CDC On Boot: Enabled | USB Mode: Hardware CDC and JTAG
 *  Flash: 16MB | PSRAM: OPI PSRAM | Partition: Huge APP
 *  Library: ESP32Servo, Adafruit SSD1306, Adafruit GFX
 * =====================================================================
 */

#include "esp_camera.h"
#include <ESP32Servo.h>
#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <Preferences.h>

// ---------- PIN (dari raciq-pinser) ----------
#define PIN_OLED_SDA    38
#define PIN_OLED_SCL    39
#define PIN_MQ          1
#define PIN_DHT         2
#define PIN_SERVO_PAN   47   // kiri-kanan
#define PIN_SERVO_TILT  48   // atas-bawah

// ---------- PIN KAMERA (layout ESP32-S3-EYE / Freenove S3 CAM) ----------
#define CAM_PWDN   -1
#define CAM_RESET  -1
#define CAM_XCLK   15
#define CAM_SIOD    4
#define CAM_SIOC    5
#define CAM_Y9     16
#define CAM_Y8     17
#define CAM_Y7     18
#define CAM_Y6     12
#define CAM_Y5     10
#define CAM_Y4      8
#define CAM_Y3      9
#define CAM_Y2     11
#define CAM_VSYNC   6
#define CAM_HREF    7
#define CAM_PCLK   13
#define CAM_VFLIP    1
#define CAM_HMIRROR  0

// ---------- BATAS MEKANIK SERVO — hasil kalibrasi kalian ----------
#define PAN_MIN    20
#define PAN_MAX   160
#define TILT_MIN   60
#define TILT_MAX  140
#define PAN_HOME   90
#define TILT_HOME  95
#define SERVO_US_MIN  500
#define SERVO_US_MAX  2400

#define WATCHDOG_MS 3000

Adafruit_SSD1306 oled(128, 64, &Wire, -1);
bool oledOK = false;
Servo servoPan, servoTilt;
Preferences prefs;

volatile float panTarget = PAN_HOME, tiltTarget = TILT_HOME;
volatile float panNow = PAN_HOME, tiltNow = TILT_HOME;
volatile float maxDegPerSec = 125.0f;

bool streaming = false;
uint32_t lastCmdMs = 0, frames = 0, fpsMark = 0;
float fps = 0;
String oledL1 = "Menunggu", oledL2 = "laptop...";

// =====================================================================
//  SERVO (task 50 Hz, gerak halus dengan batas kecepatan)
// =====================================================================
int angleToUs(float a) {
  a = constrain(a, 0.0f, 180.0f);
  return SERVO_US_MIN + (int)((SERVO_US_MAX - SERVO_US_MIN) * a / 180.0f);
}

void servoTask(void *) {
  const float dt = 0.02f;
  for (;;) {
    float step = maxDegPerSec * dt;
    panNow  += constrain(panTarget  - panNow,  -step, step);
    tiltNow += constrain(tiltTarget - tiltNow, -step, step);
    servoPan.writeMicroseconds(angleToUs(panNow));
    servoTilt.writeMicroseconds(angleToUs(tiltNow));
    vTaskDelay(pdMS_TO_TICKS(20));
  }
}

void setTarget(float p, float t) {
  panTarget  = constrain(p, (float)PAN_MIN,  (float)PAN_MAX);
  tiltTarget = constrain(t, (float)TILT_MIN, (float)TILT_MAX);
}

// =====================================================================
//  PAKET KE LAPTOP
// =====================================================================
void sendPacket(uint8_t type, const uint8_t *a, uint32_t lenA, const uint8_t *b = nullptr, uint32_t lenB = 0) {
  uint32_t len = lenA + lenB;
  uint8_t hdr[7] = {0xA5, 0x5A, type, (uint8_t)len, (uint8_t)(len >> 8), (uint8_t)(len >> 16), (uint8_t)(len >> 24)};
  Serial.write(hdr, 7);
  if (lenA) Serial.write(a, lenA);
  if (lenB) Serial.write(b, lenB);
}

// JSON: saat streaming dibungkus paket; saat tidak, teks biasa (enak dibaca di Serial Monitor)
void sendJson(const String &s) {
  if (streaming) sendPacket(2, (const uint8_t *)s.c_str(), s.length());
  else Serial.println(s);
}

void sendStatus() {
  char buf[200];
  snprintf(buf, sizeof(buf),
           "{\"evt\":\"status\",\"pan\":%.1f,\"tilt\":%.1f,\"streaming\":%d,\"fps\":%.1f,"
           "\"limits\":[%d,%d,%d,%d],\"psram\":%d}",
           panNow, tiltNow, streaming, fps, PAN_MIN, PAN_MAX, TILT_MIN, TILT_MAX, psramFound());
  sendJson(buf);
}

// =====================================================================
//  KAMERA
// =====================================================================
bool initCamera() {
  camera_config_t c = {};
  c.ledc_channel = LEDC_CHANNEL_0;      // timer 0 untuk XCLK kamera
  c.ledc_timer   = LEDC_TIMER_0;
  c.pin_d0 = CAM_Y2; c.pin_d1 = CAM_Y3; c.pin_d2 = CAM_Y4; c.pin_d3 = CAM_Y5;
  c.pin_d4 = CAM_Y6; c.pin_d5 = CAM_Y7; c.pin_d6 = CAM_Y8; c.pin_d7 = CAM_Y9;
  c.pin_xclk = CAM_XCLK; c.pin_pclk = CAM_PCLK;
  c.pin_vsync = CAM_VSYNC; c.pin_href = CAM_HREF;
  c.pin_sccb_sda = CAM_SIOD; c.pin_sccb_scl = CAM_SIOC;
  c.pin_pwdn = CAM_PWDN; c.pin_reset = CAM_RESET;
  c.xclk_freq_hz = 20000000;
  c.pixel_format = PIXFORMAT_JPEG;
  c.frame_size   = FRAMESIZE_QVGA;
  c.jpeg_quality = 12;
  c.fb_count     = 2;
  c.fb_location  = CAMERA_FB_IN_PSRAM;
  c.grab_mode    = CAMERA_GRAB_LATEST;
  if (esp_camera_init(&c) != ESP_OK) return false;
  sensor_t *s = esp_camera_sensor_get();
  s->set_vflip(s, CAM_VFLIP);
  s->set_hmirror(s, CAM_HMIRROR);
  return true;
}

// =====================================================================
//  OLED
// =====================================================================
void drawOled() {
  if (!oledOK) return;
  oled.clearDisplay();
  oled.setTextColor(SSD1306_WHITE);
  oled.setTextSize(2); oled.setCursor(0, 0); oled.print("RACIQ");
  oled.setTextSize(1); oled.setCursor(72, 4); oled.print(streaming ? "LIVE" : "IDLE");
  oled.setCursor(0, 22); oled.print(oledL1);
  oled.setCursor(0, 36); oled.print(oledL2);
  oled.setCursor(0, 56); oled.printf("P:%3d T:%3d %4.1ffps", (int)panNow, (int)tiltNow, fps);
  oled.display();
}

// =====================================================================
//  PERINTAH
// =====================================================================
void handleLine(String line) {
  line.trim();
  if (!line.length()) return;
  lastCmdMs = millis();
  String up = line; up.toUpperCase();

  if (up == "START") { streaming = true; oledL1 = "Terhubung"; oledL2 = ""; }
  else if (up == "STOP") { streaming = false; }
  else if (up.startsWith("PT ")) {
    int sp = up.indexOf(' ', 3);
    if (sp > 0) setTarget(up.substring(3, sp).toFloat(), up.substring(sp + 1).toFloat());
    return;                                  // tanpa balasan: dikirim sering
  }
  else if (up == "CENTER") setTarget(PAN_HOME, TILT_HOME);
  else if (up.startsWith("SPEED ")) maxDegPerSec = constrain(up.substring(6).toFloat(), 10.0f, 400.0f);
  else if (up.startsWith("SIZE ")) {
    sensor_t *s = esp_camera_sensor_get();
    s->set_framesize(s, up.endsWith("VGA") && !up.endsWith("QVGA") ? FRAMESIZE_VGA : FRAMESIZE_QVGA);
  }
  else if (up.startsWith("QUALITY ")) {
    sensor_t *s = esp_camera_sensor_get();
    s->set_quality(s, constrain(up.substring(8).toInt(), 10, 40));
  }
  else if (up.startsWith("SAVE ")) {
    int n = up.substring(5).toInt();
    prefs.putFloat(("p" + String(n)).c_str(), panNow);
    prefs.putFloat(("t" + String(n)).c_str(), tiltNow);
  }
  else if (up.startsWith("PRESET ")) {
    int n = up.substring(7).toInt();
    setTarget(prefs.getFloat(("p" + String(n)).c_str(), PAN_HOME),
              prefs.getFloat(("t" + String(n)).c_str(), TILT_HOME));
  }
  else if (up.startsWith("OLED ")) {
    String t = line.substring(5);
    int bar = t.indexOf('|');
    oledL1 = bar >= 0 ? t.substring(0, bar) : t;
    oledL2 = bar >= 0 ? t.substring(bar + 1) : "";
    return;
  }
  else if (up == "PING") { sendJson("{\"evt\":\"pong\"}"); return; }
  else if (up != "STATUS") { sendJson("{\"evt\":\"error\",\"msg\":\"perintah tidak dikenal\"}"); return; }
  sendStatus();
}

void readSerial() {
  static String line;
  while (Serial.available()) {
    char ch = Serial.read();
    if (ch == '\n' || ch == '\r') { handleLine(line); line = ""; }
    else if (line.length() < 120) line += ch;
  }
}

// =====================================================================
//  SETUP & LOOP
// =====================================================================
void setup() {
  Serial.setTxBufferSize(32768);             // buffer besar untuk JPEG
  Serial.begin(2000000);                     // USB native: angka baud tidak berpengaruh
  delay(300);

  Wire.begin(PIN_OLED_SDA, PIN_OLED_SCL);
  oledOK = oled.begin(SSD1306_SWITCHCAPVCC, 0x3C);

  ESP32PWM::allocateTimer(1);                // timer 0 dipakai kamera
  ESP32PWM::allocateTimer(2);
  servoPan.setPeriodHertz(50);
  servoTilt.setPeriodHertz(50);
  servoPan.attach(PIN_SERVO_PAN, SERVO_US_MIN, SERVO_US_MAX);
  servoTilt.attach(PIN_SERVO_TILT, SERVO_US_MIN, SERVO_US_MAX);
  xTaskCreatePinnedToCore(servoTask, "servo", 4096, nullptr, 3, nullptr, 0);

  prefs.begin("raciq", false);

  if (!initCamera()) {
    oledL1 = "KAMERA ERROR"; oledL2 = "cek pin kamera"; drawOled();
    while (true) { Serial.println("{\"evt\":\"error\",\"msg\":\"kamera gagal init\"}"); delay(2000); readSerial(); }
  }
  Serial.println("{\"evt\":\"ready\",\"msg\":\"RACIQ camera bridge\"}");
  drawOled();
}

void loop() {
  readSerial();

  static uint32_t lastOled = 0;
  if (millis() - lastOled > 250) { drawOled(); lastOled = millis(); }

  if (millis() - fpsMark >= 1000) { fps = frames * 1000.0f / (millis() - fpsMark); frames = 0; fpsMark = millis(); }

  if (!streaming) { delay(5); return; }
  if (millis() - lastCmdMs > WATCHDOG_MS) {   // laptop hilang -> berhenti, servo diam
    streaming = false; oledL1 = "Laptop"; oledL2 = "terputus"; return;
  }

  // catat sudut TEPAT saat frame diambil, supaya laptop bisa mengoreksi delay
  int16_t angles[2] = {(int16_t)(panNow * 10), (int16_t)(tiltNow * 10)};
  camera_fb_t *fb = esp_camera_fb_get();
  if (!fb) return;
  sendPacket(1, (uint8_t *)angles, 4, fb->buf, fb->len);
  esp_camera_fb_return(fb);
  frames++;
}
