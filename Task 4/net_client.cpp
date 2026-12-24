#include "net_client.h"
#include <WiFi.h>
#include <HTTPClient.h>
#include <WiFiClientSecure.h>
#include <sys/time.h>
#include <time.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>

static const char* WIFI_SSID = "Wokwi-GUEST";
static const char* WIFI_PASS = "";
static const time_t MIN_VALID_EPOCH = 1700000000;

static String buildUrl(const String& base, const char* path) {
  String url = base;
  url.trim();
  while (url.endsWith("/")) {
    url.remove(url.length() - 1);
  }
  url += path;
  return url;
}

static const char* findJsonValue(const char* json, const char* key) {
  char pattern[40];
  snprintf(pattern, sizeof(pattern), "\"%s\"", key);
  const char* p = strstr(json, pattern);
  if (!p) return nullptr;
  p += strlen(pattern);
  while (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n') p++;
  if (*p != ':') return nullptr;
  p++;
  while (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n') p++;
  return p;
}

static bool extractJsonFloat(const char* json, const char* key, float& out) {
  const char* p = findJsonValue(json, key);
  if (!p) return false;
  char* endPtr = nullptr;
  double val = strtod(p, &endPtr);
  if (endPtr == p) return false;
  out = (float)val;
  return true;
}

static bool extractJsonInt(const char* json, const char* key, long& out) {
  const char* p = findJsonValue(json, key);
  if (!p) return false;
  char* endPtr = nullptr;
  long val = strtol(p, &endPtr, 10);
  if (endPtr == p) return false;
  out = val;
  return true;
}

static bool extractJsonBool(const char* json, const char* key, bool& out) {
  const char* p = findJsonValue(json, key);
  if (!p) return false;
  if (strncmp(p, "true", 4) == 0) {
    out = true;
    return true;
  }
  if (strncmp(p, "false", 5) == 0) {
    out = false;
    return true;
  }
  return false;
}

bool netConnectWifi(uint32_t timeoutMs) {
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS, 6); // Channel 6 connects quickly in Wokwi
  uint32_t start = millis();
  while (WiFi.status() != WL_CONNECTED && (millis() - start < timeoutMs)) {
    delay(250);
  }
  return WiFi.status() == WL_CONNECTED;
}

bool netIsWifiConnected() {
  return WiFi.status() == WL_CONNECTED;
}

bool netSyncNtp(uint32_t timeoutMs) {
  if (!netIsWifiConnected()) return false;
  configTime(0, 0, "pool.ntp.org", "time.nist.gov");
  uint32_t start = millis();
  while (time(nullptr) < MIN_VALID_EPOCH && (millis() - start < timeoutMs)) {
    delay(250);
  }
  return netIsNtpSynced();
}

bool netIsNtpSynced() {
  return time(nullptr) >= MIN_VALID_EPOCH;
}

void netGetUtcNow(uint32_t& epochSec, uint16_t& ms) {
  struct timeval tv;
  gettimeofday(&tv, nullptr);
  epochSec = (uint32_t)tv.tv_sec;
  ms = (uint16_t)(tv.tv_usec / 1000);
}

void netFormatIsoUtc(uint32_t epochSec, uint16_t ms, char* out, size_t outLen) {
  time_t t = (time_t)epochSec;
  struct tm ti;
  gmtime_r(&t, &ti);
  snprintf(out, outLen, "%04d-%02d-%02dT%02d:%02d:%02d.%03uZ",
           ti.tm_year + 1900, ti.tm_mon + 1, ti.tm_mday,
           ti.tm_hour, ti.tm_min, ti.tm_sec, (unsigned)ms);
}

int netFetchConfig(DeviceConfig& cfg) {
  if (!netIsWifiConnected() || cfg.server_url.length() == 0 || cfg.api_key.length() == 0) {
    return -1;
  }

  String url = buildUrl(cfg.server_url, "/iot/config");
  HTTPClient http;
  http.setTimeout(8000);

  WiFiClientSecure secClient;
  WiFiClient plainClient;
  bool started = false;
  if (url.startsWith("https://")) {
    secClient.setInsecure(); // Simulation/lab TLS mode for dynamic tunnel certs
    started = http.begin(secClient, url);
  } else {
    started = http.begin(plainClient, url);
  }
  if (!started) return -2;

  http.addHeader("X-Device-API-Key", cfg.api_key);
  int code = http.GET();
  if (code == 200) {
    String payload = http.getString();
    const char* json = payload.c_str();
    long rate = 0;
    if (extractJsonInt(json, "sampling_rate_hz", rate) && rate >= 10 && rate <= 100) {
      cfg.sampling_rate_hz = (uint32_t)rate;
    }
    extractJsonFloat(json, "offset_ax", cfg.offset_ax);
    extractJsonFloat(json, "offset_ay", cfg.offset_ay);
    extractJsonFloat(json, "offset_az", cfg.offset_az);
    extractJsonFloat(json, "offset_gx", cfg.offset_gx);
    extractJsonFloat(json, "offset_gy", cfg.offset_gy);
    extractJsonFloat(json, "offset_gz", cfg.offset_gz);

    bool isActive = true;
    if (extractJsonBool(json, "is_active", isActive) && !isActive) {
      Serial.println("[NET] Warning: device is_active=false on server");
    }
  }
  http.end();
  return code;
}

int netPostSamples(const DeviceConfig& cfg, const ImuSample* samples, size_t count) {
  if (!netIsWifiConnected() || cfg.server_url.length() == 0 ||
      cfg.api_key.length() == 0 || count == 0) {
    return -1;
  }

  String body;
  body.reserve(64 + count * 150);
  body += "{\"exercise_set_id\":";
  body += String(cfg.exercise_set_id);
  body += ",\"samples\":[";

  char tsBuf[28];
  char itemBuf[180];
  for (size_t i = 0; i < count; i++) {
    if (i > 0) body += ',';
    netFormatIsoUtc(samples[i].epoch_sec, samples[i].ms, tsBuf, sizeof(tsBuf));
    snprintf(itemBuf, sizeof(itemBuf),
             "{\"timestamp_utc\":\"%s\",\"ax\":%.3f,\"ay\":%.3f,\"az\":%.3f,"
             "\"gx\":%.2f,\"gy\":%.2f,\"gz\":%.2f,\"has_contact\":%s}",
             tsBuf,
             samples[i].ax, samples[i].ay, samples[i].az,
             samples[i].gx, samples[i].gy, samples[i].gz,
             samples[i].has_contact ? "true" : "false");
    body += itemBuf;
  }
  body += "]}";

  String url = buildUrl(cfg.server_url, "/iot/imu-samples");
  HTTPClient http;
  http.setTimeout(8000);

  WiFiClientSecure secClient;
  WiFiClient plainClient;
  bool started = false;
  if (url.startsWith("https://")) {
    secClient.setInsecure();
    started = http.begin(secClient, url);
  } else {
    started = http.begin(plainClient, url);
  }
  if (!started) return -2;

  http.addHeader("Content-Type", "application/json");
  http.addHeader("X-Device-API-Key", cfg.api_key);
  int code = http.POST(body);
  if (code != 201 && code > 0) {
    String errBody = http.getString();
    Serial.printf("[NET] HTTP %d: %s\n", code, errBody.substring(0, 120).c_str());
  }
  http.end();
  return code;
}