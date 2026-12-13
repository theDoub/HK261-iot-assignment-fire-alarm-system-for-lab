# 🔥 Smart Fire Alarm — Mobile App

> React Native · TypeScript · Expo SDK 54 · React Navigation v6 · Zustand · Axios

---

## Table of Contents

1. [Prerequisites](#prerequisites)
2. [Installation](#installation)
3. [Configuration](#configuration)
4. [Running the App](#running-the-app)
5. [Project Structure](#project-structure)
6. [Team Collaboration Rules](#team-collaboration-rules)

---

## Prerequisites

| Tool | Version | Link |
| :--- | :--- | :--- |
| Node.js | ≥ 16.0.0 | https://nodejs.org |
| npm | ≥ 8.0.0 | bundled with Node |
| Expo Go (Android/iOS) | **SDK 54 (Latest)** | Play / App Store |

### Install Expo Go (SDK 54)

The project has been upgraded to **Expo SDK 54**. You can install the standard, latest version of **Expo Go** directly from the official app stores:

* **Android**: [Google Play Store](https://play.google.com/store/apps/details?id=host.exp.exponent)
* **iOS**: [Apple App Store](https://apps.apple.com/app/expo-go/id984029728)

---

## Installation

```bash
# 1. Clone the repository (skip if already cloned)
git clone <repo-url>

# 2. Go to the frontend directory
cd "fire-alarm/fe"

# 3. Install dependencies (requires --legacy-peer-deps due to modern peer resolutions)
npm install --legacy-peer-deps
```

---

## Configuration

### Backend API URL

The app resolves the Spring Boot server (port `8080`, context path `/api`) automatically:

1. `EXPO_PUBLIC_API_URL`, when set — use this for a backend on another machine or behind a tunnel:
   ```bash
   EXPO_PUBLIC_API_URL=http://192.168.1.20:8080/api npx expo start --clear
   ```
2. Otherwise the LAN host serving the Metro bundle (the PC running `expo start`), e.g. `http://192.168.1.20:8080/api`.
3. Fallback: `http://10.0.2.2:8080/api` on the Android emulator, `http://localhost:8080/api` elsewhere.

> Start Spring Boot with `SERVER_SERVLET_CONTEXT_PATH=/api` (the default) and allow port 8080 through the firewall.

Every screen now talks to the real backend — there is no mock login, mock device list or mock alert feed:

| Flow | Endpoint |
| :--- | :--- |
| Sign in / sign up / session restore | `POST /auth/login`, `POST /auth/register`, `GET /auth/me` |
| Device list & detail | `GET /devices`, `GET /devices/{id}`, `GET /devices/{id}/infos/latest` |
| Remote power | `PATCH /devices/{id}/toggle` |
| Alerts (live, per device) | `GET /devices/{id}/alerts`, `GET /alerts/{id}` |
| Resolve an incident | `PATCH /alerts/{id}/status` (`RESOLVED`; be has no acknowledgement state) |
| Device-specific timed mute | `POST /devices/{id}/suppressions`, `PATCH /suppressions/{id}/deactivate` |
| Alert audit trail | `GET /alerts/{id}/histories` |

The alerts list polls every 2 s while the screen is visible and the app is in the foreground, one request at a time.

> Password reset is not implemented on the backend; the Forgot Password screen reports that instead of pretending to send a code.

---

## Running the App

### Step 1 — Start the Expo server

```bash
npx expo start --clear
```

### Step 2 — Connect your phone

Make sure your phone and PC are on the **same Wi-Fi network**, then open **Expo Go (SDK 54)** and:

- **Scan the QR code** shown in the terminal, or
- Tap **"Enter URL manually"** and type `exp://<YOUR_PC_IP>:8081`

### Step 3 — If QR scan doesn't connect

Try tunnel mode — it bypasses all network and firewall issues:

```bash
npx expo start --tunnel
```

Then scan the new QR code it generates.

---

## Troubleshooting

<details>
<summary><b>"Project is incompatible with this version of Expo Go"</b></summary>

Make sure your Expo Go app is updated to the latest version supporting **SDK 54** from the Google Play Store or Apple App Store.
</details>

<details>
<summary><b>App keeps reloading / crash loop</b></summary>

Clear Metro cache and restart:
```bash
npx expo start --clear
```
</details>

<details>
<summary><b>"No apps connected" when pressing r</b></summary>

Your phone has disconnected. Re-scan the QR code or re-enter the URL in Expo Go.
</details>

<details>
<summary><b>Cannot connect to backend (Network Error)</b></summary>

1. Confirm Spring Boot is running on your PC.
2. Run `ipconfig` and use your **IPv4 Address** (not `localhost`) in `client.ts`.
3. Allow port 8080 through Windows Firewall:
```powershell
New-NetFirewallRule -DisplayName "Spring Boot 8080" -Direction Inbound -Protocol TCP -LocalPort 8080 -Action Allow
```
</details>


---

## Project Structure

```
fe/
├── App.tsx                  ← Root entry point (providers + navigator)
├── app.json                 ← Expo configuration
├── babel.config.js          ← Babel + module-resolver (@/* alias)
├── tsconfig.json            ← TypeScript config (strict, @/* paths)
├── package.json
└── src/
    ├── api/                 ← HTTP layer — one file per Spring Boot controller
    │   ├── client.ts           Axios instance + JWT interceptor
    │   ├── endpoints.ts        All backend route constants
    │   ├── authService.ts      POST /api/auth/login, /register, /logout
    │   ├── deviceService.ts    GET/POST/PUT/DELETE /api/devices
    │   ├── alertService.ts     GET /devices/{id}/alerts, PATCH /alerts/{id}/status
    │   └── suppressionService.ts   device-specific timed mute (AlertSuppression)
    │
    ├── types/               ← TypeScript interfaces (no runtime code)
    │   ├── auth.ts
    │   ├── device.ts
    │   ├── alert.ts
    │   ├── suppression.ts
    │   └── navigation.ts
    │
    ├── contexts/            ← Global state
    │   ├── AuthContext.tsx     Session, login, logout
    │   └── AlertContext.tsx    Live alerts, Level 3 danger modal trigger
    │
    ├── hooks/               ← Data-fetching hooks
    │   ├── useAlerts.ts
    │   ├── useDevices.ts
    │   └── useAlertHistory.ts
    │
    ├── navigation/          ← React Navigation setup
    │   ├── RootNavigator.tsx   Auth ↔ App switch
    │   ├── AuthStack.tsx       Login screen
    │   └── AppStack.tsx        Bottom tabs: Home | Devices | Alerts | Profile
    │
    ├── screens/             ← One folder per UI mockup
    │   ├── Login/
    │   ├── Home/
    │   ├── Devices/
    │   ├── DeviceInfo/         Device detail + timed alert mute
    │   ├── Alerts/             4-tab severity view (All / Low / Medium / High)
    │   ├── AlertInfo/          Full-screen Level 3 danger modal
    │   ├── AlertHistory/       Paginated audit log
    │   └── Profile/
    │
    ├── components/common/   ← Reusable UI widgets
    │   ├── AlertBadge.tsx
    │   ├── DeviceStatusChip.tsx
    │   ├── LoadingSpinner.tsx
    │   └── ErrorBoundary.tsx
    │
    ├── services/            ← Platform services
    │   ├── fcmService.ts       Firebase push (stubbed — needs dev build)
    │   └── mqttService.ts      MQTT sensor stream (stubbed)
    │
    ├── store/               ← Zustand global stores
    │   └── alertStore.ts       Active alerts + tab badge count
    │
    └── utils/               ← Pure helper functions
        ├── alertHelpers.ts
        └── dateHelpers.ts
```

---

## Team Collaboration Rules

### Folder Ownership

| Directory | FE1 (Viet) | FE2 (Phat) |
| :--- | :---: | :---: |
| `src/api/` | ✅ Owner | 🔴 Read only |
| `src/contexts/` | ✅ Owner | 🔴 Read only |
| `src/hooks/` | ✅ Owner | 🔴 Read only |
| `src/services/` | ✅ Owner | 🔴 Read only |
| `src/store/` | ✅ Owner | 🔴 Read only |
| `src/navigation/` | ✅ Owner | 🟡 Joint collab |
| `src/types/` | ✅ Owner | 🟢 Can edit |
| `src/components/common/` | 👁 Reviewer | ✅ Full access |
| `src/screens/` | 👁 Reviewer | ✅ Full access |

### Git Workflow

```bash
# Always pull before starting
git pull origin main

# Work on your own branch
git checkout -b fe/<your-name>/<feature>

# Push and open a Pull Request — never push directly to main
git push origin fe/<your-name>/<feature>
```

### FE2 Rule — Consume hooks, don't modify them

```ts
// ✅ Correct
const { devices, muteDevice, unmuteDevice } = useDevices();

// ❌ Wrong — do not reach into hooks or api/ internals
import { deviceService } from '@/api/deviceService';
```