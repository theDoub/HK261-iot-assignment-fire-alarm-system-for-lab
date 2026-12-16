import { Link, useParams } from 'react-router';
import { ArrowLeft, MapPin, Wifi, WifiOff, AlertTriangle, Bell, BellOff, Flame, Droplets, Thermometer, Volume2, Sun, Check, Loader2, Wind } from 'lucide-react';
import { STALE_AFTER_SEC } from '../api';
import { detectionStatus } from '../sessionState';
import { formatAge, formatSmoke, formatTime, incidentAlarmActive, physicalAlarm, useSession } from '../session';

const ROLE_TEXT = {
  sensor: 'YoloUNO #1 · Tasmota · AM2301B temperature & humidity · SEN0570 smoke (mV)',
  actuator: 'YoloUNO #2 · buzzer + WS2812 ring',
} as const;

export default function DeviceDetailScreen() {
  const { id } = useParams();
  const { snapshot, devices, alerts, connectionError, muteState, dismissState, ackState, ack, mute, dismiss } = useSession();
  const health = detectionStatus(connectionError ? null : snapshot);
  const device = devices.find(d => d.id === id);

  if (!device) {
    return (
      <div className="min-h-screen bg-gray-50 flex flex-col items-center justify-center gap-3">
        <p className="text-gray-500">Device not found</p>
        <Link to="/devices" className="text-blue-600">Back to devices</Link>
      </div>
    );
  }

  const sensor = device.role === 'sensor';
  const alarmActive = incidentAlarmActive(snapshot);
  const node2 = snapshot?.node2;
  const anyPending = ackState.pending || muteState.pending || dismissState.pending;
  const canDismiss = !!node2?.online && physicalAlarm(snapshot) && !anyPending;
  const deviceAlerts = alerts.filter(a => a.deviceId === device.id).slice(0, 3);
  const fresh = device.readiness === 'fresh';

  const reading = (label: string, icon: typeof Flame, color: string, bg: string, value: string) => (
    <div key={label} className="flex items-center gap-3 p-3 bg-gray-50 rounded-lg">
      <div className={`w-10 h-10 ${bg} rounded-full flex items-center justify-center`}>
        {(() => { const Icon = icon; return <Icon className={`w-5 h-5 ${color}`} />; })()}
      </div>
      <div>
        <p className="text-xs text-gray-500">{label}</p>
        <p className={`font-bold ${fresh ? 'text-gray-900' : 'text-gray-400'}`}>{value}</p>
      </div>
    </div>
  );

  return (
    <div className="min-h-screen bg-gray-50">
      <div className="bg-gradient-to-br from-blue-500 to-blue-600 text-white px-6 pt-12 pb-8 rounded-b-3xl">
        <Link to="/devices" className="inline-flex items-center justify-center w-10 h-10 bg-white/20 hover:bg-white/30 active:bg-white/40 rounded-full mb-6 transition">
          <ArrowLeft className="w-5 h-5" />
        </Link>

        <div className="text-center mb-6">
          <div className="inline-flex items-center justify-center w-20 h-20 bg-white/20 rounded-full mb-4">
            <Flame className="w-12 h-12 text-white" />
          </div>
          <h1 className="text-2xl font-bold mb-1">{device.name}</h1>
          <div className="flex items-center justify-center gap-2 text-blue-100 text-sm">
            <MapPin className="w-4 h-4" />
            <span>{ROLE_TEXT[device.role]}</span>
          </div>
          <p className="mt-1 text-sm tabular-nums select-text">IP: {device.ip ?? '—'}</p>
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div className="bg-white/10 backdrop-blur-sm rounded-xl p-4 text-center border border-white/20">
            {fresh ? (
              <>
                <Wifi className="w-6 h-6 text-green-300 mx-auto mb-2" />
                <p className="text-sm font-medium">Online</p>
              </>
            ) : (
              <>
                <WifiOff className="w-6 h-6 text-red-300 mx-auto mb-2" />
                <p className="text-sm font-medium">{device.readiness === 'stale' ? 'Stale' : 'Offline'}</p>
              </>
            )}
            <p className="text-xs text-blue-100 mt-1">seen {formatAge(device.lastSeenAgoSec)}</p>
          </div>
          <div className="bg-white/10 backdrop-blur-sm rounded-xl p-4 text-center border border-white/20">
            <Sun className="w-6 h-6 text-white mx-auto mb-2" />
            <p className="text-sm font-medium">{sensor ? (snapshot?.coreiotConnected ? 'Cloud linked' : 'Cloud down') : health.gateway}</p>
            <p className="text-xs text-blue-100 mt-1">{sensor ? 'CoreIOT MQTT' : health.detection}</p>
          </div>
        </div>
      </div>

      <div className="px-6 py-6">
        <div className="bg-white rounded-xl p-5 shadow-sm mb-6">
          <h2 className="font-bold text-gray-900 mb-4">Live Readings</h2>
          <div className="grid grid-cols-2 gap-4">
            {sensor ? (
              <>
                {reading('Temperature', Thermometer, 'text-red-600', 'bg-red-100',
                  snapshot?.node1.temperature != null ? `${snapshot.node1.temperature.toFixed(1)}°C` : snapshot?.node1.sensorFault ? 'Sensor fault' : 'No reading')}
                {reading('Humidity', Droplets, 'text-blue-600', 'bg-blue-100',
                  snapshot?.node1.humidity != null ? `${snapshot.node1.humidity.toFixed(0)} %` : '—')}
                {reading('Smoke', Wind, 'text-orange-600', 'bg-orange-100', formatSmoke(snapshot?.node1))}
              </>
            ) : (
              <>
                {reading('Fire status', Flame, 'text-red-600', 'bg-red-100', node2?.fireStatus ?? 'UNKNOWN')}
                {reading('Buzzer', Volume2, 'text-purple-600', 'bg-purple-100',
                  node2 ? (node2.buzzerStatus ? 'ON' : 'OFF') + (node2.muted ? ' (muted)' : '') : '—')}
                {reading('LED ring', Sun, 'text-yellow-600', 'bg-yellow-100', node2 ? (node2.ledStatus ? 'ON' : 'OFF') : '—')}
              </>
            )}
          </div>
          <p className="text-xs text-gray-500 mt-4">
            Readings are reported by the gateway's /api/state. A reading older than {STALE_AFTER_SEC[device.id]} s is shown greyed out.
          </p>
        </div>

        {node2 && !sensor && (
          <div className="bg-white rounded-xl p-5 shadow-sm mb-6">
            <h2 className="font-bold text-gray-900 mb-3">Alarm Controls</h2>
            <div className="grid grid-cols-3 gap-2">
              <button
                onClick={() => void ack()}
                disabled={!alarmActive || anyPending}
                className="px-1 py-3 rounded-xl font-medium text-xs bg-gray-900 hover:bg-gray-800 active:bg-gray-700 disabled:opacity-50 disabled:cursor-not-allowed text-white transition-all transform active:scale-95 flex flex-col items-center justify-center gap-1"
              >
                {ackState.pending ? <Loader2 className="w-5 h-5 animate-spin" /> : <Check className="w-5 h-5" />}
                Acknowledge
              </button>
              <button
                onClick={() => void mute()}
                disabled={!canDismiss}
                className="px-1 py-3 rounded-xl font-medium text-xs bg-orange-500 hover:bg-orange-600 active:bg-orange-700 disabled:opacity-50 disabled:cursor-not-allowed text-white transition-all transform active:scale-95 flex flex-col items-center justify-center gap-1"
              >
                {muteState.pending ? <Loader2 className="w-5 h-5 animate-spin" /> : snapshot?.node2.muted ? <Bell className="w-5 h-5" /> : <BellOff className="w-5 h-5" />}
                {snapshot?.node2.muted ? 'Unmute Buzzer' : 'Mute Buzzer'}
              </button>
              <button
                onClick={() => void dismiss()}
                disabled={!canDismiss}
                className="px-1 py-3 rounded-xl font-medium text-xs bg-red-600 hover:bg-red-700 active:bg-red-800 disabled:opacity-50 disabled:cursor-not-allowed text-white transition-all transform active:scale-95 flex flex-col items-center justify-center gap-1"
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
            {ackState.confirmedAt && <p className="text-sm text-green-700 mt-3">Acknowledged ({formatTime(ackState.confirmedAt)}); outputs are unchanged.</p>}
            {dismissState.confirmedAt && <p className="text-sm text-green-700 mt-3">Alarm dismissed and detection re-armed ({formatTime(dismissState.confirmedAt)}).</p>}
            <p className="text-xs text-gray-500 mt-3">
              Changing the buzzer leaves the alarm and LED active.
            </p>
          </div>
        )}

        {deviceAlerts.length > 0 && (
          <div className="bg-white rounded-xl p-5 shadow-sm mb-6">
            <div className="flex items-center justify-between mb-4">
              <h2 className="font-bold text-gray-900">Recent Alerts</h2>
              <Link to="/alerts" className="text-sm text-blue-600 hover:text-blue-700">View All</Link>
            </div>
            <div className="space-y-3">
              {deviceAlerts.map((alert) => (
                <Link
                  key={alert.id}
                  to={`/alerts/${alert.id}`}
                  className="flex items-center justify-between p-3 bg-gray-50 rounded-lg hover:bg-gray-100 active:bg-gray-200 transition"
                >
                  <div className="flex items-center gap-3">
                    <AlertTriangle className={`w-5 h-5 ${alert.level === 'high' ? 'text-red-500' : 'text-orange-500'}`} />
                    <div>
                      <p className={`text-xs font-bold ${alert.level === 'high' ? 'text-red-700' : 'text-orange-700'}`}>
                        {alert.level.toUpperCase()} · {alert.status}
                      </p>
                      <p className="text-sm text-gray-600">{formatTime(alert.startedAt)}</p>
                    </div>
                  </div>
                </Link>
              ))}
            </div>
          </div>
        )}

        <div className="bg-white rounded-xl p-5 shadow-sm">
          <h2 className="font-bold text-gray-900 mb-3">Device Information</h2>
          <div className="space-y-2 text-sm">
            <div className="flex justify-between py-2 border-b border-gray-100">
              <span className="text-gray-500">Device ID</span>
              <span className="font-medium text-gray-900">{device.id}</span>
            </div>
            <div className="flex justify-between py-2 border-b border-gray-100">
              <span className="text-gray-500">Role</span>
              <span className="font-medium text-gray-900 capitalize">{device.role}</span>
            </div>
            <div className="flex justify-between py-2">
              <span className="text-gray-500">Last seen</span>
              <span className="font-medium text-gray-900">{formatAge(device.lastSeenAgoSec)}</span>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
