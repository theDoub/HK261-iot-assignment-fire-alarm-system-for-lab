/**
 * api/endpoints.ts
 * Single source of truth for every Spring Boot route (be/src/.../controller).
 * The server maps all controllers under the /api context path (already in BASE_URL).
 */

// ── AuthController  /auth ──────────────────────────────────────────────────
export const AUTH = {
  LOGIN: '/auth/login',
  REGISTER: '/auth/register',
  ME: '/auth/me',
} as const;

// ── DeviceController  /devices ────────────────────────────────────────────
export const DEVICES = {
  LIST: '/devices',
  DETAIL: (id: string) => `/devices/${id}`,
  CREATE: '/devices',
  UPDATE: (id: string) => `/devices/${id}`,
  /** Remote power toggle — PATCH /devices/:id/toggle { isEnabled } */
  TOGGLE: (id: string) => `/devices/${id}/toggle`,
  STATUS: (id: string) => `/devices/${id}/status`,
  DELETE: (id: string) => `/devices/${id}`,
} as const;

// ── LabController  /lab (Local IoT Gateway Bridge) ─────────────────────────
export const LAB = {
  LIVE: '/lab/live',
  MUTE: '/lab/mute',
} as const;

// ── AlertController  /devices/:id/alerts + /alerts/:id ────────────────────
export const ALERTS = {
  BY_DEVICE: (deviceId: string) => `/devices/${deviceId}/alerts`,
  DETAIL: (id: string) => `/alerts/${id}`,
  /** Documented suppression/mute path: PATCH status DISABLED */
  UPDATE_STATUS: (id: string) => `/alerts/${id}/status`,
  /** Status-change audit trail for one alert */
  HISTORIES: (id: string) => `/alerts/${id}/histories`,
} as const;

// ── AlertSuppressionController  /devices/:id/suppressions ─────────────────
export const SUPPRESSIONS = {
  BY_DEVICE: (deviceId: string) => `/devices/${deviceId}/suppressions`,
  /** Device-specific timed mute — POST { startTime, endTime } */
  CREATE: (deviceId: string) => `/devices/${deviceId}/suppressions`,
  DEACTIVATE: (suppressionId: string) => `/suppressions/${suppressionId}/deactivate`,
} as const;

// ── InfoController  /devices/:id/infos ────────────────────────────────────
export const INFOS = {
  LATEST: (deviceId: string) => `/devices/${deviceId}/infos/latest`,
} as const;
