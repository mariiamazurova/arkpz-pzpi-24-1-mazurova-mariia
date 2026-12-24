#include "config_store.h"
#include <Preferences.h>

static Preferences prefs;
static const char* NVS_NS = "sarkon";

void configSetDefaults(DeviceConfig& cfg) {
  cfg.server_url = "";
  cfg.device_uid = "ESP32-SARKON-001";
  cfg.api_key = "";
  cfg.exercise_set_id = 2;
  cfg.sampling_rate_hz = 50;
  cfg.batch_size = 20;
  cfg.cal_samples = 100;
  cfg.filter_alpha = 0.25f;
  cfg.motion_th_on = 1.2f;
  cfg.motion_th_off = 0.4f;
  cfg.min_rep_ms = 800;
  cfg.offset_ax = 0.0f;
  cfg.offset_ay = 0.0f;
  cfg.offset_az = 0.0f;
  cfg.offset_gx = 0.0f;
  cfg.offset_gy = 0.0f;
  cfg.offset_gz = 0.0f;
}

bool configLoad(DeviceConfig& cfg) {
  configSetDefaults(cfg);
  if (!prefs.begin(NVS_NS, false)) {
    return false;
  }

  bool initialized = prefs.getBool("init", false);
  if (!initialized) {
    prefs.end();
    configSave(cfg);
    return false;
  }

  // ESP32 NVS keys are limited to 15 characters
  cfg.server_url = prefs.getString("server_url", cfg.server_url);
  cfg.device_uid = prefs.getString("device_uid", cfg.device_uid);
  cfg.api_key = prefs.getString("api_key", cfg.api_key);
  cfg.exercise_set_id = prefs.getUInt("ex_set_id", cfg.exercise_set_id);
  cfg.sampling_rate_hz = prefs.getUInt("rate_hz", cfg.sampling_rate_hz);
  cfg.batch_size = prefs.getUInt("batch_sz", cfg.batch_size);
  cfg.cal_samples = prefs.getUInt("cal_n", cfg.cal_samples);
  cfg.filter_alpha = prefs.getFloat("alpha", cfg.filter_alpha);
  cfg.motion_th_on = prefs.getFloat("th_on", cfg.motion_th_on);
  cfg.motion_th_off = prefs.getFloat("th_off", cfg.motion_th_off);
  cfg.min_rep_ms = prefs.getUInt("min_rep", cfg.min_rep_ms);
  cfg.offset_ax = prefs.getFloat("off_ax", 0.0f);
  cfg.offset_ay = prefs.getFloat("off_ay", 0.0f);
  cfg.offset_az = prefs.getFloat("off_az", 0.0f);
  cfg.offset_gx = prefs.getFloat("off_gx", 0.0f);
  cfg.offset_gy = prefs.getFloat("off_gy", 0.0f);
  cfg.offset_gz = prefs.getFloat("off_gz", 0.0f);
  prefs.end();
  return true;
}

void configSave(const DeviceConfig& cfg) {
  if (!prefs.begin(NVS_NS, false)) {
    return;
  }
  prefs.putBool("init", true);
  prefs.putString("server_url", cfg.server_url);
  prefs.putString("device_uid", cfg.device_uid);
  prefs.putString("api_key", cfg.api_key);
  prefs.putUInt("ex_set_id", cfg.exercise_set_id);
  prefs.putUInt("rate_hz", cfg.sampling_rate_hz);
  prefs.putUInt("batch_sz", cfg.batch_size);
  prefs.putUInt("cal_n", cfg.cal_samples);
  prefs.putFloat("alpha", cfg.filter_alpha);
  prefs.putFloat("th_on", cfg.motion_th_on);
  prefs.putFloat("th_off", cfg.motion_th_off);
  prefs.putUInt("min_rep", cfg.min_rep_ms);
  prefs.putFloat("off_ax", cfg.offset_ax);
  prefs.putFloat("off_ay", cfg.offset_ay);
  prefs.putFloat("off_az", cfg.offset_az);
  prefs.putFloat("off_gx", cfg.offset_gx);
  prefs.putFloat("off_gy", cfg.offset_gy);
  prefs.putFloat("off_gz", cfg.offset_gz);
  prefs.end();
}

void configReset(DeviceConfig& cfg) {
  if (prefs.begin(NVS_NS, false)) {
    prefs.clear();
    prefs.end();
  }
  configSetDefaults(cfg);
  configSave(cfg);
}

String configMaskApiKey(const String& key) {
  if (key.length() == 0) return "(not set)";
  if (key.startsWith("srk_")) return "srk_***";
  if (key.length() > 4) return key.substring(0, 4) + "***";
  return "***";
}