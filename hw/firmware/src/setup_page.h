#pragma once

// Self-contained AP-setup page served from flash in setup mode. No external assets, textContent
// only for dynamic text, same visual language as web_page.h.
#ifdef USE_FIREALARM_NODE
#define FIRE_NODE_NUMBER "1"
#else
#define FIRE_NODE_NUMBER "2"
#endif
inline constexpr char SETUP_PAGE_HTML[] = R"html(<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Fire Alarm Node )html" FIRE_NODE_NUMBER R"html( Setup</title>
<style>
body{font-family:system-ui,sans-serif;margin:0 auto;padding:16px;max-width:480px}
h1{font-size:1.3rem;margin:0 0 12px}
.note{padding:10px 12px;border-radius:8px;margin:0 0 12px;background:#ffe08a}
label{display:block;margin:10px 0 4px;font-weight:600}
input{font:inherit;width:100%;box-sizing:border-box;min-height:44px;padding:8px 10px;border:1px solid #999;border-radius:8px}
.row{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0}
button{font:inherit;min-height:44px;padding:8px 12px;border-radius:8px}
button{border:0;background:#2563eb;color:#fff}
button:disabled{opacity:.5}
.bad{color:#b60}
.ok{color:#171}
#msg{min-height:1.4em}
</style>
</head>
<body>
<h1>Fire Alarm Node )html" FIRE_NODE_NUMBER R"html( Setup</h1>
<p class="note">During the Wi-Fi test the setup AP follows the hotspot channel, so this phone may briefly drop off the setup AP and must rejoin it.</p>
<form id="cfg">
<label for="ssid">Wi-Fi SSID</label>
<input id="ssid" autocomplete="off" maxlength="32">
<label for="wpass">Wi-Fi password (leave empty for open Wi-Fi)</label>
<input id="wpass" type="password" autocomplete="off" maxlength="63">
<label for="host">MQTT host (numeric IPv4 of the laptop)</label>
<input id="host" autocomplete="off" maxlength="63">
<label for="user">MQTT username</label>
<input id="user" value="node)html" FIRE_NODE_NUMBER R"html(" autocomplete="off" maxlength="32">
<label for="mpass">MQTT password</label>
<input id="mpass" type="password" autocomplete="off" maxlength="64">
</form>
<div class="row">
<button id="save">Save &amp; Test Wi-Fi</button>
<button id="prod" disabled>Switch to Production</button>
</div>
<p id="status" role="status">Wi-Fi test: idle</p>
<p id="msg" role="status"></p>
<script>
const $ = id => document.getElementById(id);
let prodOk = false;

function render(s) {
  const map = {idle: "idle", testing: "testing...", ok: "connected", fail: "failed — check credentials and retry"};
  let text = "Wi-Fi test: " + (map[s.wifi] || s.wifi);
  if (s.wifi === "ok" && s.ip) text += " (" + s.ip + ")";
  const node = s.role === "node1" ? "1" : s.role === "node2" ? "2" : "";
  if (node && /^[0-9a-f]{6}$/.test(s.id)) {
    text += ` · Node ${node} · FireAlarm-Node${node}-${s.id}`;
  }
  $("status").textContent = text;
  $("status").className = s.wifi === "ok" ? "ok" : s.wifi === "fail" ? "bad" : "";
  prodOk = s.wifi === "ok";
  $("prod").disabled = !prodOk;
}

async function poll() {
  try {
    const r = await fetch("/api/setup-status");
    if (r.ok) render(await r.json());
  } catch (e) {}
  setTimeout(poll, 2000);
}

$("save").onclick = async () => {
  $("msg").textContent = "";
  const body = JSON.stringify({
    ssid: $("ssid").value,
    wpass: $("wpass").value,
    host: $("host").value,
    user: $("user").value,
    mpass: $("mpass").value
  });
  try {
    const r = await fetch("/api/config", {method: "POST", headers: {"Content-Type": "application/json"}, body});
    const j = await r.json();
    if (r.ok) {
      $("msg").textContent = "Only Wi-Fi is tested, not MQTT. Switch to Production to finish.";
      prodOk = false;
      $("prod").disabled = true;
    } else {
      $("msg").textContent = j.error || "Request failed (HTTP " + r.status + ")";
    }
  } catch (e) {
    $("msg").textContent = "Setup AP unreachable; rejoin the setup Wi-Fi";
  }
};

$("prod").onclick = async () => {
  if (!prodOk) return;
  $("prod").disabled = true;
  $("msg").textContent = "Switching to production mode...";
  try {
    const r = await fetch("/api/production", {method: "POST", headers: {"Content-Type": "application/json"}, body: "{}"});
    $("msg").textContent = r.ok ? "Rebooting into production mode" : (await r.json()).error;
  } catch (e) {
    $("msg").textContent = "No confirmation. Check the hotspot or rejoin setup Wi-Fi.";
  }
};

poll();
</script>
</body>
</html>
)html";
#undef FIRE_NODE_NUMBER
