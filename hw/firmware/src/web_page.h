#pragma once

// Self-contained status page served from flash. No external assets: the
// hotspot may have no internet. All dynamic text goes through textContent.
inline constexpr char WEB_PAGE_HTML[] = R"html(<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Fire Alarm Node</title>
<style>
body{font-family:system-ui,sans-serif;margin:0 auto;padding:16px;max-width:480px}
h1{font-size:1.3rem;margin:0 0 12px}
dl{display:grid;grid-template-columns:1fr auto;gap:6px 12px;margin:0}
dd{margin:0;text-align:right;font-weight:600}
.banner{padding:10px 12px;border-radius:8px;margin:0 0 12px;font-weight:600}
#gateway{background:#ffe08a}
#offline{background:#e33;color:#fff}
.alarm{color:#d11;font-weight:700}
.bad{color:#b60}
.stale dl{opacity:.4}
.row{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0}
button,input{font:inherit;min-height:44px;padding:8px 12px;border-radius:8px}
input{flex:1;min-width:0;border:1px solid #999}
button{border:0;background:#2563eb;color:#fff}
button:disabled{opacity:.5}
#msg{min-height:1.4em}
</style>
</head>
<body>
<h1>Fire Alarm Node</h1>
<p id="gateway" class="banner" hidden>Gateway offline: local mode</p>
<p id="offline" class="banner" hidden>Board unreachable. Last known values are dimmed; retrying every 2 s.</p>
<dl>
<dt>Smoke</dt><dd id="smoke">n/a</dd>
<dt>Buzzer</dt><dd id="buzzer">n/a</dd>
<dt>Alarm LED</dt><dd id="led">n/a</dd>
<dt>Buzzer mute</dt><dd id="muted">n/a</dd>
<dt>Fire status</dt><dd id="fire">n/a</dd>
<dt>Gateway</dt><dd id="gw">n/a</dd>
<dt>Broker</dt><dd id="mqtt">n/a</dd>
<dt>Broker host</dt><dd id="hostView">n/a</dd>
<dt>Board IP</dt><dd id="ip">n/a</dd>
<dt>RSSI</dt><dd id="rssi">n/a</dd>
<dt>Uptime</dt><dd id="uptime">n/a</dd>
</dl>
<div class="row">
<button id="mute">Mute Buzzer</button>
<button id="test">Test Buzzer/LED (2s)</button>
</div>
<label for="host">Set broker host</label>
<div class="row">
<input id="host" maxlength="63" autocomplete="off" inputmode="url">
<button id="save">Save</button>
</div>
<p id="msg" role="status"></p>
<script>
const $ = id => document.getElementById(id);
const buttons = Array.from(document.querySelectorAll("button"));
// Edits counts every change to the host field; polling only overwrites it once a save has caught up.
let edits = 0, savedEdits = 0;
// A POST bumps gen when it starts and holds busy until it settles: a poll that started
// earlier is discarded (result or failure), and no poll starts while a POST is in flight.
let gen = 0, busy = false;

function duration(t) {
  const m = Math.floor(t / 60), h = Math.floor(m / 60);
  return h ? h + "h " + m % 60 + "m" : m ? m + "m " + t % 60 + "s" : t + "s";
}

function show(s) {
  document.body.classList.remove("stale");
  $("offline").hidden = true;
  $("gateway").hidden = s.gatewayOnline;
  $("smoke").textContent = s.smoke < 0 ? "no valid reading" : s.smoke + " mV";
  $("buzzer").textContent = s.buzzerStatus ? "ON" : "OFF";
  $("led").textContent = s.ledStatus ? "ON" : "OFF";
  $("muted").textContent = s.muted ? "muted" : "not muted";
  $("fire").textContent = s.fireStatus;
  $("fire").classList.toggle("alarm", s.fireStatus !== "NORMAL");
  $("gw").textContent = s.gatewayOnline ? "online" : "offline";
  $("gw").className = s.gatewayOnline ? "" : "bad";
  $("mqtt").textContent = s.mqttConnected ? "connected" : "disconnected";
  $("mqtt").className = s.mqttConnected ? "" : "bad";
  $("hostView").textContent = s.mqttHost;
  if (edits === savedEdits) $("host").value = s.mqttHost;
  $("ip").textContent = s.ip;
  $("rssi").textContent = s.rssi + " dBm";
  $("uptime").textContent = duration(s.uptimeS);
}

function unreachable() {
  document.body.classList.add("stale");
  $("gateway").hidden = true;
  $("offline").hidden = false;
}

async function poll() {
  if (!busy) {
    const seen = gen;
    try {
      const r = await fetch("/api/status");
      if (!r.ok) throw new Error(r.status);
      const s = await r.json();
      if (seen === gen) show(s);
    } catch (e) {
      if (seen === gen) unreachable();
    }
  }
  setTimeout(poll, 2000);
}

async function post(path, body, done) {
  busy = true;
  gen++;
  buttons.forEach(b => b.disabled = true);
  try {
    const rev = edits;
    const r = await fetch(path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
    if (r.ok) {
      const s = await r.json();
      // A save makes the server's host current, unless the user kept typing while it was in flight.
      if (path === "/api/config") savedEdits = rev;
      show(s);
      $("msg").textContent = done;
    } else {
      $("msg").textContent = r.status === 409 ? "alarm active, test refused"
        : r.status === 400 ? "invalid host" : "Request failed (HTTP " + r.status + ")";
    }
  } catch (e) {
    unreachable();
  }
  busy = false;
  buttons.forEach(b => b.disabled = false);
}

$("mute").onclick = () => post("/api/mute", {}, "Buzzer muted");
$("test").onclick = () => post("/api/test", {}, "Testing buzzer and LED for 2 s");
$("save").onclick = () => post("/api/config", {mqttHost: $("host").value.trim()}, "Broker host saved");
$("host").oninput = () => edits++;
poll();
</script>
</body>
</html>
)html";
