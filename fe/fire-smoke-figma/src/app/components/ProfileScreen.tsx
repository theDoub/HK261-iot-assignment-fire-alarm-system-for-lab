import { useState } from 'react';
import { Link } from 'react-router';
import { ArrowLeft, Server, KeyRound, Plug, Save, CheckCircle2, XCircle, Radio, ChevronRight } from 'lucide-react';
import { gatewayOrigin, gatewayToken, setGatewayOrigin, setGatewayToken } from '../api';
import { useSession } from '../session';

export default function ProfileScreen() {
  const { snapshot, connectionError, observedAt, devices } = useSession();
  const [origin, setOrigin] = useState(gatewayOrigin());
  const [token, setToken] = useState(gatewayToken());
  const [saved, setSaved] = useState(false);

  const handleSave = (e: React.FormEvent) => {
    e.preventDefault();
    setGatewayOrigin(origin);
    setGatewayToken(token);
    setSaved(true);
    setTimeout(() => setSaved(false), 2000);
  };

  return (
    <div className="min-h-screen bg-gray-50">
      <div className="bg-gradient-to-br from-gray-800 to-gray-900 text-white px-6 pt-12 pb-8 rounded-b-3xl">
        <Link to="/" className="inline-flex items-center justify-center w-10 h-10 bg-white/20 hover:bg-white/30 active:bg-white/40 rounded-full mb-6 transition">
          <ArrowLeft className="w-5 h-5" />
        </Link>

        <div className="text-center">
          <div className="inline-flex items-center justify-center w-20 h-20 bg-white/20 rounded-full mb-4">
            <Server className="w-12 h-12 text-white" />
          </div>
          <h1 className="text-2xl font-bold mb-1">Local IoT Gateway</h1>
          <p className="text-gray-300 text-sm">
            {connectionError ? 'Unreachable' : snapshot ? 'Connected to gateway.py' : 'Connecting…'}
            {observedAt ? ` · ${new Date(observedAt).toLocaleTimeString()}` : ''}
          </p>
        </div>
      </div>

      <div className="px-6 py-6">
        <div className="bg-white rounded-xl shadow-sm mb-6 overflow-hidden">
          <div className="px-5 pt-5 pb-3 flex items-center gap-2">
            {connectionError ? <XCircle className="w-5 h-5 text-red-500" /> : <CheckCircle2 className="w-5 h-5 text-green-500" />}
            <h2 className="font-bold text-gray-900">Link status</h2>
          </div>
          <div className="divide-y divide-gray-100">
            <div className="px-5 py-4 text-sm">
              <p className="text-gray-500 mb-1">Gateway API</p>
              <p className="font-medium text-gray-900 break-all">{gatewayOrigin()}</p>
              {connectionError && <p className="text-red-600 mt-1">{connectionError}</p>}
            </div>
            <div className="px-5 py-4 text-sm">
              <p className="text-gray-500 mb-1">CoreIOT cloud session</p>
              <p className="font-medium text-gray-900">
                {snapshot ? (snapshot.coreiotConnected ? 'Connected' : 'Disconnected') : 'unknown'}
              </p>
            </div>
            {devices.map(device => (
              <div key={device.id} className="px-5 py-4 text-sm flex justify-between">
                <span className="text-gray-500">{device.name}</span>
                <span className={`font-medium ${
                  device.readiness === 'fresh' ? 'text-green-600' : device.readiness === 'stale' ? 'text-orange-600' : 'text-gray-500'
                }`}>
                  {device.readiness}
                </span>
              </div>
            ))}
          </div>
        </div>

        <form onSubmit={handleSave} className="bg-white rounded-xl shadow-sm mb-6 overflow-hidden">
          <h2 className="font-bold text-gray-900 px-5 pt-5 pb-3">Gateway connection</h2>
          <div className="px-5 pb-5 space-y-4">
            <label className="block">
              <span className="flex items-center gap-2 text-sm text-gray-500 mb-2">
                <Plug className="w-4 h-4" /> API origin
              </span>
              <input
                type="url"
                value={origin}
                onChange={(e) => setOrigin(e.target.value)}
                placeholder="http://127.0.0.1:8000"
                className="w-full px-4 py-3 bg-gray-50 border border-gray-200 rounded-xl focus:outline-none focus:ring-2 focus:ring-red-500 focus:border-transparent transition"
                required
              />
            </label>

            <label className="block">
              <span className="flex items-center gap-2 text-sm text-gray-500 mb-2">
                <KeyRound className="w-4 h-4" /> X-Gateway-Token (optional)
              </span>
              <input
                type="password"
                autoComplete="off"
                value={token}
                onChange={(e) => setToken(e.target.value)}
                placeholder="Leave empty when GATEWAY_API_TOKEN is unset"
                className="w-full px-4 py-3 bg-gray-50 border border-gray-200 rounded-xl focus:outline-none focus:ring-2 focus:ring-red-500 focus:border-transparent transition"
              />
            </label>

            <button
              type="submit"
              className="w-full bg-red-500 hover:bg-red-600 active:bg-red-700 text-white py-3.5 rounded-xl font-medium shadow-lg hover:shadow-xl transition-all transform active:scale-95 flex items-center justify-center gap-2"
            >
              {saved ? <CheckCircle2 className="w-5 h-5" /> : <Save className="w-5 h-5" />}
              {saved ? 'Saved' : 'Save & reconnect'}
            </button>
            <p className="text-xs text-gray-500">
              Stored in this browser's localStorage only. The token is sent as the X-Gateway-Token header; it is never built into the bundle.
            </p>
          </div>
        </form>

        <Link to="/pairing" className="flex items-center gap-3 bg-white rounded-xl shadow-sm p-5 mb-6 hover:shadow-md active:shadow-lg transition">
          <div className="w-10 h-10 bg-red-100 rounded-full flex items-center justify-center shrink-0">
            <Radio className="w-5 h-5 text-red-600" />
          </div>
          <div className="flex-1 min-w-0">
            <h2 className="font-bold text-gray-900">ESP-NOW pairing</h2>
            <p className="text-sm text-gray-500">Review station hellos, approve or rotate the pair, confirm activation</p>
          </div>
          <ChevronRight className="w-5 h-5 text-gray-400 shrink-0" />
        </Link>

        <p className="text-center text-sm text-gray-500 mt-8">
          Fire Alarm Lab · T10 Local Gateway UI
        </p>
      </div>
    </div>
  );
}
