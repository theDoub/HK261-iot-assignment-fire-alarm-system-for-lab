// Live client for gateway/api.py (T10). Node 1 = Tasmota temperature sensor, Node 2 = YoloUNO smoke/actuator.

export interface Node1 {
  online: boolean;
  temperature: number | null;
  humidity: number | null;
  sensorFault: boolean;
  lastSeenAgoSec: number | null;
}

export interface Node2 {
  online: boolean;
  smoke: number | null; // mV; null when the board reports an invalid ADC sample
  rawSmoke: number | null;
  buzzerStatus: boolean;
  ledStatus: boolean;
  fireStatus: 'NORMAL' | 'FIRE_ALARM' | 'LOCAL_ALARM' | 'UNKNOWN' | string;
  muted: boolean;
  gatewayOnline: boolean;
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
  lastSeenAgoSec: number | null;
}

export interface MuteResult {
  queued: boolean;
  cmdId: string;
  method: string;
  params: unknown;
}

export const NODE1_ID = 'sensor';
export const NODE2_ID = 'actuator';

// Both boards are stale after GATEWAY's windows: Node 1 temp fault 30 s, Node 2 state 15 s.
export const STALE_AFTER_SEC: Record<string, number> = { [NODE1_ID]: 30, [NODE2_ID]: 15 };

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

async function call<T>(path: string, method: 'GET' | 'POST', timeoutMs: number): Promise<T> {
  const token = gatewayToken();
  try {
    const response = await fetch(`${gatewayOrigin()}${path}`, {
      method,
      headers: { 'Content-Type': 'application/json', ...(token ? { 'X-Gateway-Token': token } : {}) },
      body: method === 'POST' ? '{}' : undefined,
      signal: AbortSignal.timeout(timeoutMs),
    });
    if (!response.ok) throw new GatewayError(`Gateway ${path} failed (HTTP ${response.status})`, response.status);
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

export function muteBuzzer(): Promise<MuteResult> {
  return call('/api/mute', 'POST', 10000);
}
