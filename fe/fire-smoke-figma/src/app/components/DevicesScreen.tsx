import { Link } from 'react-router';
import { ArrowLeft, Wifi, WifiOff, MapPin, Radio, ChevronRight } from 'lucide-react';
import { formatAge, useSession } from '../session';

const roleLabel = { sensor: 'Temperature, humidity & smoke (Tasmota)', actuator: 'Buzzer & LED ring (YoloUNO)' } as const;


export default function DevicesScreen() {
  const { devices, connectionError } = useSession();

  return (
    <div className="min-h-screen bg-gray-50">
      <div className="bg-white border-b border-gray-200 px-6 py-4 sticky top-0 z-10">
        <div className="flex items-center gap-4">
          <Link to="/" className="w-10 h-10 flex items-center justify-center hover:bg-gray-100 active:bg-gray-200 rounded-full transition">
            <ArrowLeft className="w-5 h-5 text-gray-700" />
          </Link>
          <h1 className="text-xl font-bold text-gray-900">Devices</h1>
        </div>
      </div>

      <div className="px-6 py-4">
        <div className="grid grid-cols-2 gap-3 mb-6">
          <div className="bg-white rounded-xl p-4 shadow-sm text-center">
            <p className="text-2xl font-bold text-gray-900">{devices.filter(d => d.online).length}</p>
            <p className="text-sm text-gray-500">Online</p>
          </div>
          <div className="bg-white rounded-xl p-4 shadow-sm text-center">
            <p className="text-2xl font-bold text-gray-900">{devices.length}</p>
            <p className="text-sm text-gray-500">Total Devices</p>
          </div>
        </div>

        <div className="space-y-3">
          {devices.length === 0 && (
            <div className="text-center py-12">
              <p className="text-gray-500">{connectionError ? 'Gateway unreachable' : 'Waiting for the gateway…'}</p>
              {connectionError && <p className="text-sm text-red-600 mt-2">{connectionError}</p>}
            </div>
          )}
          {devices.map((device) => (
            <Link
              key={device.id}
              to={`/devices/${device.id}`}
              className="block bg-white rounded-xl p-5 shadow-sm hover:shadow-md active:shadow-lg transition"
            >
              <div className="flex items-start justify-between mb-3">
                <div className="flex-1">
                  <h3 className="font-bold text-gray-900 mb-1">{device.name}</h3>
                  <div className="flex items-center gap-1.5 text-sm text-gray-500 mb-2">
                    <MapPin className="w-4 h-4" />
                    <span>{roleLabel[device.role]}</span>
                  </div>
                  <div className="flex items-center gap-2">
                    {device.readiness === 'fresh' ? (
                      <span className="flex items-center gap-1.5 text-xs font-medium px-2.5 py-1 bg-green-100 text-green-700 rounded-full">
                        <Wifi className="w-3.5 h-3.5" /> Online
                      </span>
                    ) : (
                      <span className={`flex items-center gap-1.5 text-xs font-medium px-2.5 py-1 rounded-full ${
                        device.readiness === 'stale' ? 'bg-orange-100 text-orange-700' : 'bg-gray-100 text-gray-700'
                      }`}>
                        <WifiOff className="w-3.5 h-3.5" /> {device.readiness === 'stale' ? 'Stale' : 'Offline'}
                      </span>
                    )}
                  </div>
                </div>
              </div>
              <p className="text-xs text-gray-500 tabular-nums">IP: {device.ip ?? '—'}</p>
              <p className="text-xs text-gray-400">Last seen: {formatAge(device.lastSeenAgoSec)}</p>
            </Link>
          ))}
        </div>

        <Link to="/pairing" className="mt-4 flex items-center gap-3 bg-white rounded-xl p-4 shadow-sm hover:shadow-md active:shadow-lg transition">
          <div className="w-10 h-10 bg-red-100 rounded-full flex items-center justify-center shrink-0">
            <Radio className="w-5 h-5 text-red-600" />
          </div>
          <div className="flex-1 min-w-0">
            <h3 className="font-bold text-gray-900">ESP-NOW pairing</h3>
            <p className="text-sm text-gray-500">Station hellos, approve/rotate, confirm activation</p>
          </div>
          <ChevronRight className="w-5 h-5 text-gray-400 shrink-0" />
        </Link>
      </div>
    </div>
  );
}
