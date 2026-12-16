import { NODE1_ID, NODE2_ID, STALE_AFTER_SEC, type GatewaySnapshot } from './api';

const INCIDENT_PERSIST_MS = 90_000; // keep a cleared incident visible briefly so it stays in history
export const HISTORY_LIMIT = 30;

export type Level = 'high' | 'medium' | 'low';
export type AlertStatus = 'active' | 'acknowledged' | 'resolved';
export type Readiness = 'fresh' | 'stale' | 'offline';

export interface Alert {
  id: string;
  deviceId: string;
  deviceName: string;
  level: Level;
  timestamp: string;
  startedAt: number;
  status: AlertStatus;
}

export interface GatewayDevice {
  id: string;
  name: string;
  role: 'sensor' | 'actuator';
  online: boolean;
  readiness: Readiness;
  ip: string | null;
  lastSeenAgoSec: number | null;
}

export interface ActionState {
  pending: boolean;
  error: string | null;
  // set only after the gateway /api/state confirmed the board reported the expected physical state
  confirmedAt: number | null;
}

export interface Session {
  snapshot: GatewaySnapshot | null;
  connectionError: string | null;
  devices: GatewayDevice[];
  alerts: Alert[];
  muteState: ActionState;
  dismissState: ActionState;
  ackState: ActionState;
  observedAt: number | null;
  ack: () => Promise<void>;
  mute: () => Promise<void>;
  dismiss: () => Promise<void>;
}

export const IDLE_ACTION: ActionState = { pending: false, error: null, confirmedAt: null };

function readiness(online: boolean, ageSec: number | null, staleSec: number): Readiness {
  if (!online || ageSec === null) return 'offline';
  return ageSec > staleSec ? 'stale' : 'fresh';
}

export function detectionStatus(snapshot: GatewaySnapshot | null) {
  const board = snapshot?.node2;
  if (!board || readiness(board.online, board.lastSeenAgoSec, STALE_AFTER_SEC[NODE2_ID]) !== 'fresh') {
    return { gateway: 'Gateway unknown', detection: 'Detection unknown', ready: false };
  }
  const gateway = board.gatewayOnline ? 'Gateway linked' : 'Gateway link down';
  if (board.cloudDetectionReady == null) {
    return { gateway, detection: 'Detection unknown', ready: false };
  }
  const ready = board.gatewayOnline && board.cloudDetectionReady && snapshot.coreiotConnected;
  const detection = ready ? 'Cloud detection ready' : board.cloudDetectionReady ? 'Cloud unavailable' : 'Local fallback mode';
  return { gateway, detection, ready };
}

export function formatSmoke(sensor: GatewaySnapshot['node1'] | undefined): string {
  if (!sensor?.online) return 'Unavailable';
  if (sensor.smoke != null) return `${sensor.smoke} mV`;
  return sensor.smokeFault ?? 'Unavailable';
}

export function formatAge(ageSec: number | null): string {
  if (ageSec === null) return 'never';
  if (ageSec < 1) return 'just now';
  if (ageSec < 60) return `${Math.round(ageSec)}s ago`;
  const minutes = Math.floor(ageSec / 60);
  return minutes < 60 ? `${minutes}m ago` : `${Math.floor(minutes / 60)}h ago`;
}

export function formatTime(epochMs: number): string {
  return new Date(epochMs).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

// An incident is live while Node 2 reports a physical alarm (buzzer, LED or fire status) that the operator
// has not acknowledged yet. An ack that the gateway has forgotten while the alarm continues reappears.
// Stale-but-online output is kept alarmed on purpose: the buzzer may still sound, so never clear on silence alone.
export function physicalAlarm(snapshot: GatewaySnapshot | null): boolean {
  if (!snapshot) return false;
  const { node2 } = snapshot;
  return node2.muted || node2.fireStatus !== 'NORMAL' || node2.buzzerStatus || node2.ledStatus;
}

export function incidentAlarmActive(snapshot: GatewaySnapshot | null): boolean {
  return !!snapshot && !snapshot.acknowledged && physicalAlarm(snapshot) && snapshot.node2.online;
}

// An action is confirmed only by a fresh, online board report that is newer than the command.
// lastSeenAgoSec is a duration, so this is independent of the browser/gateway clock offset.
function freshAfterCommand(snapshot: GatewaySnapshot | null, issuedAt: number, receivedAt: number): boolean {
  if (!snapshot) return false;
  const { node2 } = snapshot;
  if (!node2.online || node2.lastSeenAgoSec === null) return false;
  if (node2.lastSeenAgoSec > STALE_AFTER_SEC[NODE2_ID]) return false;
  return receivedAt - node2.lastSeenAgoSec * 1000 >= issuedAt;
}

export function mutedConfirmed(snapshot: GatewaySnapshot | null, issuedAt: number, receivedAt: number): boolean {
  return freshAfterCommand(snapshot, issuedAt, receivedAt) && !snapshot!.node2.buzzerStatus;
}

export function unmutedConfirmed(snapshot: GatewaySnapshot | null, issuedAt: number, receivedAt: number): boolean {
  return freshAfterCommand(snapshot, issuedAt, receivedAt) && snapshot!.node2.buzzerStatus && !snapshot!.node2.muted;
}

export function dismissConfirmed(snapshot: GatewaySnapshot | null, issuedAt: number, receivedAt: number): boolean {
  return freshAfterCommand(snapshot, issuedAt, receivedAt) && !physicalAlarm(snapshot);
}

export interface DeviceNames {
  sensor?: string;
  actuator?: string;
}

const DEFAULT_NAMES: Required<DeviceNames> = { sensor: 'YoloUNO Sensor', actuator: 'YoloUNO Actuator' };

export function toDevices(snapshot: GatewaySnapshot | null, names: DeviceNames = {}): GatewayDevice[] {
  if (!snapshot) return [];
  return [
    {
      id: NODE1_ID,
      name: names.sensor ?? DEFAULT_NAMES.sensor,
      role: 'sensor',
      online: snapshot.node1.online,
      ip: snapshot.node1.ip ?? null,
      readiness: readiness(snapshot.node1.online, snapshot.node1.lastSeenAgoSec, STALE_AFTER_SEC[NODE1_ID]),
      lastSeenAgoSec: snapshot.node1.lastSeenAgoSec,
    },
    {
      id: NODE2_ID,
      name: names.actuator ?? DEFAULT_NAMES.actuator,
      role: 'actuator',
      online: snapshot.node2.online,
      ip: snapshot.node2.ip ?? null,
      readiness: readiness(snapshot.node2.online, snapshot.node2.lastSeenAgoSec, STALE_AFTER_SEC[NODE2_ID]),
      lastSeenAgoSec: snapshot.node2.lastSeenAgoSec,
    },
  ];
}

export interface Incident {
  startedAt: number;
  acked: boolean;
}

export function deriveAlerts(
  snapshot: GatewaySnapshot | null,
  prior: Alert[],
  incident: Incident | null,
  now: number,
  deviceName = 'YoloUNO Actuator',
): { alerts: Alert[]; incident: Incident | null } {
  if (!snapshot) return { alerts: prior, incident };
  // Keep the incident while the board's outputs are physically on, acknowledged or not.
  if (!physicalAlarm(snapshot) || !snapshot.node2.online) {
    if (!incident) return { alerts: prior.filter(a => a.status !== 'resolved' || now - a.startedAt < INCIDENT_PERSIST_MS), incident };
    // Cleared at the board: keep it briefly as a resolved entry, then drop it from history.
    return {
      alerts: prior
        .map(a => (a.id === `incident-${incident.startedAt}` ? { ...a, status: 'resolved' as const } : a))
        .filter(a => a.status !== 'resolved' || now - a.startedAt < INCIDENT_PERSIST_MS)
        .slice(0, HISTORY_LIMIT),
      incident: null,
    };
  }

  const next: Incident = { startedAt: incident?.startedAt ?? now, acked: snapshot.acknowledged };
  const id = `incident-${next.startedAt}`;
  const entry: Alert = {
    id,
    deviceId: NODE2_ID,
    deviceName,
    level: snapshot.node2.fireStatus === 'NORMAL' ? 'medium' : 'high',
    timestamp: new Date(next.startedAt).toISOString(),
    startedAt: next.startedAt,
    status: next.acked ? 'acknowledged' : 'active',
  };
  return {
    alerts: prior.some(a => a.id === id)
      ? prior.map(a => (a.id === id ? entry : a))
      : [entry, ...prior].slice(0, HISTORY_LIMIT),
    incident: next,
  };
}
