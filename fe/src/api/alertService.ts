/**
 * api/alertService.ts
 * Interfaces with AlertController + AlertSuppressionController.
 * Alerts are scoped per device on the backend, so the list merges each device.
 * Resolving an alert = PATCH /alerts/{id}/status RESOLVED (there is no separate
 * acknowledgement state in be/). Muting a device
 * for a bounded time = create an AlertSuppression (see suppressionService).
 */
import client from './client';
import { ALERTS, DEVICES } from './endpoints';
import type { Alert, AlertHistoryEntry, AlertSeverity, AlertStatus } from '@/types/alert';
import type { Device } from '@/types/device';

export type AlertsFilter = {
  severity?: AlertSeverity;
  deviceId?: string;
};

/** be AlertResponse — flat server shape before the device join. */
type AlertResponse = {
  id: string;
  deviceId: string;
  infoId: string;
  level: AlertSeverity;
  title: string;
  message: string | null;
  status: AlertStatus;
  risk: number | null;
  createdAt: string;
  resolvedAt: string | null;
};

// Sorting newest-first is used by both branches and must stay identical.
const newestFirst = (a: Alert, b: Alert) =>
  new Date(b.triggeredAt).getTime() - new Date(a.triggeredAt).getTime();

function toAlert(a: AlertResponse, device?: Pick<Device, 'name' | 'location'>): Alert {
  return {
    id: a.id,
    deviceId: a.deviceId,
    deviceName: device?.name ?? 'Unknown node',
    deviceLocation: device?.location ?? 'Unknown location',
    severity: a.level,
    status: a.status,
    title: a.title,
    message: a.message,
    risk: a.risk,
    sensorData: {},
    triggeredAt: a.createdAt,
    resolvedAt: a.resolvedAt,
  };
}

export const alertService = {
  async getAlerts(filter?: AlertsFilter): Promise<Alert[]> {
    if (filter?.deviceId) {
      const [{ data: device }, { data }] = await Promise.all([
        client.get<Pick<Device, 'name' | 'location'>>(DEVICES.DETAIL(filter.deviceId)),
        client.get<AlertResponse[]>(ALERTS.BY_DEVICE(filter.deviceId)),
      ]);
      const alerts = filter.severity ? data.filter((a) => a.level === filter.severity) : data;
      return alerts.map((a) => toAlert(a, device)).sort(newestFirst);
    }

    // Raw list: the mute probe in deviceService is irrelevant here and would double the poll cost.
    const { data: devices } = await client.get<Array<Pick<Device, 'id' | 'name' | 'location'>>>(DEVICES.LIST);
    const perDevice = await Promise.all(
      devices.map(async (device) => {
        try {
          const { data } = await client.get<AlertResponse[]>(ALERTS.BY_DEVICE(device.id));
          return data.map((a) => toAlert(a, device));
        } catch {
          return [] as Alert[];
        }
      }),
    );
    let merged = perDevice.flat();
    if (filter?.severity) merged = merged.filter((a) => a.severity === filter.severity);
    return merged.sort(newestFirst);
  },

  async getAlert(id: string): Promise<Alert> {
    const { data } = await client.get<AlertResponse>(ALERTS.DETAIL(id));
    const { data: device } = await client
      .get<Pick<Device, 'name' | 'location'>>(DEVICES.DETAIL(data.deviceId))
      .catch(() => ({ data: undefined }));
    return toAlert(data, device);
  },

  /** Move the alert to a new status (resolves the fire even while the sensor is hot). */
  async updateAlertStatus(
    id: string,
    status: Exclude<AlertStatus, 'ACTIVE'>,
    note?: string,
  ): Promise<Alert> {
    const { data } = await client.patch<AlertResponse>(ALERTS.UPDATE_STATUS(id), { status, note });
    return toAlert(data);
  },

  /** Status-change audit trail (created / resolved / suppressed) for one alert. */
  async getAlertHistories(alertId: string): Promise<AlertHistoryEntry[]> {
    const [alert, { data }] = await Promise.all([
      this.getAlert(alertId),
      client.get<
        Array<{ id: string; alertId: string; oldStatus: string; newStatus: string; note: string; createdAt: string }>
      >(ALERTS.HISTORIES(alertId)),
    ]);
    return data.map((h) => ({
      id: h.id,
      alertId: h.alertId,
      deviceId: alert.deviceId,
      deviceName: alert.deviceName,
      severity: alert.severity,
      eventType: h.note ? `${h.newStatus} — ${h.note}` : h.newStatus,
      sensorData: alert.sensorData,
      createdAt: h.createdAt,
    }));
  },
};

export type { AlertSeverity };
