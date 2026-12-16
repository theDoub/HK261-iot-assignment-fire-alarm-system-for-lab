// Compile with -I "$TASMOTA_SRC/tasmota/tasmota_xx2c_global" after applying the sender patch.
#ifdef NDEBUG
#error "fire-snapshot-test requires enabled assertions"
#endif
#include "fire-snapshot.h"
#include <cassert>
#include <string>

static std::string encode(const FireSnapshot &sample, bool radio) {
  char frame[251];
  int n = sample.encode(frame, radio, sample.fresh(sample.ms));
  assert(n > 0 && n <= 250 && frame[n] == 0);
  return std::string(frame, n);
}

int main() {
  FireBatch empty, good;
  good.add(0, 99);
  good.add(30, 0);
  good.add(100, 71);
  good.add(200, 140);
  assert(good.count == 2 && good.total == 211);

  FireWarmup timer;
  timer.powered = UINT32_MAX - 1000;
  assert(timer.update(timer.powered + 299999, good));
  assert(!timer.update(timer.powered + 300000, good));
  assert(!timer.update(300000, empty));
  assert(timer.update(400000, good));
  assert(timer.update(699999, good));
  assert(!timer.update(700000, good));

  FireSnapshot sample(0xabc, UINT32_MAX, 100, good, false);
  const std::string prefix = R"({"v":1,"boot":"00000abc","seq":4294967295,"ms":100,"smoke":105)";
  assert(encode(sample, false) == prefix + "}");
  assert(encode(sample, true) == encode(sample, false));
  sample.temperature = -3.25f;
  sample.humidity = 51.5f;
  sample.ahtMs = UINT32_MAX;
  assert(sample.fresh(29998) && !sample.fresh(29999));
  assert(encode(sample, false) == prefix + R"(,"ahtMs":4294967295})");
  assert(encode(sample, true) == prefix + R"(,"ahtMs":4294967295,"temperature":-3.25,"humidity":51.50})");

  FireSnapshot warming(1, 2, 3, good, true);
  warming.temperature = 22.0f;
  warming.humidity = 60.0f;
  warming.ahtMs = 2;
  const std::string warm = R"({"v":1,"boot":"00000001","seq":2,"ms":3,"smokeFault":"warming","ahtMs":2)";
  assert(encode(warming, false) == warm + "}");
  assert(encode(warming, true) == warm + R"(,"temperature":22.00,"humidity":60.00})");

  for (bool radio : {false, true}) {
    auto fault = [radio](FireBatch batch, bool warming, const char *reason) {
      const FireSnapshot snapshot(UINT32_MAX, UINT32_MAX, UINT32_MAX, batch, warming);
      assert(encode(snapshot, radio) == std::string(
        R"({"v":1,"boot":"ffffffff","seq":4294967295,"ms":4294967295,"smokeFault":")") + reason + "\"}");
    };
    fault(empty, false, "invalid");
    fault(good, true, "warming");
    FireBatch clipped = good;
    clipped.add(4095, 0);
    fault(clipped, false, "saturated");
    clipped = good;
    clipped.add(4090, 3100);
    fault(clipped, true, "saturated");
  }
}
