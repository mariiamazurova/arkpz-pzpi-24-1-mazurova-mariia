#include "imu_processor.h"
#include <Wire.h>
#include <math.h>

static bool writeReg(uint8_t reg, uint8_t value) {
  Wire.beginTransmission(MPU6050_ADDR);
  Wire.write(reg);
  Wire.write(value);
  return Wire.endTransmission(true) == 0;
}

static int16_t readInt16BE() {
  uint8_t hi = Wire.read();
  uint8_t lo = Wire.read();
  return (int16_t)(((uint16_t)hi << 8) | lo);
}

bool imuBegin() {
  pinMode(CONTACT_PIN, INPUT_PULLUP);
  Wire.begin(IMU_SDA_PIN, IMU_SCL_PIN);

  bool ok = writeReg(0x6B, 0x00); // Wake MPU6050
  ok = ok && writeReg(0x1C, 0x00); // Accel +/- 2g (16384 LSB/g)
  ok = ok && writeReg(0x1B, 0x00); // Gyro  +/- 250 dps (131 LSB/dps)
  return ok;
}

bool imuReadContact() {
  return digitalRead(CONTACT_PIN) == LOW;
}

bool imuReadRaw(ImuRawData& out) {
  Wire.beginTransmission(MPU6050_ADDR);
  Wire.write(0x3B);
  if (Wire.endTransmission(false) != 0) {
    return false;
  }
  if (Wire.requestFrom((uint8_t)MPU6050_ADDR, (size_t)14, true) != 14) {
    return false;
  }

  int16_t rawAx = readInt16BE();
  int16_t rawAy = readInt16BE();
  int16_t rawAz = readInt16BE();
  (void)readInt16BE(); // temperature register
  int16_t rawGx = readInt16BE();
  int16_t rawGy = readInt16BE();
  int16_t rawGz = readInt16BE();

  out.ax = (rawAx / 16384.0f) * GRAVITY_MS2;
  out.ay = (rawAy / 16384.0f) * GRAVITY_MS2;
  out.az = (rawAz / 16384.0f) * GRAVITY_MS2;
  out.gx = rawGx / 131.0f;
  out.gy = rawGy / 131.0f;
  out.gz = rawGz / 131.0f;
  return true;
}

void imuResetState(ImuState& st) {
  st.ema_initialized = false;
  st.ema = 0.0f;
  st.in_motion = false;
  st.has_prev_rep = false;
  st.last_rep_ms = 0;
  st.rep_count = 0;
}

ImuProcessed imuProcessSample(const ImuRawData& raw, const DeviceConfig& cfg,
                              ImuState& st, uint32_t nowMs) {
  float axc = raw.ax - cfg.offset_ax;
  float ayc = raw.ay - cfg.offset_ay;
  float azc = raw.az - cfg.offset_az;
  float gxc = raw.gx - cfg.offset_gx;
  float gyc = raw.gy - cfg.offset_gy;
  float gzc = raw.gz - cfg.offset_gz;

  float aDyn = sqrtf(axc * axc + ayc * ayc + azc * azc) - GRAVITY_MS2;
  float omega = sqrtf(gxc * gxc + gyc * gyc + gzc * gzc);

  if (!st.ema_initialized) {
    st.ema = aDyn;
    st.ema_initialized = true;
  } else {
    st.ema = cfg.filter_alpha * aDyn + (1.0f - cfg.filter_alpha) * st.ema;
  }

  bool repDetected = false;
  if (!st.in_motion && st.ema >= cfg.motion_th_on) {
    st.in_motion = true;
  } else if (st.in_motion && st.ema <= cfg.motion_th_off) {
    st.in_motion = false;
    if (!st.has_prev_rep || (nowMs - st.last_rep_ms >= cfg.min_rep_ms)) {
      st.rep_count++;
      st.last_rep_ms = nowMs;
      st.has_prev_rep = true;
      repDetected = true;
    }
  }

  ImuProcessed res;
  res.a_dyn = aDyn;
  res.a_filt = st.ema;
  res.omega = omega;
  res.in_motion = st.in_motion;
  res.rep_detected = repDetected;
  res.rep_count = st.rep_count;
  return res;
}

bool imuCalibrate(DeviceConfig& cfg, ImuState& st) {
  double sumAx = 0.0, sumAy = 0.0, sumAz = 0.0;
  double sumGx = 0.0, sumGy = 0.0, sumGz = 0.0;
  uint32_t okCount = 0;

  for (uint32_t i = 0; i < cfg.cal_samples; i++) {
    ImuRawData r;
    if (imuReadRaw(r)) {
      sumAx += r.ax;
      sumAy += r.ay;
      sumAz += r.az;
      sumGx += r.gx;
      sumGy += r.gy;
      sumGz += r.gz;
      okCount++;
    }
    delay(10);
  }

  if (okCount < 10) {
    return false;
  }

  cfg.offset_ax = (float)(sumAx / okCount);
  cfg.offset_ay = (float)(sumAy / okCount);
  cfg.offset_az = (float)(sumAz / okCount) - GRAVITY_MS2;
  cfg.offset_gx = (float)(sumGx / okCount);
  cfg.offset_gy = (float)(sumGy / okCount);
  cfg.offset_gz = (float)(sumGz / okCount);
  imuResetState(st);
  return true;
}