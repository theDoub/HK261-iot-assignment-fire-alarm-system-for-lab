import { BrowserRouter, Routes, Route, Navigate } from 'react-router';
import { GatewaySession } from './session';
import HomeScreen from './components/HomeScreen';
import AlertsScreen from './components/AlertsScreen';
import AlertDetailScreen from './components/AlertDetailScreen';
import DevicesScreen from './components/DevicesScreen';
import DeviceDetailScreen from './components/DeviceDetailScreen';
import HistoryScreen from './components/HistoryScreen';
import ProfileScreen from './components/ProfileScreen';
import PairingScreen from './components/PairingScreen';
import BottomNav from './components/BottomNav';

// The local LAN UI has no auth of its own: gateway.py's token (if configured) is set in Settings.
export default function App() {
  return (
    <GatewaySession>
      <BrowserRouter>
        <div className="min-h-screen bg-gray-50">
          <div className="pb-20 max-w-md mx-auto">
            <Routes>
              <Route path="/" element={<HomeScreen />} />
              <Route path="/alerts" element={<AlertsScreen />} />
              <Route path="/alerts/:id" element={<AlertDetailScreen />} />
              <Route path="/devices" element={<DevicesScreen />} />
              <Route path="/devices/:id" element={<DeviceDetailScreen />} />
              <Route path="/history" element={<HistoryScreen />} />
              <Route path="/profile" element={<ProfileScreen />} />
              <Route path="/pairing" element={<PairingScreen />} />
              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
            <BottomNav />
          </div>
        </div>
      </BrowserRouter>
    </GatewaySession>
  );
}
