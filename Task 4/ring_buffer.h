#pragma once
#include <Arduino.h>
#include "config_store.h"

struct ImuSample {
  uint32_t epoch_sec;
  uint16_t ms;
  float ax;
  float ay;
  float az;
  float gx;
  float gy;
  float gz;
  bool has_contact;
};

class ImuRingBuffer {
public:
  ImuRingBuffer();
  void clear();
  bool push(const ImuSample& sample); // returns false if oldest sample was overwritten
  size_t peekBatch(ImuSample* out, size_t maxCount) const;
  void popFront(size_t n);
  size_t count() const { return count_; }
  uint32_t droppedCount() const { return dropped_; }
  bool hasOverflowed() const { return overflowed_; }

private:
  ImuSample data_[RING_BUF_CAPACITY];
  size_t head_;
  size_t tail_;
  size_t count_;
  uint32_t dropped_;
  bool overflowed_;
};