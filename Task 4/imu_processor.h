#pragma once
#include <Arduino.h>
#include "config_store.h"

constexpr int IMU_SDA_PIN = 21;
constexpr int IMU_SCL_PIN = 22;
constexpr int CONTACT_PIN = 18;
constexpr uint8_t MPU6050_ADDR = 0x68;

struct ImuRawData {
  float ax;
  float ay;
  float az;
  float gx;
  float gy;
  float gz;
};

struct ImuProcessed {
  float a_dyn;
  float a_filt;
  float omega;
  bool in_motion;
  bool rep_detected;
  uint16_t rep_count;
};

struct ImuState {
  bool ema_initialized;
  float ema;
  bool in_motion;
  bool has_prev_rep;
  uint32_t last_rep_ms;
  uint16_t rep_count;
};

bool imuBegin();
bool imuReadContact();
bool imuReadRaw(ImuRawData& out);
void imuResetState(ImuState& st);
ImuProcessed imuProcessSample(const ImuRawData& raw, const DeviceConfig& cfg,
                              ImuState& st, uint32_t nowMs);
bool imuCalibrate(DeviceConfig& cfg, ImuState& st);