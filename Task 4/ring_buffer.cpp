#include "ring_buffer.h"

ImuRingBuffer::ImuRingBuffer() {
  clear();
}

void ImuRingBuffer::clear() {
  head_ = 0;
  tail_ = 0;
  count_ = 0;
  dropped_ = 0;
  overflowed_ = false;
}

bool ImuRingBuffer::push(const ImuSample& sample) {
  if (count_ == RING_BUF_CAPACITY) {
    data_[head_] = sample;
    head_ = (head_ + 1) % RING_BUF_CAPACITY;
    tail_ = (tail_ + 1) % RING_BUF_CAPACITY;
    dropped_++;
    overflowed_ = true;
    return false;
  }

  data_[head_] = sample;
  head_ = (head_ + 1) % RING_BUF_CAPACITY;
  count_++;
  return true;
}

size_t ImuRingBuffer::peekBatch(ImuSample* out, size_t maxCount) const {
  size_t n = (maxCount < count_) ? maxCount : count_;
  for (size_t i = 0; i < n; i++) {
    out[i] = data_[(tail_ + i) % RING_BUF_CAPACITY];
  }
  return n;
}

void ImuRingBuffer::popFront(size_t n) {
  if (n > count_) n = count_;
  tail_ = (tail_ + n) % RING_BUF_CAPACITY;
  count_ -= n;
}