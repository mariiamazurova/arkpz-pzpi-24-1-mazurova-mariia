#include "serial_cli.h"
#include "net_client.h"
#include <WiFi.h>

static char cmdBuf[256];
static size_t cmdLen = 0;

static void printHelp() {
  Serial.println("=== Sarkon Serial CLI ===");
  Serial.println("help                - show commands");
  Serial.println("status              - print config & runtime state");
  Serial.println("set <key> <value>   - update param (saved to NVS)");
  Serial.println("  keys: server_url, device_uid, api_key, exercise_set_id,");
  Serial.println("        sampling_rate_hz (10-100), batch_size (1-100),");
  Serial.println("        cal_samples (20-500), filter_alpha (0-1],");
  Serial.println("        motion_th_on, motion_th_off, min_rep_ms (100-5000),");
  Serial.println("        offset_ax..offset_gz");
  Serial.println("sync                - GET /iot/config from server");
  Serial.println("calibrate           - static MPU6050 calibration");
  Serial.println("flush               - force upload buffered samples");
  Serial.println("reset               - restore defaults & clear reps");
  Serial.println("reboot              - software restart (ESP.restart)");
}

static void printStatus(const DeviceConfig& cfg, const ImuState& st,
                        const ImuRingBuffer& buf) {
  uint32_t epochSec = 0;
  uint16_t ms = 0;
  char tsBuf[28];
  netGetUtcNow(epochSec, ms);
  netFormatIsoUtc(epochSec, ms, tsBuf, sizeof(tsBuf));

  Serial.println("--- Sarkon Status ---");
  Serial.printf("server_url       = %s\n", cfg.server_url.length() ? cfg.server_url.c_str() : "(not set)");
  Serial.printf("device_uid       = %s\n", cfg.device_uid.c_str());
  Serial.printf("api_key          = %s\n", configMaskApiKey(cfg.api_key).c_str());
  Serial.printf("exercise_set_id  = %u\n", cfg.exercise_set_id);
  Serial.printf("sampling_rate_hz = %u Hz\n", cfg.sampling_rate_hz);
  Serial.printf("batch_size       = %u\n", cfg.batch_size);
  Serial.printf("cal_samples      = %u\n", cfg.cal_samples);
  Serial.printf("filter_alpha     = %.2f\n", cfg.filter_alpha);
  Serial.printf("motion_th_on/off = %.2f / %.2f m/s2\n", cfg.motion_th_on, cfg.motion_th_off);
  Serial.printf("min_rep_ms       = %u ms\n", cfg.min_rep_ms);
  Serial.printf("offset_a         = [%.3f, %.3f, %.3f] m/s2\n",
                cfg.offset_ax, cfg.offset_ay, cfg.offset_az);
  Serial.printf("offset_g         = [%.2f, %.2f, %.2f] dps\n",
                cfg.offset_gx, cfg.offset_gy, cfg.offset_gz);
  Serial.printf("wifi             = %s (%s)\n",
                netIsWifiConnected() ? "connected" : "offline",
                netIsWifiConnected() ? WiFi.localIP().toString().c_str() : "-");
  Serial.printf("ntp              = %s (%s)\n", netIsNtpSynced() ? "synced" : "unsynced", tsBuf);
  Serial.printf("has_contact      = %s\n", imuReadContact() ? "true" : "false");
  Serial.printf("reps_count       = %u\n", st.rep_count);
  Serial.printf("buffer           = %u/%u (dropped=%u)\n",
                (unsigned)buf.count(), (unsigned)RING_BUF_CAPACITY, buf.droppedCount());
}

static bool handleSet(const String& args, DeviceConfig& cfg) {
  int sp = args.indexOf(' ');
  if (sp <= 0) {
    Serial.println("[CLI] Usage: set <key> <value>");
    return false;
  }
  String key = args.substring(0, sp);
  String val = args.substring(sp + 1);
  key.trim();
  val.trim();

  if (key == "server_url") {
    cfg.server_url = val;
  } else if (key == "device_uid") {
    if (val.length() == 0) { Serial.println("[CLI] Empty device_uid"); return false; }
    cfg.device_uid = val;
  } else if (key == "api_key") {
    cfg.api_key = val;
    configSave(cfg);
    Serial.printf("[CLI] api_key updated (%s), saved to NVS\n", configMaskApiKey(cfg.api_key).c_str());
    return true;
  } else if (key == "exercise_set_id") {
    long n = val.toInt();
    if (n <= 0) { Serial.println("[CLI] Invalid exercise_set_id (> 0)"); return false; }
    cfg.exercise_set_id = (uint32_t)n;
  } else if (key == "sampling_rate_hz") {
    long n = val.toInt();
    if (n < 10 || n > 100) { Serial.println("[CLI] Invalid sampling_rate_hz (10..100)"); return false; }
    cfg.sampling_rate_hz = (uint32_t)n;
  } else if (key == "batch_size") {
    long n = val.toInt();
    if (n < 1 || n > (long)MAX_BATCH_SIZE) {
      Serial.printf("[CLI] Invalid batch_size (1..%u)\n", (unsigned)MAX_BATCH_SIZE);
      return false;
    }
    cfg.batch_size = (uint32_t)n;
  } else if (key == "cal_samples") {
    long n = val.toInt();
    if (n < 20 || n > 500) { Serial.println("[CLI] Invalid cal_samples (20..500)"); return false; }
    cfg.cal_samples = (uint32_t)n;
  } else if (key == "filter_alpha") {
    float f = val.toFloat();
    if (f <= 0.0f || f > 1.0f) { Serial.println("[CLI] Invalid filter_alpha (0..1]"); return false; }
    cfg.filter_alpha = f;
  } else if (key == "motion_th_on") {
    float f = val.toFloat();
    if (f <= cfg.motion_th_off) { Serial.println("[CLI] motion_th_on must be > motion_th_off"); return false; }
    cfg.motion_th_on = f;
  } else if (key == "motion_th_off") {
    float f = val.toFloat();
    if (f < 0.0f || f >= cfg.motion_th_on) { Serial.println("[CLI] motion_th_off must be in [0, motion_th_on)"); return false; }
    cfg.motion_th_off = f;
  } else if (key == "min_rep_ms") {
    long n = val.toInt();
    if (n < 100 || n > 5000) { Serial.println("[CLI] Invalid min_rep_ms (100..5000)"); return false; }
    cfg.min_rep_ms = (uint32_t)n;
  } else if (key == "offset_ax") {
    cfg.offset_ax = val.toFloat();
  } else if (key == "offset_ay") {
    cfg.offset_ay = val.toFloat();
  } else if (key == "offset_az") {
    cfg.offset_az = val.toFloat();
  } else if (key == "offset_gx") {
    cfg.offset_gx = val.toFloat();
  } else if (key == "offset_gy") {
    cfg.offset_gy = val.toFloat();
  } else if (key == "offset_gz") {
    cfg.offset_gz = val.toFloat();
  } else {
    Serial.printf("[CLI] Unknown key: %s\n", key.c_str());
    return false;
  }

  configSave(cfg);
  Serial.printf("[CLI] %s = %s (saved to NVS)\n", key.c_str(), val.c_str());
  return true;
}

static void executeCommand(const char* rawLine, DeviceConfig& cfg,
                           ImuState& st, ImuRingBuffer& buf, bool (*flushFn)()) {
  String line(rawLine);
  line.trim();
  if (line.length() == 0) return;

  if (line == "help") {
    printHelp();
  } else if (line == "status") {
    printStatus(cfg, st, buf);
  } else if (line.startsWith("set ")) {
    handleSet(line.substring(4), cfg);
  } else if (line == "sync") {
    int code = netFetchConfig(cfg);
    if (code == 200) {
      configSave(cfg);
      Serial.printf("[NET] GET /iot/config -> 200 OK (rate=%u Hz, saved to NVS)\n",
                    cfg.sampling_rate_hz);
    } else {
      Serial.printf("[NET] GET /iot/config failed (code=%d)\n", code);
    }
  } else if (line == "calibrate") {
    Serial.printf("[CAL] Calibrating (%u samples), keep sensor still...\n", cfg.cal_samples);
    if (imuCalibrate(cfg, st)) {
      configSave(cfg);
      Serial.printf("[CAL] Done: offset_a=[%.3f, %.3f, %.3f] m/s2 | offset_g=[%.2f, %.2f, %.2f] dps\n",
                    cfg.offset_ax, cfg.offset_ay, cfg.offset_az,
                    cfg.offset_gx, cfg.offset_gy, cfg.offset_gz);
    } else {
      Serial.println("[CAL] Calibration failed (I2C read error)");
    }
  } else if (line == "flush") {
    Serial.printf("[BUF] Manual flush (count=%u)...\n", (unsigned)buf.count());
    if (flushFn) flushFn();
  } else if (line == "reset") {
    configReset(cfg);
    imuResetState(st);
    buf.clear();
    Serial.println("[CLI] Defaults restored, buffer & reps cleared");
  } else if (line == "reboot") {
    Serial.println("[SYS] Restarting ESP32...");
    delay(150);
    ESP.restart();
  } else {
    Serial.printf("[CLI] Unknown command: '%s'. Type 'help'.\n", line.c_str());
  }
}

void cliPoll(DeviceConfig& cfg, ImuState& imuState, ImuRingBuffer& ringBuf,
             bool (*flushFn)()) {
  while (Serial.available() > 0) {
    char c = (char)Serial.read();
    if (c == '\r' || c == '\n') {
      if (cmdLen > 0) {
        cmdBuf[cmdLen] = '\0';
        executeCommand(cmdBuf, cfg, imuState, ringBuf, flushFn);
        cmdLen = 0;
      }
    } else if (cmdLen + 1 < sizeof(cmdBuf)) {
      cmdBuf[cmdLen++] = c;
    }
  }
}