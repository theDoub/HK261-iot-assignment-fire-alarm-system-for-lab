#pragma once
#include <cstdint>
#include <cstring>
#include <string_view>

namespace firepair {
using View = std::string_view;

inline void clear(void *data, size_t size) {
  auto *bytes = static_cast<volatile unsigned char *>(data);
  while (size--) *bytes++ = 0;
}

template<class T>
struct ClearOnExit {
  T &data;
  ~ClearOnExit() { clear(&data, sizeof data); }
};

inline bool decode(View text, uint8_t *out, size_t count) {
  if (text.size() != 2 * count) return false;
  for (size_t i = 0; i < text.size(); ++i) {
    char c = text[i];
    if (c >= '0' && c <= '9') c -= '0';
    else if (c >= 'a' && c <= 'f') c -= 'a' - 10;
    else return false;
    if (i % 2) out[i / 2] |= c;
    else out[i / 2] = c << 4;
  }
  return true;
}

inline bool number(View text, uint32_t &value) {
  value = 0;
  if (text.empty() || text.front() == '0') return false;
  for (char c : text) {
    if (c < '0' || c > '9' || value > (UINT32_MAX - (c - '0')) / 10) return false;
    value = value * 10 + (c - '0');
  }
  return true;
}

struct Pair {
  uint32_t generation;
  uint8_t mac[6], peer[6], pmk[16], lmk[16], channel, version, reserved[2];

  bool valid(const uint8_t *local) const {
    const uint8_t zero[6] = {};
    return version == 1 && !reserved[0] && !reserved[1] && generation && channel && channel <= 13 &&
           !memcmp(mac, local, 6) && !(mac[0] & 1) && memcmp(mac, zero, 6) &&
           !(peer[0] & 1) && memcmp(peer, zero, 6) && memcmp(peer, mac, 6) &&
           memcmp(pmk, lmk, 16) && memcmp(pmk, pmk + 1, 15) && memcmp(lmk, lmk + 1, 15);
  }
};
static_assert(sizeof(Pair) == 52, "NVS record layout");

// Compact gateway JSON only. Reject duplicates, unknown fields, escapes and trailing bytes.
inline bool parse(View input, View nonce, const uint8_t *local, Pair &pair) {
  if (input.size() < 2 || input.size() > 512 || input.front() != '{' ||
      input.back() != '}' || nonce.size() != 32) return false;
  input.remove_prefix(1);
  input.remove_suffix(1);
  enum Field { Version, Nonce, Mac, Generation, Action, Peer, Channel, Pmk, Lmk, Count };
  constexpr View names[] = {"v","nonce","mac","generation","action","peer","channel","pmk","lmk"};
  View fields[Count] = {};
  unsigned seen = 0;
  while (!input.empty()) {
    size_t end = input.find(',');
    View item = input.substr(0, end);
    size_t split = item.find("\":");
    if (split == View::npos || !split || item.front() != '"') return false;
    View name = item.substr(1, split - 1);
    unsigned i = 0;
    while (i < Count && names[i] != name) ++i;
    if (i == Count || (seen & (1u << i))) return false;
    seen |= 1u << i;
    View value = item.substr(split + 2);
    if (i != Version && i != Generation && i != Channel) {
      if (value.size() < 2 || value.front() != '"' || value.back() != '"') return false;
      value = value.substr(1, value.size() - 2);
    }
    fields[i] = value;
    if (end == View::npos) break;
    if (end + 1 == input.size()) return false;
    input.remove_prefix(end + 1);
  }
  pair = {};
  pair.version = 1;
  if (fields[Version] != "1" || fields[Nonce] != nonce ||
      !decode(fields[Mac], pair.mac, 6) || memcmp(pair.mac, local, 6) ||
      !number(fields[Generation], pair.generation)) return false;
  if (fields[Action] == "activate") return seen == (1u << Peer) - 1;
  uint32_t channel;
  if (fields[Action] != "stage" || !number(fields[Channel], channel) || channel > 13) return false;
  pair.channel = channel;
  return decode(fields[Peer], pair.peer, 6) && decode(fields[Pmk], pair.pmk, 16) &&
         decode(fields[Lmk], pair.lmk, 16) && pair.valid(local);
}

struct Journal {
  Pair active, staged, previous;

  bool valid(const uint8_t *local) const {
    const Pair empty = {};
    return (!memcmp(&active, &empty, sizeof(Pair)) || active.valid(local)) &&
           (!memcmp(&staged, &empty, sizeof(Pair)) ||
            (staged.valid(local) && staged.generation > active.generation)) &&
           (!memcmp(&previous, &empty, sizeof(Pair)) ||
            (previous.valid(local) && previous.generation < active.generation));
  }

  // A keyless activation has channel zero. Only replace RAM after durable readback.
  template<class Storage>
  const char *apply(const Pair &p, Storage &storage) {
    if (p.generation < active.generation || !p.generation) return nullptr;
    if (p.generation == active.generation)
      return !p.channel || !memcmp(&p, &active, sizeof p) ? "active" : nullptr;
    if (p.generation < staged.generation) return nullptr;
    if (p.channel && p.generation == staged.generation)
      return !memcmp(&p, &staged, sizeof p) ? "staged" : nullptr;
    if (!p.channel && p.generation != staged.generation) return nullptr;
    Journal next = *this;
    ClearOnExit<Journal> clearNext{next};
    if (p.channel) {
      next.staged = p;
    } else {
      // A replacement station retires the old peer and its rollback keys.
      next.previous = memcmp(active.peer, staged.peer, 6) ? Pair{} : active;
      next.active = staged;
      next.staged = {};
    }
    if (!storage.write(next) || !storage.verify(next)) return nullptr;
    *this = next;
    return p.channel ? "staged" : "active";
  }
};
}  // namespace firepair
