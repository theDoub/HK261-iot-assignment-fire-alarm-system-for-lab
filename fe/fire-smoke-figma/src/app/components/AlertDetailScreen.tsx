import { Link, useParams } from 'react-router';
import { ArrowLeft, AlertTriangle, Eye, BellOff, Flame, Info, Bell, Loader2 } from 'lucide-react';
import { formatSmoke, formatTime, incidentAlarmActive, physicalAlarm, useSession } from '../session';

export default function AlertDetailScreen() {
  const { id } = useParams();
  const { alerts, snapshot, ackState, muteState, dismissState, ack, mute, dismiss } = useSession();
  const alert = alerts.find(a => a.id === id);

  if (!alert) {
    return (
      <div className="min-h-screen bg-gray-50 flex flex-col items-center justify-center gap-3">
        <p className="text-gray-500">{dismissState.confirmedAt ? 'Alarm dismissed' : 'Alert not found'}</p>
        {dismissState.confirmedAt && (
          <p className="text-sm text-green-700">Alarm dismissed and detection re-armed ({formatTime(dismissState.confirmedAt)}).</p>
        )}
        <Link to="/alerts" className="text-blue-600">Back to alerts</Link>
      </div>
    );
  }

  const high = alert.level === 'high';
  const alarmActive = incidentAlarmActive(snapshot);
  const anyPending = ackState.pending || muteState.pending || dismissState.pending;
  const showDismiss = !!snapshot && (physicalAlarm(snapshot) || !!dismissState.confirmedAt);
  const canDismiss = !!snapshot?.node2.online && physicalAlarm(snapshot) && !anyPending;

  return (
    <div className="min-h-screen bg-gray-50">
      <div className={`${high ? 'bg-gradient-to-br from-red-500 to-red-600' : 'bg-gradient-to-br from-orange-500 to-orange-600'} text-white px-6 pt-12 pb-8 rounded-b-3xl`}>
        <Link to="/alerts" className="inline-flex items-center justify-center w-10 h-10 bg-white/20 hover:bg-white/30 active:bg-white/40 rounded-full mb-6 transition">
          <ArrowLeft className="w-5 h-5" />
        </Link>

        <div className="text-center mb-6">
          <div className={`inline-flex items-center justify-center w-20 h-20 rounded-full mb-4 ${high ? 'bg-red-400' : 'bg-orange-400'}`}>
            <AlertTriangle className="w-12 h-12 text-white" />
          </div>
          <span className={`inline-block text-xs font-bold px-3 py-1.5 rounded-full mb-3 ${high ? 'bg-red-900 text-red-100' : 'bg-orange-900 text-orange-100'}`}>
            {alert.level.toUpperCase()} ALERT
          </span>
          <h1 className="text-2xl font-bold mb-1">{alert.deviceName}</h1>
          <p className="text-white/90">{formatTime(alert.startedAt)}</p>
        </div>
      </div>

      <div className="px-6 py-6">
        <div className="bg-white rounded-xl p-5 shadow-sm mb-6">
          <h2 className="font-bold text-gray-900 mb-4 flex items-center gap-2">
            <Info className="w-5 h-5 text-gray-600" />
            Alert Details
          </h2>
          <div className="space-y-3">
            <div className="flex justify-between py-2 border-b border-gray-100">
              <span className="text-gray-500">Device ID</span>
              <span className="font-medium text-gray-900">{alert.deviceId}</span>
            </div>
            <div className="flex justify-between py-2 border-b border-gray-100">
              <span className="text-gray-500">Alert Level</span>
              <span className={`font-bold ${high ? 'text-red-600' : 'text-orange-600'}`}>{alert.level.toUpperCase()}</span>
            </div>
            <div className="flex justify-between py-2 border-b border-gray-100">
              <span className="text-gray-500">Status</span>
              <span className="font-medium text-gray-900 capitalize">{alert.status}</span>
            </div>
            <div className="flex justify-between py-2 border-b border-gray-100">
              <span className="text-gray-500">Fire status at gateway</span>
              <span className="font-medium text-gray-900">{snapshot?.node2.fireStatus ?? 'unknown'}</span>
            </div>
            <div className="flex justify-between py-2">
              <span className="text-gray-500">Smoke now</span>
              <span className="font-medium text-gray-900">{formatSmoke(snapshot?.node1)}</span>
            </div>
          </div>
        </div>

        <div className={`${high ? 'bg-red-50 border-red-200' : 'bg-orange-50 border-orange-200'} border rounded-xl p-4 mb-6`}>
          <h3 className={`font-bold mb-2 ${high ? 'text-red-900' : 'text-orange-900'}`}>Recommended Action</h3>
          <p className={`text-sm ${high ? 'text-red-800' : 'text-orange-800'}`}>
            {high
              ? 'Evacuate and call 114 if there is a real fire. Muting only silences the buzzer; once the area is safe, dismiss the alarm and confirm on YoloUNO #2’s own page (/api/status) that fireStatus is NORMAL.'
              : 'Clear the smoke source and ventilate the area. Once the area is safe, dismiss the alarm to re-arm detection; if smoke or heat is still present, the alarm starts again after three new readings.'}
          </p>
        </div>

        <div className="space-y-3">
          {alarmActive && (
            <button
              onClick={() => void ack()}
              disabled={anyPending}
              className="w-full bg-gray-900 hover:bg-gray-800 active:bg-gray-700 disabled:opacity-50 text-white py-3.5 rounded-xl font-medium shadow-sm hover:shadow-md transition-all transform active:scale-95 flex items-center justify-center gap-2"
            >
              {ackState.pending ? <Loader2 className="w-5 h-5 animate-spin" /> : <Eye className="w-5 h-5" />}
              Acknowledge Alert
            </button>
          )}

          {snapshot?.node2.online && physicalAlarm(snapshot) && (
            <button
              onClick={() => void mute()}
              disabled={anyPending}
              className="w-full bg-orange-500 hover:bg-orange-600 active:bg-orange-700 disabled:opacity-50 text-white py-3.5 rounded-xl font-medium shadow-sm hover:shadow-md transition-all transform active:scale-95 flex items-center justify-center gap-2"
            >
              {muteState.pending ? <Loader2 className="w-5 h-5 animate-spin" /> : snapshot?.node2.muted ? <Bell className="w-5 h-5" /> : <BellOff className="w-5 h-5" />}
              {snapshot?.node2.muted ? 'Unmute Buzzer' : 'Mute Buzzer'}
            </button>
          )}

          {showDismiss && (
            <button
              onClick={() => void dismiss()}
              disabled={!canDismiss}
              className="w-full bg-red-600 hover:bg-red-700 active:bg-red-800 disabled:opacity-50 text-white py-3.5 rounded-xl font-medium shadow-sm hover:shadow-md transition-all transform active:scale-95 flex items-center justify-center gap-2"
            >
              {dismissState.pending ? <Loader2 className="w-5 h-5 animate-spin" /> : <Flame className="w-5 h-5" />}
              Dismiss Alarm
            </button>
          )}

          {showDismiss && (
            <p className="text-xs text-gray-500 px-1">If smoke or heat is still present, the alarm starts again after three new readings.</p>
          )}
          {ackState.error && <p className="text-sm text-red-600 px-1">{ackState.error}</p>}
          {muteState.error && <p className="text-sm text-red-600 px-1">{muteState.error}</p>}
          {dismissState.error && <p className="text-sm text-red-600 px-1">{dismissState.error}</p>}
          {ackState.confirmedAt && <p className="text-sm text-green-700 px-1">Acknowledged at {formatTime(ackState.confirmedAt)}.</p>}
          {muteState.confirmedAt && <p className="text-sm text-green-700 px-1">Buzzer change confirmed by the board ({formatTime(muteState.confirmedAt)}).</p>}
          {dismissState.confirmedAt && <p className="text-sm text-green-700 px-1">Alarm dismissed and detection re-armed ({formatTime(dismissState.confirmedAt)}).</p>}

          <Link
            to={`/devices/${alert.deviceId}`}
            className="w-full bg-white hover:bg-gray-50 active:bg-gray-100 text-gray-900 border border-gray-300 py-3.5 rounded-xl font-medium shadow-sm hover:shadow-md transition-all flex items-center justify-center gap-2"
          >
            View Device Details
          </Link>
        </div>
      </div>
    </div>
  );
}
