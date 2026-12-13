/**
 * api/endpoints.ts
 * Single source of truth for Spring Boot routes (aligned with Lab Fire Alarm backend).
 */

// ── AuthController  /api/auth ──────────────────────────────────────────────
export const AUTH = {
  LOGIN: '/auth/login',
  REGISTER: '/auth/register',
  LOGOUT: '/auth/logout',
  REFRESH: '/auth/refresh',
  ME: '/auth/me',
} as const;

// ── DeviceController  /api/devices ────────────────────────────────────────
export const DEVICES = {
  LIST: '/devices',
  DETAIL: (id: string) => `/devices/${id}`,
  CREATE: '/devices',
  UPDATE: (id: string) => `/devices/${id}`,
  DELETE: (id: string) => `/devices/${id}`,
  /** Lab Maintenance Mode toggle — PATCH /api/devices/:id/lab-mode */
  TOGGLE_LAB_MODE: (id: string) => `/devices/${id}/lab-mode`,
} as const;

// ── LabController  /api/lab (Local IoT Gateway Bridge) ─────────────────────
export const LAB = {
  LIVE: '/lab/live',
  MUTE: '/lab/mute',
} as const;

// ── AlertController  /api/alerts ──────────────────────────────────────────
export const ALERTS = {
  /** Live / active hazard instances */
  LIVE: '/alerts',
  DETAIL: (id: string) => `/alerts/${id}`,
  /** Acknowledge a single alert — POST /api/alerts/:id/acknowledge */
  ACKNOWLEDGE: (id: string | number) => `/alerts/${id}/acknowledge`,
} as const;

// ── AlertHistoryController  /api/alerts/:alertId/histories ────────────────
export const ALERT_HISTORY = {
  LIST: '/alerts/history',
  BY_ALERT: (alertId: string) => `/alerts/${alertId}/histories`,
  DETAIL: (id: string) => `/alerts/history/${id}`,
} as const;

// ── AlertSuppressionController  /api/devices/:deviceId/suppressions ───────
export const SUPPRESSIONS = {
  LIST_BY_DEVICE: (deviceId: string) => `/devices/${deviceId}/suppressions`,
  CREATE_FOR_DEVICE: (deviceId: string) => `/devices/${deviceId}/suppressions`,
  DEACTIVATE: (id: string) => `/suppressions/${id}/deactivate`,
  // Legacy aliases kept for compatibility
  LIST: '/suppressions',
  CREATE: '/suppressions',
  DETAIL: (id: string) => `/suppressions/${id}`,
  UPDATE: (id: string) => `/suppressions/${id}`,
  DELETE: (id: string) => `/suppressions/${id}`,
} as const;
