#include "ble_packet.h"
#include <math.h>
#include <stdio.h>

uint16_t bleCrc16(const uint8_t* data, size_t len) {
  uint16_t crc = 0xFFFF;
  for (size_t i = 0; i < len; i++) {
    crc ^= (uint16_t)data[i] << 8;
    for (int b = 0; b < 8; b++) {
      if (crc & 0x8000) {
        crc = (crc << 1) ^ 0x1021;
      } else {
        crc <<= 1;
      }
    }
  }
  return crc;
}

void bleBuildPacket(BleTelemetryPacket& pkt, uint8_t flags, uint16_t repCount,
                    float aDynFilt, float omega, uint32_t exerciseSetId,
                    uint32_t epochSec, uint16_t seq) {
  int32_t aCenti = (int32_t)lroundf(aDynFilt * 100.0f);
  if (aCenti > 32767) aCenti = 32767;
  if (aCenti < -32768) aCenti = -32768;

  int32_t wDeci = (int32_t)lroundf(omega * 10.0f);
  if (wDeci > 65535) wDeci = 65535;
  if (wDeci < 0) wDeci = 0;

  pkt.version = BLE_PKT_VERSION;
  pkt.flags = flags;
  pkt.rep_count = repCount;
  pkt.a_dyn_centi = (int16_t)aCenti;
  pkt.omega_deci = (uint16_t)wDeci;
  pkt.exercise_set_id = exerciseSetId;
  pkt.epoch_sec = epochSec;
  pkt.sample_seq = seq;
  pkt.crc16 = bleCrc16(reinterpret_cast<const uint8_t*>(&pkt),
                       offsetof(BleTelemetryPacket, crc16));
}

void bleFormatHex(const BleTelemetryPacket& pkt, char* out, size_t outLen) {
  const uint8_t* bytes = reinterpret_cast<const uint8_t*>(&pkt);
  size_t pos = 0;
  for (size_t i = 0; i < sizeof(BleTelemetryPacket) && pos + 3 < outLen; i++) {
    pos += snprintf(out + pos, outLen - pos, (i + 1 < sizeof(BleTelemetryPacket)) ? "%02X " : "%02X", bytes[i]);
  }
}