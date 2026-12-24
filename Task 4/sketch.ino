#include <Arduino.h>
#include "config_store.h"
#include "imu_processor.h"
#include "ring_buffer.h"
#include "ble_packet.h"
#include "net_client.h"
#include "serial_cli.h"

constexpr uint32_t LOG_INTERVAL_MS = 1000;
constexpr uint32_t SEND_TIMEOUT_MS = 5000;
constexpr uint32_t RETRY_INTERVAL_MS = 4000;

static DeviceConfig cfg;
static ImuState imuState;
static ImuRingBuffer ringBuf;

static uint32_t lastSampleMs = 0;
static uint32_t lastLogMs = 0;
static uint32_t lastSendMs = 0;
static uint32_t lastRetryMs = 0;
static uint32_t lastOfflineLogMs = 0;
static uint16_t bleSeq = 0;
static bool prevContact = true;
static bool contactInit = false;

static bool tryFlushBuffer(bool force) {
  if (ringBuf.count() == 0) return true;
  if (!netIsWifiConnected()) {
    if (force) Serial.println("[NET] Offline - samples kept in ring buffer");
    return false;
  }
  if (cfg.server_url.length() == 0 || cfg.api_key.length() == 0) {
    if (force) Serial.println("[NET] server_url or api_key not set - samples kept in buffer");
    return false;
  }

  static ImuSample batch[MAX_BATCH_SIZE];
  size_t toSend = force ? ringBuf.peekBatch(batch, MAX_BATCH_SIZE)
                        : ringBuf.peekBatch(batch, cfg.batch_size);
  if (toSend == 0) return true;

  Serial.printf("[NET] POST /iot/imu-samples (%u samples, set=%u)...\n",
                (unsigned)toSend, cfg.exercise_set_id);
  int code = netPostSamples(cfg, batch, toSend);
  lastRetryMs = millis();

  if (code == 201) {
    ringBuf.popFront(toSend);
    lastSendMs = millis();
    Serial.printf("[NET] 201 Created! Buffer left: %u/%u\n",
                  (unsigned)ringBuf.count(), (unsigned)RING_BUF_CAPACITY);
    return true;
  }

  Serial.printf("[NET] Failed (code=%d), kept %u/%u in buffer (dropped=%u)\n",
                code, (unsigned)ringBuf.count(), (unsigned)RING_BUF_CAPACITY,
                ringBuf.droppedCount());
  return false;
}

static bool cliFlushCallback() {
  return tryFlushBuffer(true);
}

void setup() {
  Serial.begin(115200);
  delay(200);
  Serial.println("\n=== Sarkon IoT Client (ESP32 / Wokwi) ===");

  bool loaded = configLoad(cfg);
  Serial.println(loaded ? "[NVS] Loaded saved config" : "[NVS] Initialized defaults");

  imuResetState(imuState);
  bool imuOk = imuBegin();
  Serial.println(imuOk ? "[IMU] MPU6050 ready (I2C 0x68)" : "[IMU] MPU6050 init error!");

  Serial.print("[WIFI] Connecting to Wokwi-GUEST...");
  if (netConnectWifi(8000)) {
    Serial.println(" OK!");
    Serial.print("[NTP] Syncing UTC...");
    if (netSyncNtp(6000)) {
      uint32_t ep = 0;
      uint16_t ms = 0;
      char tsBuf[28];
      netGetUtcNow(ep, ms);
      netFormatIsoUtc(ep, ms, tsBuf, sizeof(tsBuf));
      Serial.printf(" OK (%s)\n", tsBuf);
    } else {
      Serial.println(" timeout (unsynced)");
    }

    if (cfg.server_url.length() > 0 && cfg.api_key.length() > 0) {
      int code = netFetchConfig(cfg);
      if (code == 200) {
        configSave(cfg);
        Serial.printf("[NET] GET /iot/config -> 200 OK (rate=%u Hz)\n", cfg.sampling_rate_hz);
      } else {
        Serial.printf("[NET] GET /iot/config failed (code=%d), using local NVS\n", code);
      }
    } else {
      Serial.println("[NET] Tip: set server_url & api_key via CLI, then run 'sync'");
    }
  } else {
    Serial.println(" offline mode");
  }

  Serial.println("CLI ready. Type 'help' for commands.");
  uint32_t now = millis();
  lastSampleMs = now;
  lastLogMs = now;
  lastSendMs = now;
}

void loop() {
  cliPoll(cfg, imuState, ringBuf, cliFlushCallback);

  uint32_t now = millis();
  uint32_t intervalMs = 1000UL / cfg.sampling_rate_hz;

  if (now - lastSampleMs >= intervalMs) {
    lastSampleMs = now;
    bool hasContact = imuReadContact();
    bool contactEdge = (!contactInit || hasContact != prevContact);
    contactInit = true;
    prevContact = hasContact;

    if (!hasContact) {
      if (contactEdge || (now - lastLogMs >= 3000)) {
        lastLogMs = now;
        Serial.printf("[IMU] contact=false | sample skipped | buf=%u/%u\n",
                      (unsigned)ringBuf.count(), (unsigned)RING_BUF_CAPACITY);
      }
    } else {
      ImuRawData raw;
      if (imuReadRaw(raw)) {
        ImuProcessed proc = imuProcessSample(raw, cfg, imuState, now);

        uint32_t epochSec = 0;
        uint16_t ms = 0;
        netGetUtcNow(epochSec, ms);

        ImuSample sample;
        sample.epoch_sec = epochSec;
        sample.ms = ms;
        sample.ax = raw.ax; // Raw values sent to server (no double offset subtraction)
        sample.ay = raw.ay;
        sample.az = raw.az;
        sample.gx = raw.gx;
        sample.gy = raw.gy;
        sample.gz = raw.gz;
        sample.has_contact = true;

        bool pushedOk = ringBuf.push(sample);

        uint8_t flags = BLE_FLAG_CONTACT;
        if (proc.in_motion) flags |= BLE_FLAG_MOTION;
        if (netIsNtpSynced()) flags |= BLE_FLAG_NTP_SYNC;
        if (ringBuf.hasOverflowed() || !pushedOk) flags |= BLE_FLAG_BUF_OVF;

        BleTelemetryPacket pkt;
        bleBuildPacket(pkt, flags, proc.rep_count, proc.a_filt, proc.omega,
                       cfg.exercise_set_id, epochSec, ++bleSeq);

        if (contactEdge || proc.rep_detected || (now - lastLogMs >= LOG_INTERVAL_MS)) {
          lastLogMs = now;
          char hexBuf[64];
          bleFormatHex(pkt, hexBuf, sizeof(hexBuf));
          if (proc.rep_detected) {
            Serial.printf("[REP] #%u detected!\n", proc.rep_count);
          }
          if (!pushedOk) {
            Serial.printf("[BUF] Overflow! Overwrote oldest (dropped=%u)\n", ringBuf.droppedCount());
          }
          Serial.printf("[IMU] a_dyn=%.2f ema=%.2f w=%.1f reps=%u buf=%u/%u | BLE: %s\n",
                        proc.a_dyn, proc.a_filt, proc.omega, proc.rep_count,
                        (unsigned)ringBuf.count(), (unsigned)RING_BUF_CAPACITY, hexBuf);
        }
      }
    }
  }

  // Automatic batch upload or offline buffering report
  bool readyByCount = (ringBuf.count() >= cfg.batch_size);
  bool readyByTimeout = (ringBuf.count() > 0 && (now - lastSendMs >= SEND_TIMEOUT_MS));
  if ((readyByCount || readyByTimeout) && (now - lastRetryMs >= RETRY_INTERVAL_MS)) {
    if (cfg.server_url.length() > 0 && cfg.api_key.length() > 0 && netIsWifiConnected()) {
      tryFlushBuffer(false);
      lastSampleMs = millis(); // Avoid burst catch-up after blocking TLS request
    } else if (now - lastOfflineLogMs >= 5000) {
      lastOfflineLogMs = now;
      lastRetryMs = now;
      Serial.printf("[BUF] Buffering offline: %u/%u (dropped=%u)\n",
                    (unsigned)ringBuf.count(), (unsigned)RING_BUF_CAPACITY,
                    ringBuf.droppedCount());
    }
  }
}