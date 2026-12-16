// Live client for gateway/api.py (T10). Node 1 = Tasmota sensors, Node 2 = YoloUNO actuator.

export interface Node1 {
  online: boolean;
  ip?: string | null;
  temperature: number | null;
  humidity: number | null;
  smoke: number | null; // mV
  smokeFault: 'warming' | 'invalid' | 'saturated' | null;
  sensorFault: boolean;
  lastSeenAgoSec: number | null;
}

export interface Node2 {
  online: boolean;
  ip?: string | null;
  buzzerStatus: boolean;
  ledStatus: boolean;
  fireStatus: 'NORMAL' | 'FIRE_ALARM' | 'LOCAL_ALARM' | 'UNKNOWN' | string;
  muted: boolean;
  gatewayOnline: boolean;
  cloudDetectionReady?: boolean | null;
  lastSeenAgoSec: number | null;
}

export interface GatewaySnapshot {
  coreiotConnected: boolean;
  acknowledged: boolean;
  ackAgoSec: number | null;
  node1: Node1;
  node2: Node2;
}

export interface GatewayDeviceInfo {
  name: string;
  role: 'sensor' | 'actuator';
  online: boolean;
  ip?: string | null;
  lastSeenAgoSec: number | null;
}

export interface CommandResult {
  queued: boolean;
  cmdId: string;
  method: string;
  params: unknown;
}

export const NODE1_ID = 'sensor';
export const NODE2_ID = 'actuator';

// Device readiness follows snapshot arrival. The gateway expires each channel separately.
export const STALE_AFTER_SEC: Record<string, number> = { [NODE1_ID]: 15, [NODE2_ID]: 15 };

const ORIGIN_KEY = 'gateway.origin';
const TOKEN_KEY = 'gateway.token';

export function gatewayOrigin(): string {
  return localStorage.getItem(ORIGIN_KEY) || import.meta.env.VITE_GATEWAY_ORIGIN || 'http://127.0.0.1:8000';
}

export function setGatewayOrigin(origin: string): void {
  localStorage.setItem(ORIGIN_KEY, origin.trim().replace(/\/+$/, ''));
}

// Token comes only from the settings field; VITE_* values are inlined into the bundle at build time.
export function gatewayToken(): string {
  return localStorage.getItem(TOKEN_KEY) || '';
}

export function setGatewayToken(token: string): void {
  localStorage.setItem(TOKEN_KEY, token);
}

export class GatewayError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function call<T>(path: string, method: 'GET' | 'POST', timeoutMs: number, body?: unknown): Promise<T> {
  const token = gatewayToken();
  try {
    const response = await fetch(`${gatewayOrigin()}${path}`, {
      method,
      headers: { 'Content-Type': 'application/json', ...(token ? { 'X-Gateway-Token': token } : {}) },
      body: method === 'POST' ? JSON.stringify(body ?? {}) : undefined,
      signal: AbortSignal.timeout(timeoutMs),
    });
    if (!response.ok) {
      let detail = '';
      try {
        const payload = await response.json() as { detail?: unknown };
        if (typeof payload?.detail === 'string') detail = payload.detail;
      } catch {
        // Non-JSON error body: fall back to the status message.
      }
      throw new GatewayError(detail || `Gateway ${path} failed (HTTP ${response.status})`, response.status);
    }
    return await response.json() as T;
  } catch (error) {
    if (error instanceof GatewayError) throw error;
    if (error instanceof DOMException && error.name === 'TimeoutError') {
      throw new GatewayError(`Gateway ${path} timed out`, 0);
    }
    throw new GatewayError(`Cannot reach the gateway at ${gatewayOrigin()}`, 0);
  }
}

export function fetchState(): Promise<GatewaySnapshot> {
  return call<GatewaySnapshot>('/api/state', 'GET', 5000);
}

export function fetchDevices(): Promise<GatewayDeviceInfo[]> {
  return call<GatewayDeviceInfo[]>('/api/devices', 'GET', 5000);
}

export function acknowledge(): Promise<{ acknowledged: boolean; ackAgoSec: number | null }> {
  return call('/api/ack', 'POST', 5000);
}

export function muteBuzzer(): Promise<CommandResult> {
  return call('/api/mute', 'POST', 10000);
}

export function unmuteBuzzer(): Promise<CommandResult> {
  return call('/api/unmute', 'POST', 10000);
}

export function dismissAlarm(): Promise<CommandResult> {
  return call('/api/dismiss', 'POST', 10000);
}

export type PairingStation = 'node1' | 'node2';
export type PairingAction = 'approve' | 'rotate' | 'confirm';

export interface PairingHello {
  mac: string;
  generation: number;
  ageSec: number;
  fresh: boolean;
}

export interface PairingApproved {
  macs: Record<PairingStation, string>;
  states: Record<PairingStation, string>;
  generation: number;
  channel: number;
  confirmed: boolean;
}

export interface PairingSnapshot {
  seen: Partial<Record<PairingStation, PairingHello>>;
  approved: PairingApproved | null;
  revision: string;
}

export interface PairingRequest {
  revision: string;
  verified: true;
  channel?: number;
}

export function fetchPairing(): Promise<PairingSnapshot> {
  return call<PairingSnapshot>('/api/pairing', 'GET', 5000);
}

export function postPairing(action: PairingAction, body: PairingRequest): Promise<PairingSnapshot> {
  return call<PairingSnapshot>(`/api/pairing/${action}`, 'POST', 10000, body);
}
