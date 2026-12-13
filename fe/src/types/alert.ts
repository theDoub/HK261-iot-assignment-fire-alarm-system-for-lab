/**
 * types/alert.ts — Alert domain types (Level 1 / 2 / 3 multi-tier system).
 * Mirrors be AlertResponse / AlertHistoryResponse; device name and location are
 * joined in by alertService so screens keep rendering one flat object.
 */

/** Maps to backend level: LOW=Level 1, MEDIUM=Level 2, HIGH=Level 3 */
export type AlertSeverity = 'LOW' | 'MEDIUM' | 'HIGH';

/** be AlertStatus — ACTIVE | RESOLVED | DISMISSED | SUPPRESSED */
export type AlertStatus = 'ACTIVE' | 'RESOLVED' | 'DISMISSED' | 'SUPPRESSED';

export interface Alert {
  id: string;
  deviceId: string;
  deviceName: string;
  deviceLocation: string;
  severity: AlertSeverity;
  status: AlertStatus;
  title?: string;
  message?: string | null;
  risk?: number | null;
  /** Sensor readings snapshot referenced by the alert (be infoId) */
  sensorData: {
    smokeLevel?: number;
    temperature?: number;
    co2Level?: number;
  };
  triggeredAt: string;
  resolvedAt?: string | null;
}

/** One AlertHistory row — status transition audit entry */
export interface AlertHistoryEntry {
  id: string;
  alertId: string;
  deviceId: string;
  deviceName: string;
  severity: AlertSeverity;
  eventType: string;
  sensorData: Alert['sensorData'];
  createdAt: string;
}
