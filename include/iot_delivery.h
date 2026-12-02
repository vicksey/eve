#pragma once
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>

// Small, host-testable primitives; callers serialize queue operations across tasks.
// A full queue rejects the NEW sample, preserving every unacknowledged entry.
template <typename T, size_t Capacity>
class ReliableQueue {
 public:
  bool push(const T& sample) {
    if (count_ == Capacity) return false;
    entries_[(head_ + count_) % Capacity] = sample;
    ++count_;
    return true;
  }
  bool peek(T& sample) const {
    if (!count_) return false;
    sample = entries_[head_];
    return true;
  }
  bool confirm(uint32_t sequence) {
    if (!count_ || entries_[head_].sequence != sequence) return false;
    head_ = (head_ + 1) % Capacity;
    --count_;
    return true;
  }
  size_t size() const { return count_; }
 private:
  T entries_[Capacity];
  size_t head_ = 0, count_ = 0;
};

class DeliveryReceipt {
 public:
  void expect(const char* boot, uint32_t sequence, const char* digest) {
    snprintf(expected_, sizeof(expected_), "stored:v1:%s:%lu:%s", boot,
             static_cast<unsigned long>(sequence), digest);
    confirmed_ = false;
  }
  bool accept(const uint8_t* payload, size_t size) {
    if (!expected_[0] || size != strlen(expected_) || memcmp(expected_, payload, size)) return false;
    confirmed_ = true;
    return true;
  }
  bool confirmed() const { return confirmed_; }
  void reset() { expected_[0] = '\0'; confirmed_ = false; }
 private:
  char expected_[128] = {};
  bool confirmed_ = false;
};
