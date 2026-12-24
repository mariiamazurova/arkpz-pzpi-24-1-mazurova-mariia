#pragma once
#include <Arduino.h>

constexpr float GRAVITY_MS2 = 9.80665f;
constexpr size_t MAX_BATCH_SIZE = 100;
constexpr size_t RING_BUF_CAPACITY = 250;

struct DeviceConfig {
  String server_url;
  String device_uid;
  String api_key;
  uint32_t exercise_set_id;
  uint32_t sampling_rate_hz;
  uint32_t batch_size;
  uint32_t cal_samples;
  float filter_alpha;
  float motion_th_on;
  float motion_th_off;
  uint32_t min_rep_ms;
  float offset_ax;
  float offset_ay;
  float offset_az;
  float offset_gx;
  float offset_gy;
  float offset_gz;
};

void configSetDefaults(DeviceConfig& cfg);
bool configLoad(DeviceConfig& cfg);
void configSave(const DeviceConfig& cfg);
void configReset(DeviceConfig& cfg);
String configMaskApiKey(const String& key);