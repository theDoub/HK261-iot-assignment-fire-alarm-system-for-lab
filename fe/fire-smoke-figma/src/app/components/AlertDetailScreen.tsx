import { Link, useParams } from 'react-router';
import { ArrowLeft, AlertTriangle, Eye, BellOff, Info, Loader2 } from 'lucide-react';
import { formatTime, incidentAlarmActive, useSession } from '../session';

export default function AlertDetailScreen() {
  const { id } = useParams();
  const { alerts, snapshot, ackState, muteState, ack, mute } = useSession();
  const alert = alerts.find(a => a.id === id);

  if (!alert) {
    return (
      <div className="min-h-screen bg-gray-50 flex flex-col items-center justify-center gap-3">
        <p className="text-gray-500">Alert not found</p>
        <Link to="/alerts" className="text-blue-600">Back to alerts</Link>
      </div>
    );
  }

  const high = alert.level === 'high';
  const alarmActive = incidentAlarmActive(snapshot);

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
              <span className="font-medium text-gray-900">{snapshot?.node2.smoke != null ? `${Math.round(snapshot.node2.smoke)} mV` : 'invalid sample'}</span>
            </div>
          </div>
        </div>

        <div className={`${high ? 'bg-red-50 border-red-200' : 'bg-orange-50 border-orange-200'} border rounded-xl p-4 mb-6`}>
          <h3 className={`font-bold mb-2 ${high ? 'text-red-900' : 'text-orange-900'}`}>Recommended Action</h3>
          <p className={`text-sm ${high ? 'text-red-800' : 'text-orange-800'}`}>
            {high
              ? 'A local alarm was reported. Mute the buzzer here and confirm on YoloUNO #2’s own page (/api/status) that buzzerStatus is false. Evacuate and call 114 if there is a real fire.'
              : 'Clear the smoke source, ventilate the area and keep the page open until fireStatus returns to NORMAL.'}
          </p>
        </div>

        <div className="space-y-3">
          {alarmActive && (
            <button
              onClick={() => void ack()}
              disabled={ackState.pending || muteState.pending}
              className="w-full bg-gray-900 hover:bg-gray-800 active:bg-gray-700 disabled:opacity-50 text-white py-3.5 rounded-xl font-medium shadow-sm hover:shadow-md transition-all transform active:scale-95 flex items-center justify-center gap-2"
            >
              {ackState.pending ? <Loader2 className="w-5 h-5 animate-spin" /> : <Eye className="w-5 h-5" />}
              Acknowledge Alert
            </button>
          )}

          {alarmActive && (
            <button
              onClick={() => void mute()}
              disabled={ackState.pending || muteState.pending}
              className="w-full bg-orange-500 hover:bg-orange-600 active:bg-orange-700 disabled:opacity-50 text-white py-3.5 rounded-xl font-medium shadow-sm hover:shadow-md transition-all transform active:scale-95 flex items-center justify-center gap-2"
            >
              {muteState.pending ? <Loader2 className="w-5 h-5 animate-spin" /> : <BellOff className="w-5 h-5" />}
              Mute Buzzer
            </button>
          )}

          {ackState.error && <p className="text-sm text-red-600 px-1">{ackState.error}</p>}
          {muteState.error && <p className="text-sm text-red-600 px-1">{muteState.error}</p>}
          {ackState.confirmedAt && <p className="text-sm text-green-700 px-1">Acknowledged at {formatTime(ackState.confirmedAt)}.</p>}
          {muteState.confirmedAt && <p className="text-sm text-green-700 px-1">Buzzer silenced, confirmed by the board at {formatTime(muteState.confirmedAt)}.</p>}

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
