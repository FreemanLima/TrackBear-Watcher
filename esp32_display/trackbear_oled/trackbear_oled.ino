// TrackBear Watcher — ESP32-C3 OLED USB Desk Display
//
// Shows today's total words, pending unsent words, pause badge, and a daily
// goal progress bar fed directly over USB Serial from TrackBear Watcher.
//
// Required Arduino Library:
//   - U8g2 (by olikraus) via Arduino Library Manager
//
// Arduino IDE Settings (for ESP32-C3 SuperMini / 0.42" OLED boards):
//   - Board: "ESP32C3 Dev Module"
//   - USB CDC On Boot: "Enabled"
//
// Packet format (115200 baud, newline-terminated JSON):
//   {"today":420,"pending":35,"goal":500,"paused":false}

#include <Arduino.h>
#include <Wire.h>
#include <U8g2lib.h>

// ── Select your OLED size (uncomment ONE) ────────────────────────────────────
#define OLED_72X40   // Classic tiny 0.42" ESP32-C3 OLED board (SDA=5, SCL=6)
// #define OLED_128X64  // Standard 0.96" OLED (set SDA/SCL below if different)
// #define OLED_128X32  // Wide 0.91" OLED (set SDA/SCL below if different)

// ── I2C Pins (common defaults for ESP32-C3 OLED boards) ──────────────────────
#define OLED_SDA 5
#define OLED_SCL 6

#if defined(OLED_72X40)
U8G2_SSD1306_72X40_ER_F_HW_I2C u8g2(U8G2_R0, U8X8_PIN_NONE);
#elif defined(OLED_128X64)
U8G2_SSD1306_128X64_NONAME_F_HW_I2C u8g2(U8G2_R0, U8X8_PIN_NONE);
#elif defined(OLED_128X32)
U8G2_SSD1306_128X32_UNIVISION_F_HW_I2C u8g2(U8G2_R0, U8X8_PIN_NONE);
#endif

static String rxLine;
static long todayWords = 0;
static long pendingWords = 0;
static long goalWords = 500;
static bool isPaused = false;
static bool gotData = false;
static unsigned long lastPacketMs = 0;

// Tiny zero-dependency integer extractor for flat JSON like {"today":420,...}
long parseJsonLong(const String& json, const char* key, long fallback) {
  String pat = String("\"") + key + "\":";
  int idx = json.indexOf(pat);
  if (idx < 0) return fallback;
  idx += pat.length();
  while (idx < (int)json.length() && json[idx] == ' ') idx++;
  int end = idx;
  if (end < (int)json.length() && (json[end] == '-' || json[end] == '+')) end++;
  while (end < (int)json.length() && isDigit(json[end])) end++;
  if (end == idx) return fallback;
  return json.substring(idx, end).toInt();
}

bool parseJsonBool(const String& json, const char* key, bool fallback) {
  String pat = String("\"") + key + "\":";
  int idx = json.indexOf(pat);
  if (idx < 0) return fallback;
  idx += pat.length();
  while (idx < (int)json.length() && json[idx] == ' ') idx++;
  if (json.startsWith("true", idx)) return true;
  if (json.startsWith("false", idx)) return false;
  return fallback;
}

void drawWaiting() {
  u8g2.clearBuffer();
#if defined(OLED_72X40)
  u8g2.setFont(u8g2_font_6x10_tf);
  u8g2.drawStr(2, 16, "TrackBear");
  u8g2.setFont(u8g2_font_5x7_tf);
  u8g2.drawStr(2, 30, "waiting USB..");
#else
  u8g2.setFont(u8g2_font_7x13B_tf);
  u8g2.drawStr(4, 16, "TrackBear");
  u8g2.setFont(u8g2_font_6x10_tf);
  u8g2.drawStr(4, 30, "Waiting for USB...");
#endif
  u8g2.sendBuffer();
}

void drawStats() {
  const int w = u8g2.getDisplayWidth();
  const int h = u8g2.getDisplayHeight();
  const float frac = goalWords > 0 ? constrain((float)todayWords / (float)goalWords, 0.0f, 1.0f) : 0.0f;

  char bigBuf[16];
  snprintf(bigBuf, sizeof(bigBuf), "%ld", todayWords);

  char subBuf[24];
  if (isPaused) {
    snprintf(subBuf, sizeof(subBuf), "PAUSE");
  } else if (pendingWords > 0) {
    snprintf(subBuf, sizeof(subBuf), "+%ld", pendingWords);
  } else if (pendingWords < 0) {
    snprintf(subBuf, sizeof(subBuf), "%ld", pendingWords);
  } else {
    snprintf(subBuf, sizeof(subBuf), "/%ld", goalWords);
  }

  u8g2.clearBuffer();

#if defined(OLED_72X40)
  // Ultra-clean layout for the tiny 72x40 0.42" OLED
  u8g2.setFont(u8g2_font_logisoso18_tn);
  u8g2.drawStr(0, 20, bigBuf);

  u8g2.setFont(u8g2_font_5x7_tf);
  int sw = u8g2.getStrWidth(subBuf);
  u8g2.drawStr(w - sw, 28, subBuf);

  // Progress bar across bottom
  const int barY = 32;
  const int barH = 7;
  u8g2.drawFrame(0, barY, w, barH);
  int fillW = (int)((w - 2) * frac);
  if (fillW > 0) u8g2.drawBox(1, barY + 1, fillW, barH - 2);
#elif defined(OLED_128X32)
  u8g2.setFont(u8g2_font_logisoso18_tn);
  u8g2.drawStr(0, 20, bigBuf);

  u8g2.setFont(u8g2_font_6x10_tf);
  int sw = u8g2.getStrWidth(subBuf);
  u8g2.drawStr(w - sw, 18, subBuf);

  u8g2.drawFrame(0, 24, w, 7);
  int fillW = (int)((w - 2) * frac);
  if (fillW > 0) u8g2.drawBox(1, 25, fillW, 5);
#else
  // Roomy 128x64 layout
  u8g2.setFont(u8g2_font_6x10_tf);
  u8g2.drawStr(0, 10, isPaused ? "PAUSED" : "TODAY'S WORDS");

  if (!isPaused && pendingWords != 0) {
    char pBuf[20];
    snprintf(pBuf, sizeof(pBuf), "%+ld", pendingWords);
    int pw = u8g2.getStrWidth(pBuf);
    u8g2.drawStr(w - pw, 10, pBuf);
  }

  u8g2.setFont(u8g2_font_logisoso28_tn);
  u8g2.drawStr(0, 44, bigBuf);

  char gBuf[20];
  snprintf(gBuf, sizeof(gBuf), "%d%%", (int)(frac * 100.0f));
  u8g2.setFont(u8g2_font_6x10_tf);
  int gw = u8g2.getStrWidth(gBuf);
  u8g2.drawStr(w - gw, 44, gBuf);

  u8g2.drawFrame(0, 52, w, 10);
  int fillW = (int)((w - 2) * frac);
  if (fillW > 0) u8g2.drawBox(1, 53, fillW, 8);
#endif

  u8g2.sendBuffer();
}

void handleLine(const String& line) {
  if (line.indexOf('{') < 0) return;
  todayWords = parseJsonLong(line, "today", todayWords);
  pendingWords = parseJsonLong(line, "pending", pendingWords);
  goalWords = max(1L, parseJsonLong(line, "goal", goalWords));
  isPaused = parseJsonBool(line, "paused", isPaused);
  gotData = true;
  lastPacketMs = millis();
  drawStats();
}

void setup() {
  Serial.begin(115200);
  Wire.begin(OLED_SDA, OLED_SCL);
  u8g2.begin();
  u8g2.setContrast(180);
  drawWaiting();
}

void loop() {
  while (Serial.available() > 0) {
    char c = (char)Serial.read();
    if (c == '\n') {
      rxLine.trim();
      if (rxLine.length() > 0) handleLine(rxLine);
      rxLine = "";
    } else if (c != '\r' && rxLine.length() < 200) {
      rxLine += c;
    }
  }

  // Soft hint if TrackBear Watcher disconnects for > 45s
  if (gotData && (millis() - lastPacketMs) > 45000UL) {
    gotData = false;
    drawWaiting();
  }
}
