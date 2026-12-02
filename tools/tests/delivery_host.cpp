#include "iot_delivery.h"
#include <cassert>
#include <string>
struct Sample { uint32_t sequence; };
int main() {
  ReliableQueue<Sample, 2880> queue;
  for (uint32_t n = 1; n <= 2880; ++n) assert(queue.push({n}));
  assert(!queue.push({2881}));  // All unacknowledged samples, including head, survive overflow.
  Sample head;
  assert(queue.peek(head) && head.sequence == 1 && queue.size() == 2880);
  assert(!queue.confirm(2));  // Wrong/out-of-order receipt cannot dequeue.
  DeliveryReceipt receipt;
  const std::string digest(64, 'a');
  receipt.expect("07e0152f2cc8a115", 1, digest.c_str());
  const std::string correct = "stored:v1:07e0152f2cc8a115:1:" + digest;
  assert(!receipt.accept((const uint8_t*)correct.data(), correct.size() - 1));
  auto wrong = correct; wrong.back() = 'b';
  assert(!receipt.accept((const uint8_t*)wrong.data(), wrong.size()));
  wrong = correct; wrong[10] = '9';
  assert(!receipt.accept((const uint8_t*)wrong.data(), wrong.size()));
  assert(!receipt.confirmed() && queue.size() == 2880);
  assert(receipt.accept((const uint8_t*)correct.data(), correct.size()));
  assert(receipt.confirmed() && queue.confirm(1));
  receipt.reset();
  assert(!receipt.accept((const uint8_t*)correct.data(), correct.size()));
  assert(queue.push({2882}));  // Ring wrap retains generation order.
  for (uint32_t n = 2; n <= 2880; ++n) assert(queue.confirm(n));
  assert(queue.peek(head) && head.sequence == 2882);
  assert(queue.confirm(2882) && !queue.peek(head));
}
