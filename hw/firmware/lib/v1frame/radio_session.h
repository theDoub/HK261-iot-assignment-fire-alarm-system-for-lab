#pragma once

#include <atomic>
#include <cstring>

#include <peer_session.h>

namespace rx {

// One Wi-Fi callback producer and one radio-loop consumer. The MQTT task only reads ready().
class RadioSession {
 public:
  template<class Install>
  bool replace(uint32_t generation, const uint8_t* mac, Install install) {
    close(generation);
    if (!install()) return false;
    peerLo_.store(macLo(mac), std::memory_order_relaxed);
    peerHi_.store(macHi(mac), std::memory_order_relaxed);
    if (++epoch_ == 0) ++epoch_;
    ticket_.store(epoch_, std::memory_order_release);
    ready_.store(generation, std::memory_order_release);
    return true;
  }

  void close(uint32_t generation = 0) {
    ready_.store(0, std::memory_order_release);
    ticket_.store(0, std::memory_order_release);
    tail_.store(head_.load(std::memory_order_acquire), std::memory_order_release);
    if (generation != sessionGeneration_) {
      session_ = PeerSession{};
      sessionGeneration_ = generation;
    }
  }

  bool ready(uint32_t generation) const {
    return generation != 0 && ready_.load(std::memory_order_acquire) == generation;
  }

  uint32_t ticket() const { return ticket_.load(std::memory_order_acquire); }

  Reject push(uint32_t ticket, const uint8_t* mac, const uint8_t* data, uint16_t len,
              uint32_t arrivalMs) {
    if (ticket == 0 || peerLo_.load(std::memory_order_relaxed) != macLo(mac) ||
        peerHi_.load(std::memory_order_relaxed) != macHi(mac)) return Reject::Peer;
    const uint8_t head = head_.load(std::memory_order_relaxed);
    const uint8_t next = (head + 1) % kSlots;
    if (next == tail_.load(std::memory_order_acquire)) return Reject::QueueFull;
    Slot& slot = slots_[head];
    slot.ticket = ticket;
    slot.arrivalMs = arrivalMs;
    slot.len = len;
    std::memcpy(slot.data, data, len < kMaxFrameBytes ? len : kMaxFrameBytes);
    head_.store(next, std::memory_order_release);
    return Reject::None;
  }

  template<class Consume>
  void drain(Consume consume) {
    uint8_t tail = tail_.load(std::memory_order_relaxed);
    while (tail != head_.load(std::memory_order_acquire)) {
      const Slot& slot = slots_[tail];
      // A callback may have passed its ticket check before close() but published its slot later.
      if (slot.ticket == ticket()) consume(slot.data, slot.len, slot.arrivalMs);
      tail = (tail + 1) % kSlots;
      tail_.store(tail, std::memory_order_release);
    }
  }

  PeerSession& peer() { return session_; }

 private:
  static uint32_t macLo(const uint8_t* mac) {
    uint32_t lo;
    std::memcpy(&lo, mac, sizeof lo);
    return lo;
  }
  static uint16_t macHi(const uint8_t* mac) {
    uint16_t hi;
    std::memcpy(&hi, mac + 4, sizeof hi);
    return hi;
  }

  static constexpr uint8_t kSlots = 4;
  struct Slot {
    uint32_t ticket;
    uint32_t arrivalMs;
    uint16_t len;
    char data[kMaxFrameBytes];
  } slots_[kSlots];
  std::atomic<uint8_t> head_{0}, tail_{0};
  std::atomic<uint32_t> ticket_{0}, ready_{0};
  std::atomic<uint32_t> peerLo_{0};
  std::atomic<uint16_t> peerHi_{0};
  uint32_t epoch_ = 0;
  uint32_t sessionGeneration_ = 0;
  PeerSession session_;
};

}  // namespace rx
