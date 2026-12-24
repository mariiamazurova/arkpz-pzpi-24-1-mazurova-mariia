#pragma once
#include <Arduino.h>
#include <stddef.h>

constexpr uint8_t BLE_PKT_VERSION = 0x01;
constexpr uint8_t BLE_FLAG_CONTACT  = (1 << 0);
constexpr uint8_t BLE_FLAG_MOTION   = (1 << 1);
constexpr uint8_t BLE_FLAG_NTP_SYNC = (1 << 2);
constexpr uint8_t BLE_FLAG_BUF_OVF  = (1 << 3);

#pragma pack(push, 1)
struct BleTelemetryPacket {
  uint8_t version;
  uint8_t flags;
  uint16_t rep_count;
  int16_t a_dyn_centi;
  uint16_t omega_deci;
  uint32_t exercise_set_id;
  uint32_t epoch_sec;
  uint16_t sample_seq;
  uint16_t crc16;
};
#pragma pack(pop)

static_assert(sizeof(BleTelemetryPacket) == 20, "BLE packet must be 20 bytes");

uint16_t bleCrc16(const uint8_t* data, size_t len);
void bleBuildPacket(BleTelemetryPacket& pkt, uint8_t flags, uint16_t repCount,
                    float aDynFilt, float omega, uint32_t exerciseSetId,
                    uint32_t epochSec, uint16_t seq);
void bleFormatHex(const BleTelemetryPacket& pkt, char* out, size_t outLen);