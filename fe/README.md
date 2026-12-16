# Lab Fire Alarm — Mobile App (`fe/`)

Optional React Native (Expo SDK 54, TypeScript, React Navigation v6, Zustand, Axios) mobile client for monitoring devices, viewing live alerts, reviewing alert history, and creating timed device mute suppressions through the Spring Boot backend (`be/`).

---

## Prerequisites

- **Node.js** 18+ and **npm**
- **Expo Go (SDK 54)** installed on Android ([Google Play](https://play.google.com/store/apps/details?id=host.exp.exponent)) or iOS ([App Store](https://apps.apple.com/app/expo-go/id984029728))
- **Spring Boot backend** running (`be/`, default port `8080`, context path `/api`) — see the [root README](../README.md#5-optional-mobile-app--spring-boot-backend)

---

## Installation & Usage

### 1. Install Dependencies

From the repository root:

```bash
cd fe
npm install --legacy-peer-deps
```

### 2. Start Expo

```bash
npx expo start --clear
```

Connect your phone to the same Wi-Fi network as your laptop, open **Expo Go (SDK 54)**, and scan the QR code printed in the terminal (or enter `exp://<YOUR_LAPTOP_IP>:8081` manually).

If LAN connectivity is blocked by a firewall, start in tunnel mode:

```bash
npx expo start --tunnel
```

### 3. Type Check

```bash
npm run ts:check
```

---

## Backend API Configuration

The app resolves the Spring Boot API URL automatically in [src/api/client.ts](src/api/client.ts):

1. **`EXPO_PUBLIC_API_URL`** if set — use this when the backend is on another machine or behind a tunnel:
   ```bash
   EXPO_PUBLIC_API_URL=http://<YOUR_LAPTOP_IP>:8080/api npx expo start --clear
   ```
2. Otherwise, the **LAN host serving the Metro bundle** on port `8080` (`http://<metro-host>:8080/api`).
3. Platform fallback: `http://10.0.2.2:8080/api` on the Android emulator, `http://localhost:8080/api` elsewhere.

Ensure port `8080` is reachable from your phone on the local network and that Spring Boot runs with `SERVER_SERVLET_CONTEXT_PATH=/api` (default).

### Backend Endpoints Used

| Feature | Endpoints |
|---|---|
| Authentication | `POST /auth/login`, `POST /auth/register`, `GET /auth/me` |
| Devices & latest readings | `GET /devices`, `GET /devices/{id}`, `GET /devices/{id}/infos/latest`, `PATCH /devices/{id}/toggle` |
| Live alerts & resolution | `GET /devices/{id}/alerts`, `GET /alerts/{id}`, `PATCH /alerts/{id}/status` |
| Timed device mute | `POST /devices/{id}/suppressions`, `PATCH /suppressions/{id}/deactivate` |
| Alert history | `GET /alerts/{id}/histories` |

Alerts poll every 2 s while the screen is focused and the app is in the foreground. Password reset is not implemented on the backend.

---

## Project Structure

```text
fe/
├── App.tsx                  # Root entry point (providers + navigation)
├── app.json                 # Expo configuration
├── babel.config.js          # Babel + @/* path alias
├── tsconfig.json            # TypeScript configuration
└── src/
    ├── api/                 # Axios client, JWT interceptor, and REST service modules
    ├── components/common/   # Shared UI widgets (badges, chips, spinners, error boundary)
    ├── contexts/            # AuthContext and AlertContext
    ├── hooks/               # Data-fetching hooks (useDevices, useAlerts, useAlertHistory)
    ├── navigation/          # RootNavigator, AuthStack, and AppStack bottom tabs
    ├── screens/             # Login, Home, Devices, DeviceInfo, Alerts, AlertInfo, AlertHistory, Profile
    ├── services/            # Platform service stubs (FCM push, MQTT)
    ├── store/               # Zustand alert store
    ├── types/               # Shared TypeScript interfaces
    └── utils/               # Alert and date formatting helpers
```

---

## Troubleshooting

- **Expo Go version mismatch:** Update Expo Go from the Play Store or App Store to the version supporting **Expo SDK 54**.
- **Network Error connecting to backend:** Confirm the Spring Boot container (`be/`) is running on port `8080`, verify your laptop's LAN IP is reachable from your phone (do not use `localhost` on a physical device), and launch with `EXPO_PUBLIC_API_URL=http://<YOUR_LAPTOP_IP>:8080/api npx expo start --clear`.
- **Stale Metro cache or reload loop:** Restart with `npx expo start --clear`.
