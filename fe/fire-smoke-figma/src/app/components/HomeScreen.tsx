import { Link } from 'react-router';
import { Shield, AlertTriangle, Wifi, WifiOff, Bell, BellOff, Settings, ChevronRight, Check, Thermometer, Droplets, Wind, Loader2, Flame } from 'lucide-react';
import { NODE2_ID } from '../api';
import { detectionStatus } from '../sessionState';
import { formatAge, formatSmoke, formatTime, incidentAlarmActive, physicalAlarm, useSession } from '../session';

function DeviceCard({ id }: { id: string }) {
  const { devices, snapshot } = useSession();
  const device = devices.find(d => d.id === id);
  const node = snapshot?.[id === 'sensor' ? 'node1' : 'node2'];
  const online = device?.online ?? false;
  const stale = device?.readiness !== 'fresh';
  const fresh = online && !stale;
  const sensor = id === 'sensor';

  return (
    <Link
      to={`/devices/${id}`}
      className="block bg-white rounded-xl p-4 shadow-sm hover:shadow-md active:shadow-lg transition"
    >
      <div className="flex items-center justify-between mb-2">
        <span className="font-bold text-gray-900">{device?.name ?? (id === 'sensor' ? 'YoloUNO Sensor' : 'YoloUNO Actuator')}</span>
        <span className={`flex items-center gap-1 text-xs font-medium px-2 py-1 rounded-full ${
          !online ? 'bg-gray-100 text-gray-600' : stale ? 'bg-orange-100 text-orange-700' : 'bg-green-100 text-green-700'
        }`}>
          {online ? <Wifi className="w-3 h-3" /> : <WifiOff className="w-3 h-3" />}
          {!online ? 'Offline' : stale ? 'Stale' : 'Online'}
        </span>
      </div>
      <p className="mb-2 text-xs text-gray-500 tabular-nums">IP: {device?.ip ?? '—'}</p>
      <div className="flex flex-wrap items-center gap-3 text-sm">
        {sensor ? (
          <>
            <span className={`flex items-center gap-1 ${fresh ? 'text-gray-900' : 'text-gray-400'}`}>
              <Thermometer className="w-4 h-4 text-red-500" />
              {snapshot?.node1.temperature != null ? `${snapshot.node1.temperature.toFixed(1)}°C` : '—'}
            </span>
            <span className={`flex items-center gap-1 ${fresh ? 'text-gray-900' : 'text-gray-400'}`}>
              <Droplets className="w-4 h-4 text-blue-500" />
              {snapshot?.node1.humidity != null ? `${snapshot.node1.humidity.toFixed(0)}%` : '—'}
            </span>
            <span className="flex items-center gap-1">
              <Wind className="w-4 h-4 text-orange-500" />
              {formatSmoke(snapshot?.node1)}
            </span>
          </>
        ) : (
          <span>{snapshot?.node2.fireStatus ?? '—'}</span>
        )}
        <span className="text-gray-500 ml-auto">seen {formatAge(node?.lastSeenAgoSec ?? null)}</span>
      </div>
    </Link>
  );
}

export default function HomeScreen() {
  const { snapshot, devices, alerts, connectionError, observedAt, muteState, dismissState, ackState, ack, mute, dismiss } = useSession();
  const onlineDevices = devices.filter(d => d.online);
  const alarmActive = incidentAlarmActive(snapshot);
  const activeAlerts = alerts.filter(a => a.status !== 'resolved');
  const latestAlert = alerts[0];
  const health = detectionStatus(connectionError ? null : snapshot);
  const unavailable = !health.ready || snapshot?.node1.smoke == null || snapshot.node1.temperature == null
    || devices.some(d => d.readiness !== 'fresh');
  const anyPending = ackState.pending || muteState.pending || dismissState.pending;
  const canMute = !!snapshot?.node2.online && physicalAlarm(snapshot) && !anyPending;
  const canAck = alarmActive && !anyPending;
  const canDismiss = !!snapshot?.node2.online && physicalAlarm(snapshot) && !anyPending;

  return (
    <div className="min-h-screen bg-gray-50">
      <div className="bg-gradient-to-br from-red-500 to-orange-600 text-white px-6 pt-12 pb-8 rounded-b-3xl">
        <div className="flex items-center justify-between mb-6">
          <div>
            <p className="text-red-100 text-sm">Local IoT Gateway</p>
            <h1 className="text-2xl font-bold">Lab Monitoring</h1>
            <p className="text-red-100 text-xs mt-1">
              {observedAt ? `Updated ${formatTime(observedAt)}` : 'Waiting for /api/state'}
            </p>
          </div>
          <Link to="/profile" className="w-10 h-10 bg-white/20 rounded-full flex items-center justify-center hover:bg-white/30 active:bg-white/40 transition" aria-label="Gateway settings">
            <Settings className="w-5 h-5" />
          </Link>
        </div>

        <div className="bg-white/10 backdrop-blur-sm rounded-2xl p-5 border border-white/20">
          <div className="flex items-center gap-3 mb-2">
            <Shield className={`w-8 h-8 ${activeAlerts.length > 0 ? 'text-red-200' : unavailable ? 'text-orange-100' : 'text-green-300'}`} />
            <div>
              <p className="text-sm text-white/80">Safety Status</p>
              <p className="text-xl font-bold">
                {connectionError ? 'Gateway Unreachable' : !snapshot ? 'Connecting…' : activeAlerts.length > 0 ? 'Alert Active' : unavailable ? 'Monitoring incomplete' : 'All Clear'}
                {!connectionError && activeAlerts.length > 0 && snapshot?.acknowledged && ' · Acknowledged'}
              </p>
            </div>
          </div>
          <p className="mb-1 text-sm font-medium">{health.gateway} · {health.detection}</p>
          {snapshot && (
            <p className="text-xs text-white/80">
              {snapshot.node2.fireStatus} · buzzer {snapshot.node2.buzzerStatus ? 'ON' : 'off'} · LED {snapshot.node2.ledStatus ? 'ON' : 'off'}
              {snapshot.node2.muted ? ' · muted' : ''}
            </p>
          )}
        </div>
      </div>

      <div className="px-6 -mt-6">
        <div className="grid grid-cols-3 gap-3 mb-6">
          <div className="bg-white rounded-xl p-4 shadow-sm">
            <div className="flex items-center justify-center w-10 h-10 bg-red-100 rounded-full mb-2 mx-auto">
              <AlertTriangle className="w-5 h-5 text-red-600" />
            </div>
            <p className="text-2xl font-bold text-center text-gray-900">{activeAlerts.length}</p>
            <p className="text-xs text-gray-500 text-center mt-1">Active Alerts</p>
          </div>

          <div className="bg-white rounded-xl p-4 shadow-sm">
            <div className="flex items-center justify-center w-10 h-10 bg-green-100 rounded-full mb-2 mx-auto">
              <Wifi className="w-5 h-5 text-green-600" />
            </div>
            <p className="text-2xl font-bold text-center text-gray-900">{onlineDevices.length}</p>
            <p className="text-xs text-gray-500 text-center mt-1">Online</p>
          </div>

          <div className="bg-white rounded-xl p-4 shadow-sm">
            <div className="flex items-center justify-center w-10 h-10 bg-orange-100 rounded-full mb-2 mx-auto">
              <BellOff className="w-5 h-5 text-orange-600" />
            </div>
            <p className="text-2xl font-bold text-center text-gray-900">{devices.length}</p>
            <p className="text-xs text-gray-500 text-center mt-1">Devices</p>
          </div>
        </div>

        {connectionError && (
          <div className="bg-red-50 border border-red-200 rounded-xl p-4 mb-6 text-sm text-red-800">
            <p className="font-bold mb-1">Cannot reach gateway.py</p>
            <p>{connectionError}. Check that the gateway is running and that your origin and token are correct (Profile → Gateway connection).</p>
          </div>
        )}

        {snapshot && (physicalAlarm(snapshot) || snapshot.acknowledged || dismissState.confirmedAt) && (
          <div className="bg-white rounded-xl p-5 shadow-sm mb-6">
            <h2 className="font-bold text-gray-900 mb-3">Alarm Controls</h2>
            <div className="grid grid-cols-3 gap-2">
              <button
                onClick={() => void ack()}
                disabled={!canAck}
                className="px-1 py-3 rounded-xl font-medium text-xs bg-gray-900 hover:bg-gray-800 active:bg-gray-700 disabled:opacity-50 disabled:cursor-not-allowed text-white transition flex flex-col items-center justify-center gap-1"
              >
                {ackState.pending ? <Loader2 className="w-5 h-5 animate-spin" /> : <Check className="w-5 h-5" />}
                Acknowledge
              </button>
              <button
                onClick={() => void mute()}
                disabled={!canMute}
                className="px-1 py-3 rounded-xl font-medium text-xs bg-orange-500 hover:bg-orange-600 active:bg-orange-700 disabled:opacity-50 disabled:cursor-not-allowed text-white transition flex flex-col items-center justify-center gap-1"
              >
                {muteState.pending ? <Loader2 className="w-5 h-5 animate-spin" /> : snapshot?.node2.muted ? <Bell className="w-5 h-5" /> : <BellOff className="w-5 h-5" />}
                {snapshot?.node2.muted ? 'Unmute Buzzer' : 'Mute Buzzer'}
              </button>
              <button
                onClick={() => void dismiss()}
                disabled={!canDismiss}
                className="px-1 py-3 rounded-xl font-medium text-xs bg-red-600 hover:bg-red-700 active:bg-red-800 disabled:opacity-50 disabled:cursor-not-allowed text-white transition flex flex-col items-center justify-center gap-1"
              >
                {dismissState.pending ? <Loader2 className="w-5 h-5 animate-spin" /> : <Flame className="w-5 h-5" />}
                Dismiss Alarm
              </button>
            </div>
            <p className="text-xs text-gray-500 mt-3">If smoke or heat is still present, the alarm starts again after three new readings.</p>
            {ackState.error && <p className="text-sm text-red-600 mt-3">{ackState.error}</p>}
            {muteState.error && <p className="text-sm text-red-600 mt-3">{muteState.error}</p>}
            {dismissState.error && <p className="text-sm text-red-600 mt-3">{dismissState.error}</p>}
            {muteState.confirmedAt && <p className="text-sm text-green-700 mt-3">Buzzer change confirmed by the board ({formatTime(muteState.confirmedAt)}).</p>}
            {ackState.confirmedAt && <p className="text-sm text-green-700 mt-3">Acknowledged by the gateway ({formatTime(ackState.confirmedAt)}).</p>}
            {dismissState.confirmedAt && <p className="text-sm text-green-700 mt-3">Alarm dismissed and detection re-armed ({formatTime(dismissState.confirmedAt)}).</p>}
            {snapshot.acknowledged && snapshot.ackAgoSec != null && (
              <p className="text-xs text-gray-500 mt-2">Acknowledged {formatAge(snapshot.ackAgoSec)}; the buzzer and LED stay on until the alarm clears or is muted.</p>
            )}
          </div>
        )}

        <h2 className="text-lg font-bold text-gray-900 mb-3">Devices</h2>
        <div className="space-y-3 mb-6">
          <DeviceCard id="sensor" />
          <DeviceCard id={NODE2_ID} />
        </div>

        {latestAlert && (
          <div className="mb-6">
            <div className="flex items-center justify-between mb-3">
              <h2 className="text-lg font-bold text-gray-900">Latest Alert</h2>
              <Link to="/alerts" className="text-sm text-red-500 hover:text-red-600 transition">
                View All
              </Link>
            </div>
            <Link to={`/alerts/${latestAlert.id}`} className="block">
              <div className={`bg-white rounded-xl p-5 shadow-sm border-l-4 ${
                latestAlert.level === 'high' ? 'border-red-500' : 'border-orange-500'
              } hover:shadow-md active:shadow-lg transition`}>
                <div className="flex items-start justify-between mb-3">
                  <div className="flex-1">
                    <div className="flex items-center gap-2 mb-1">
                      <span className={`text-xs font-bold px-2.5 py-1 rounded-full ${
                        latestAlert.level === 'high' ? 'bg-red-100 text-red-700' : 'bg-orange-100 text-orange-700'
                      }`}>
                        {latestAlert.level.toUpperCase()}
                      </span>
                      <span className="text-xs px-2.5 py-1 rounded-full bg-gray-100 text-gray-700">{latestAlert.status}</span>
                    </div>
                    <h3 className="font-bold text-gray-900">{latestAlert.deviceName}</h3>
                    <p className="text-sm text-gray-500">{formatTime(latestAlert.startedAt)}</p>
                  </div>
                  <AlertTriangle className={`w-6 h-6 ${latestAlert.level === 'high' ? 'text-red-500' : 'text-orange-500'}`} />
                </div>
              </div>
            </Link>
          </div>
        )}

        <div>
          <h2 className="text-lg font-bold text-gray-900 mb-3">Quick Actions</h2>
          <div className="space-y-3">
            <Link
              to="/alerts"
              className="flex items-center justify-between bg-white rounded-xl p-4 shadow-sm hover:shadow-md active:shadow-lg transition"
            >
              <div className="flex items-center gap-3">
                <div className="w-10 h-10 bg-red-100 rounded-full flex items-center justify-center">
                  <Bell className="w-5 h-5 text-red-600" />
                </div>
                <span className="font-medium text-gray-900">View All Alerts</span>
              </div>
              <ChevronRight className="w-5 h-5 text-gray-400" />
            </Link>

            <Link
              to="/devices"
              className="flex items-center justify-between bg-white rounded-xl p-4 shadow-sm hover:shadow-md active:shadow-lg transition"
            >
              <div className="flex items-center gap-3">
                <div className="w-10 h-10 bg-blue-100 rounded-full flex items-center justify-center">
                  <Wifi className="w-5 h-5 text-blue-600" />
                </div>
                <span className="font-medium text-gray-900">Manage Devices</span>
              </div>
              <ChevronRight className="w-5 h-5 text-gray-400" />
            </Link>
          </div>
        </div>
      </div>
    </div>
  );
}
