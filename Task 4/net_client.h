#pragma once
#include <Arduino.h>
#include "config_store.h"
#include "ring_buffer.h"

bool netConnectWifi(uint32_t timeoutMs = 8000);
bool netIsWifiConnected();
bool netSyncNtp(uint32_t timeoutMs = 6000);
bool netIsNtpSynced();
void netGetUtcNow(uint32_t& epochSec, uint16_t& ms);
void netFormatIsoUtc(uint32_t epochSec, uint16_t ms, char* out, size_t outLen);
int netFetchConfig(DeviceConfig& cfg);
int netPostSamples(const DeviceConfig& cfg, const ImuSample* samples, size_t count);