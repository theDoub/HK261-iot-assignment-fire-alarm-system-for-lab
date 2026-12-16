#pragma once

#include "provision.h"

namespace provision {

inline void wipeSerialBytes(void* data, size_t size) {
  volatile unsigned char* bytes = static_cast<volatile unsigned char*>(data);
  while (size--) *bytes++ = 0;
}

class SerialLine {
 public:
  static constexpr size_t kLimit = 800;

  // A complete line is available until the caller wipes it.
  bool push(int byte) {
    if (byte == '\r') return false;
    if (byte == '\n') {
      if (!discard_) return true;
      wipe();
    } else if (!discard_) {
      if (size_ == kLimit || byte < ' ' || byte > '~') {
        discard_ = true;
      } else {
        data_[size_++] = static_cast<char>(byte);
      }
    }
    return false;
  }

  const char* data() const { return data_; }
  size_t size() const { return size_; }

  void wipe() {
    wipeSerialBytes(data_, sizeof data_);
    size_ = 0;
    discard_ = false;
  }

 private:
  char data_[kLimit + 1] = {};
  size_t size_ = 0;
  bool discard_ = false;
};

enum class SerialCommand { Unrelated, Query, Settings, Invalid };

inline SerialCommand parseSerialCommand(const SerialLine& line, Config& cfg, char* reason,
                                        size_t reasonSize) {
  constexpr char command[] = "FireProvision";
  constexpr size_t commandSize = sizeof command - 1;
  if (strncmp(line.data(), command, commandSize) != 0) return SerialCommand::Unrelated;
  if (line.size() == commandSize) return SerialCommand::Query;
  if (line.data()[commandSize] != ' ') return SerialCommand::Unrelated;

  return fromJson(line.data() + sizeof command, line.size() - sizeof command, cfg, reason,
                  reasonSize) ? SerialCommand::Settings : SerialCommand::Invalid;
}

// Uses only fixed messages and the shared validator's fixed reasons.
inline void serialReply(const char* message, char* out, size_t outSize) {
  snprintf(out, outSize, "{\"FireProvision\":\"%s\"}", message);
}

}  // namespace provision
