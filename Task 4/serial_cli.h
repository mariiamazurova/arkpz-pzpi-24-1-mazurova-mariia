#pragma once
#include <Arduino.h>
#include "config_store.h"
#include "imu_processor.h"
#include "ring_buffer.h"

void cliPoll(DeviceConfig& cfg, ImuState& imuState, ImuRingBuffer& ringBuf,
             bool (*flushFn)());