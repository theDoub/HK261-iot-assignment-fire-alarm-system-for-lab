"""Verify pinned Tasmota MQTT retry regression, bounded fix, and clean patch reversal.

Usage:
    python3 hw/tasmota/tests/mqtt-retry-test.py PATH_TO_PINNED_TASMOTA

Never modifies PATH_TO_PINNED_TASMOTA; clones its pinned HEAD into a temporary directory.
"""
from pathlib import Path
import subprocess
import sys
import tempfile

PINNED_TASMOTA_SHA = "1c2173927cdf1be61759bcc3b064b9511a18e5d7"
KIT_DIR = Path(__file__).resolve().parent.parent
PATCHES = [
    KIT_DIR / "patches/aht2x-fresh-sample.patch",
    KIT_DIR / "patches/firealarm-node.patch",
    KIT_DIR / "patches/mqtt-tls.patch",
    KIT_DIR / "patches/ap-setup.patch",
]


def run(cmd, cwd=None, input_text=None):
    return subprocess.run(
        cmd,
        cwd=cwd,
        input=input_text,
        text=True,
        capture_output=True,
        check=True,
    )


def between(text, start, end):
    if start not in text:
        raise AssertionError(f"missing start marker: {start!r}")
    rest = text.split(start, 1)[1]
    if end not in rest:
        raise AssertionError(f"missing end marker: {end!r}")
    return rest.split(end, 1)[0]


def mqtt_retry_const(tasmota_root: Path) -> str:
    header = (tasmota_root / "tasmota/include/tasmota.h").read_text()
    for line in header.splitlines():
        if line.startswith("const uint8_t MQTT_RETRY_SECS "):
            return line
    raise AssertionError("MQTT_RETRY_SECS definition not found in tasmota.h")


def compile_and_run_cpp(source: str, tmp: Path, name: str) -> None:
    binary = tmp / name
    proc = subprocess.run(
        ["c++", "-std=c++11", "-Wall", "-Wextra", "-Werror", "-x", "c++", "-", "-o", str(binary)],
        input=source,
        text=True,
        capture_output=True,
    )
    if proc.returncode != 0:
        raise AssertionError(f"C++ compile failed for {name}:\n{proc.stderr}\n{source}")
    res = subprocess.run([str(binary)], text=True, capture_output=True)
    if res.returncode != 0:
        raise AssertionError(f"C++ test {name} failed (rc={res.returncode}):\n{res.stderr}\n{res.stdout}")


def check_unpatched_baseline(tasmota_root: Path, tmp: Path) -> None:
    driver_path = tasmota_root / "tasmota/tasmota_xdrv_driver/xdrv_02_9_mqtt.ino"
    driver = driver_path.read_text()
    lines = driver.splitlines()

    # Verify the pinned upstream lines cited in the Phase 3 C3 audit.
    assert "Mqtt.retry_counter = Settings->mqtt_retry * Mqtt.retry_counter_multiplier;" in lines[1383]
    assert "if (Mqtt.retry_counter < 120) { Mqtt.retry_counter_multiplier++; }" in lines[1384]
    assert "MqttDisconnected(MqttClient.state());" in lines[1808]
    assert "void MqttCheck(void) {" in lines[1824]
    assert "if (!Mqtt.retry_counter) {" in lines[1828]
    assert "MqttReconnect();" in lines[1829]
    assert "Mqtt.retry_counter--;" in lines[1831]

    retry_decl = mqtt_retry_const(tasmota_root)
    mqtt_struct = between(driver, "struct MQTT {", "} Mqtt;")
    disconnected_body = between(driver, "void MqttDisconnected(int state) {", "  if (MqttClient.connected()) {")
    connected_body = between(driver, "    Mqtt.connected = true;", "    Mqtt.connect_count++;")
    reconnect_fn = between(driver, "void MqttReconnect(void) {", "void MqttCheck(void) {")
    reconnect_prefix = between(reconnect_fn, "  Mqtt.connected = false;", "  TasmotaGlobal.global_state.mqtt_down = 1;")
    check_body = between(driver, "      if (!Mqtt.retry_counter) {", "    } else {\n      TasmotaGlobal.global_state.mqtt_down = 0;")

    source = f"""
#ifdef NDEBUG
#error "mqtt-retry baseline check requires enabled assertions"
#endif
#include <cassert>
#include <cstdint>
{retry_decl}

struct MQTT {{{mqtt_struct}}} Mqtt;
struct {{ uint16_t mqtt_retry = MQTT_RETRY_SECS; }} settings, *Settings = &settings;
bool broker_up = false;
int attempts = 0;

void MqttReconnect(void) {{
  ++attempts;
  Mqtt.connected = false;
{reconnect_prefix}
  if (broker_up) {{
    Mqtt.connected = true;
{connected_body}
  }} else {{
{disconnected_body}
  }}
}}

int tick_until_attempt(int limit) {{
  for (int tick = 1; tick <= limit; ++tick) {{
    if (!Mqtt.retry_counter) {{
{check_body}
    if (attempts > 0) return tick;
  }}
  return -1;
}}

int main() {{
  // Prove upstream linear multiplier hits 40 s remaining after the 4th failure (> 30 s) and caps at 120 s.
  int expected_remaining[] = {{10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 110, 120, 120}};
  for (int i = 0; i < 13; ++i) {{
    attempts = 0;
    int elapsed = tick_until_attempt(150);
    assert(elapsed == (i == 0 ? 2 : expected_remaining[i - 1] + 1));
    assert(Mqtt.retry_counter == expected_remaining[i]);
  }}
  return 0;
}}
"""
    compile_and_run_cpp(source, tmp, "baseline_retry")


def check_patched_driver(tasmota_root: Path, tmp: Path) -> None:
    driver = (tasmota_root / "tasmota/tasmota_xdrv_driver/xdrv_02_9_mqtt.ino").read_text()
    tls_header = (tasmota_root / "lib/lib_ssl/tls_mini/src/WiFiClientSecureLightBearSSL.h").read_text()

    # Verify mandatory TLS and no leftover multiplier or fingerprint-learning code.
    assert "retry_counter_multiplier" not in driver
    assert "is_fingerprint_mono_value" not in driver
    for required in (
        "Mqtt.mqtt_tls = true;",
        "Settings->flag4.mqtt_tls = true;",
        "Settings->flag5.tls_use_fingerprint = false;",
        "Settings->mqtt_port = 8883;",
        "Settings->mqtt_retry = MQTT_RETRY_SECS;",
        "tlsClient->setPubKeyFingerprint(nullptr, nullptr, true);",
        "tlsClient->setECDSA(true);",
        "if (!ip.fromString(host)",
        "MqttClient.setSocketTimeout(1);",
        "if (!tlsClient->configureLabBroker(host)) { return; }",
        "true)) {     // Clean Session",
    ):
        assert required in driver, f"missing expected TLS/hardening invariant: {required}"
    for required in ("_loopTimeout = 2000;", "setConnectionTimeout(1000);", "setDomainName(host);"):
        assert required in tls_header, f"missing expected BearSSL timeout bound: {required}"

    retry_decl = mqtt_retry_const(tasmota_root)
    mqtt_struct = between(driver, "struct MQTT {", "} Mqtt;")
    init_block = between(driver, "  Mqtt.mqtt_tls = true;", "  tlsClient = new")
    retry_counter_fn = between(driver, "void MqttRetryCounter(uint8_t value) {", "\n}\n")
    disconnected_body = between(driver, "void MqttDisconnected(int state) {", "  if (MqttClient.connected()) {")
    connected_body = between(driver, "    Mqtt.connected = true;", "    Mqtt.connect_count++;")
    reconnect_fn = between(driver, "void MqttReconnect(void) {", "void MqttCheck(void) {")
    reconnect_prefix = between(reconnect_fn, "  Mqtt.connected = false;", "  TasmotaGlobal.global_state.mqtt_down = 1;")
    check_body = between(driver, "void MqttCheck(void) {", "    } else {\n      TasmotaGlobal.global_state.mqtt_down = 0;")
    check_body = check_body[check_body.index("if (!Mqtt.retry_counter)"):]
    cmnd_retry_body = between(driver, "void CmndMqttRetry(void) {", "\n}\n")
    net_down_body = between(driver, "      case FUNC_NETWORK_DOWN:", "        break;")

    source = f"""
#ifdef NDEBUG
#error "mqtt-retry patched check requires enabled assertions"
#endif
#include <cassert>
#include <cstdint>
#include <vector>
{retry_decl}

struct MQTT {{{mqtt_struct}}} Mqtt;
struct {{
  struct {{ bool mqtt_tls = false; }} flag4;
  struct {{ bool tls_use_fingerprint = true; }} flag5;
  uint16_t mqtt_port = 1883;
  uint16_t mqtt_retry = 32000;
}} settings, *Settings = &settings;

struct {{ int32_t payload = -99; }} XdrvMailbox;
int32_t last_cmnd_response = -1;
void ResponseCmndNumber(int32_t n) {{ last_cmnd_response = n; }}

bool ready_to_connect = true;
bool broker_up = false;
int attempt_count = 0;

void MqttInitState(void) {{
  Mqtt.mqtt_tls = true;
{init_block}
}}

void MqttRetryCounter(uint8_t value) {{
{retry_counter_fn}
}}

void MqttDisconnected(int state) {{
  (void)state;
{disconnected_body}
}}

void MqttConnected(void) {{
  Mqtt.connected = true;
{connected_body}
  Mqtt.connect_count++;
}}

void MqttReconnect(void) {{
  ++attempt_count;
  Mqtt.connected = false;
{reconnect_prefix}
  if (!ready_to_connect) return;
  if (broker_up) {{
    MqttConnected();
  }} else {{
    MqttDisconnected(-2);
  }}
}}

void MqttCheckTick(void) {{
  if (!Mqtt.connected) {{
    {check_body}
  }}
}}

void CmndMqttRetry(void) {{
{cmnd_retry_body}
}}

void NetworkDownTick(void) {{
{net_down_body}
}}

void reset_state(uint16_t stored_retry) {{
  Mqtt = MQTT{{}};
  settings.mqtt_retry = stored_retry;
  ready_to_connect = true;
  broker_up = false;
  attempt_count = 0;
  MqttInitState();
}}

int main() {{
  // 1. MqttInit normalizes stale stored retry settings and forces TLS/8883.
  reset_state(32000);
  assert(Mqtt.mqtt_tls && Settings->flag4.mqtt_tls && !Settings->flag5.tls_use_fingerprint);
  assert(Settings->mqtt_port == 8883 && Settings->mqtt_retry == MQTT_RETRY_SECS);

  // 2. CmndMqttRetry enforces MQTT_RETRY_SECS and reports the enforced value truthfully.
  Mqtt.retry_counter = 4;
  XdrvMailbox.payload = -99;  // Query only must not clobber active countdown.
  CmndMqttRetry();
  assert(Settings->mqtt_retry == MQTT_RETRY_SECS && last_cmnd_response == MQTT_RETRY_SECS);
  assert(Mqtt.retry_counter == 4);

  for (int32_t req : {{10, 40, 120, 32000}}) {{
    Settings->mqtt_retry = 999;
    XdrvMailbox.payload = req;
    CmndMqttRetry();
    assert(Settings->mqtt_retry == MQTT_RETRY_SECS && last_cmnd_response == MQTT_RETRY_SECS);
    assert(Mqtt.retry_counter == MQTT_RETRY_SECS);
  }}
  Mqtt.retry_counter = 7;
  XdrvMailbox.payload = 1;  // Out-of-range low value must not create a busy loop.
  CmndMqttRetry();
  assert(Settings->mqtt_retry == MQTT_RETRY_SECS && last_cmnd_response == MQTT_RETRY_SECS);
  assert(Mqtt.retry_counter == 7);

  // 3. MqttRetryCounter clamps upper values and allows immediate/short values.
  MqttRetryCounter(60);
  assert(Mqtt.retry_counter == MQTT_RETRY_SECS);
  MqttRetryCounter(5);
  assert(Mqtt.retry_counter == 5);
  MqttRetryCounter(0);
  assert(Mqtt.retry_counter == 0);

  // 4. Direct MqttDisconnected bounds retry_counter independently of prior state or Settings.
  Settings->mqtt_retry = 32000;
  Mqtt.retry_counter = 0;
  MqttDisconnected(-2);
  assert(Mqtt.retry_counter == MQTT_RETRY_SECS);

  // 5. Long broker outage (300 s): verify no busy loop, steady 11 s cadence, <= 6 attempts/60 s.
  reset_state(60);
  std::vector<int> attempt_ticks;
  for (int sec = 1; sec <= 300; ++sec) {{
    int before = attempt_count;
    MqttCheckTick();
    if (attempt_count > before) {{
      attempt_ticks.push_back(sec);
      assert(Mqtt.retry_counter == MQTT_RETRY_SECS);
    }}
  }}
  assert(attempt_ticks.size() >= 25);
  assert(attempt_ticks[0] == 2);  // Initial retry_counter = 1 -> attempt on tick 2.
  for (size_t i = 1; i < attempt_ticks.size(); ++i) {{
    assert(attempt_ticks[i] - attempt_ticks[i - 1] == MQTT_RETRY_SECS + 1);
  }}
  for (int start = 1; start <= 241; ++start) {{
    int in_window = 0;
    for (int t : attempt_ticks) {{
      if (t >= start && t < start + 60) ++in_window;
    }}
    assert(in_window >= 5 && in_window <= 6);
  }}

  // 6. Late restoration after repeated failures (4, 12, 100) at every phase offset 0..10 s.
  //    Must reconnect within <= 11 s, leaving headroom for TLS handshake (~2 s) + publish (5 s firmware cadence / 10 s TelePeriod) <= 30 s.
  for (int failures : {{4, 12, 100}}) {{
    for (int phase = 0; phase <= MQTT_RETRY_SECS; ++phase) {{
      reset_state(32000);
      int seen_failures = 0;
      while (seen_failures < failures) {{
        int before = attempt_count;
        MqttCheckTick();
        if (attempt_count > before) {{
          ++seen_failures;
          assert(!Mqtt.connected && Mqtt.retry_counter == MQTT_RETRY_SECS);
        }}
      }}
      // Advance `phase` ticks after the last failure, then restore broker.
      for (int p = 0; p < phase; ++p) {{
        MqttCheckTick();
        assert(!Mqtt.connected);
      }}
      broker_up = true;
      int recovery_secs = 0;
      while (!Mqtt.connected && recovery_secs <= 30) {{
        ++recovery_secs;
        MqttCheckTick();
      }}
      assert(Mqtt.connected && Mqtt.retry_counter == 0);
      assert(recovery_secs == (MQTT_RETRY_SECS + 1 - phase));
      assert(recovery_secs <= 11);
      // Conservative software budget check: retry + 2 s TLS/MQTT + 5 s firmware cadence (<= 18 s) and + 10 s TelePeriod (<= 23 s).
      assert(recovery_secs + 2 + 5 <= 30);
      assert(recovery_secs + 2 + 10 <= 30);
    }}
  }}

  // 7. Early return (bad config / configureLabBroker fail) never busy-loops.
  reset_state(10);
  ready_to_connect = false;
  MqttCheckTick();  // 1 -> 0
  MqttCheckTick();  // attempt -> early return
  assert(attempt_count == 1 && !Mqtt.connected && Mqtt.retry_counter == MQTT_RETRY_SECS);
  int ticks = 0;
  while (attempt_count == 1 && ticks < 20) {{
    ++ticks;
    MqttCheckTick();
  }}
  assert(attempt_count == 2 && ticks == MQTT_RETRY_SECS + 1);

  // 8. AP/network outage after repeated MQTT failures: FUNC_NETWORK_DOWN prevents stale 10 s wait on Wi-Fi recovery.
  reset_state(10);
  for (int i = 0; i < 4; ++i) {{
    int before = attempt_count;
    while (attempt_count == before) MqttCheckTick();
  }}
  assert(Mqtt.retry_counter == MQTT_RETRY_SECS);
  // Network drops: MqttCheck is suspended while network_down == 1; FUNC_NETWORK_DOWN runs every second.
  for (int down_sec = 0; down_sec < 60; ++down_sec) {{
    NetworkDownTick();
    assert(Mqtt.retry_counter == 1);
  }}
  // Network returns with broker up: reconnects in 2 ticks (1 s settle + attempt), not 11 ticks.
  broker_up = true;
  int after_net_up = 0;
  while (!Mqtt.connected && after_net_up < 10) {{
    ++after_net_up;
    MqttCheckTick();
  }}
  assert(Mqtt.connected && after_net_up == 2 && Mqtt.retry_counter == 0);

  // If already connected (retry_counter == 0), FUNC_NETWORK_DOWN keeps 0 (does not delay reconnect).
  NetworkDownTick();
  assert(Mqtt.retry_counter == 0);

  // If network returns while broker is still down, first attempt fails and retries settle back to 11 s (no busy loop).
  reset_state(10);
  Mqtt.retry_counter = MQTT_RETRY_SECS;
  NetworkDownTick();
  assert(Mqtt.retry_counter == 1);
  broker_up = false;
  attempt_count = 0;
  int first_try = 0;
  while (attempt_count == 0) {{ ++first_try; MqttCheckTick(); }}
  assert(first_try == 2 && Mqtt.retry_counter == MQTT_RETRY_SECS);
  int second_try = 0;
  while (attempt_count == 1) {{ ++second_try; MqttCheckTick(); }}
  assert(second_try == MQTT_RETRY_SECS + 1);

  return 0;
}}
"""
    compile_and_run_cpp(source, tmp, "patched_retry")


def main() -> int:
    if len(sys.argv) != 2:
        sys.stderr.write("usage: python3 mqtt-retry-test.py PATH_TO_PINNED_TASMOTA\n")
        return 2

    src = Path(sys.argv[1]).resolve()
    head = run(["git", "-C", str(src), "rev-parse", "HEAD"]).stdout.strip()
    assert head == PINNED_TASMOTA_SHA, f"expected pinned Tasmota {PINNED_TASMOTA_SHA}, got {head}"

    with tempfile.TemporaryDirectory(prefix="tasmota-mqtt-retry-test-") as raw_tmp:
        tmp = Path(raw_tmp)
        work = tmp / "tasmota"
        run(["git", "clone", "--quiet", str(src), str(work)])
        assert run(["git", "-C", str(work), "rev-parse", "HEAD"]).stdout.strip() == PINNED_TASMOTA_SHA

        # 1. Verify pinned upstream bug before applying patches.
        check_unpatched_baseline(work, tmp)

        # 2. Apply all patches in build.sh order.
        for patch in PATCHES:
            run(["git", "-C", str(work), "apply", str(patch)])

        # 3. Verify patched retry scheduling, late restoration, network-down clamp, and TLS invariants.
        check_patched_driver(work, tmp)

        # 4. Verify clean reversal in reverse build.sh order leaves the pinned checkout spotless.
        for patch in reversed(PATCHES):
            run(["git", "-C", str(work), "apply", "--reverse", "--check", str(patch)])
            run(["git", "-C", str(work), "apply", "--reverse", str(patch)])
        dirty = run(["git", "-C", str(work), "status", "--porcelain"]).stdout.strip()
        assert dirty == "", f"tree not clean after reverse apply:\n{dirty}"

    print("PASS: baseline 40s/120s regression verified; bounded retry, late restoration, FUNC_NETWORK_DOWN, TLS invariants, and clean patch reversal passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
