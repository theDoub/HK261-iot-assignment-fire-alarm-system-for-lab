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
#gateway,#cloud{background:#ffe08a}
#offline{background:#e33;color:#fff}
.alarm{color:#d11;font-weight:700}
.bad{color:#b60}
.stale dl{opacity:.4}
.row{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0}
button{font:inherit;min-height:44px;padding:8px 12px;border-radius:8px}
button{border:0;background:#2563eb;color:#fff}
button:disabled{opacity:.5}
#msg{min-height:1.4em}
</style>
</head>
<body>
<h1>Fire Alarm Node</h1>
<p id="gateway" class="banner" hidden>Gateway offline: local mode</p>
<p id="cloud" class="banner" hidden>Gateway online, cloud detections paused: local mode</p>
<p id="offline" class="banner" hidden>Board unreachable. Last known values are dimmed; retrying every 2 s.</p>
<dl>
<dt>Peer link</dt><dd id="peer">n/a</dd>
<dt>Smoke sensor</dt><dd id="sensor">n/a</dd>
<dt>Buzzer</dt><dd id="buzzer">n/a</dd>
<dt>Alarm LED</dt><dd id="led">n/a</dd>
<dt>Buzzer mute</dt><dd id="muted">n/a</dd>
<dt>Fire status</dt><dd id="fire">n/a</dd>
<dt>Gateway</dt><dd id="gw">n/a</dd>
<dt>Cloud detection</dt><dd id="cloudState">n/a</dd>
<dt>Broker</dt><dd id="mqtt">n/a</dd>
<dt>Board IP</dt><dd id="ip">n/a</dd>
<dt>RSSI</dt><dd id="rssi">n/a</dd>
<dt>Uptime</dt><dd id="uptime">n/a</dd>
</dl>
<div class="row">
<button id="mute">Mute Buzzer</button>
<button id="dismiss">Dismiss Alarm</button>
<button id="test">Test Buzzer/LED (2s)</button>
<button id="reconfig">Reconfigure (AP mode)</button>
</div>
<p id="msg" role="status"></p>
<script>
const $ = id => document.getElementById(id);
const buttons = Array.from(document.querySelectorAll("button"));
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
  $("cloud").hidden = !s.gatewayOnline || s.cloudDetectionReady;
  $("cloudState").textContent =
    !s.gatewayOnline ? "no gateway" : s.cloudDetectionReady ? "ready" : "paused";
  $("cloudState").className = s.gatewayOnline && !s.cloudDetectionReady ? "bad" : "";
  $("peer").textContent = s.linkFault ? "No recent frame" : "Receiving";
  $("peer").className = s.linkFault ? "bad" : "";
  $("sensor").textContent = s.linkFault ? "Unknown" : s.sensorFault || "Available";
  $("sensor").className = !s.linkFault && s.sensorFault ? "bad" : "";
  $("buzzer").textContent = s.buzzerStatus ? "ON" : "OFF";
  $("led").textContent = s.ledStatus ? "ON" : "OFF";
  $("muted").textContent = s.muted ? "muted" : "not muted";
  $("fire").textContent = s.fireStatus;
  $("fire").classList.toggle("alarm", s.fireStatus !== "NORMAL");
  $("gw").textContent = s.gatewayOnline ? "online" : "offline";
  $("gw").className = s.gatewayOnline ? "" : "bad";
  $("mqtt").textContent = s.mqttConnected ? "connected" : "disconnected";
  $("mqtt").className = s.mqttConnected ? "" : "bad";
  $("ip").textContent = s.ip;
  $("rssi").textContent = s.rssi + " dBm";
  $("uptime").textContent = duration(s.uptimeS);
}

function unreachable() {
  document.body.classList.add("stale");
  $("gateway").hidden = true;
  $("cloud").hidden = true;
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
    const r = await fetch(path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
    const j = await r.json();
    if (r.ok) {
      if (path !== "/api/setup") show(j);
      $("msg").textContent = done;
    } else {
      $("msg").textContent = r.status === 409 ? "alarm active, test refused"
        : (j && j.error) ? j.error : "Request failed (HTTP " + r.status + ")";
    }
  } catch (e) {
    unreachable();
  }
  busy = false;
  buttons.forEach(b => b.disabled = false);
}

$("mute").onclick = () => post("/api/mute", {}, "Buzzer muted");
$("dismiss").onclick = () => post("/api/dismiss", {}, "Alarm dismissed; detection re-armed");
$("test").onclick = () => post("/api/test", {}, "Testing buzzer and LED for 2 s");
$("reconfig").onclick = () => {
  if (confirm("Open setup Wi-Fi? Node 2 will stop receiving alarms until you switch back to Production.")) {
    post("/api/setup", {}, "Rebooting into AP setup mode");
  }
};
poll();
</script>
</body>
</html>
)html";
