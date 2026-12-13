/**
 * api/deviceService.ts
 * Interfaces with DeviceController + InfoController (/api/devices).
 * isMuted/muteUntil are derived from /devices/:id/suppressions?isActive=true.
 */
import client from './client';
import { DEVICES, INFOS } from './endpoints';
import type { Device, CreateDevicePayload, UpdateDevicePayload } from '@/types/device';

export type DeviceInfoSnapshot = {
  id: string;
  temperature: number | null;
  smoke: number | null;
  gas: number | null;
  recordedAt: string | null;
};

type DeviceResponse = Omit<Device, 'isMuted' | 'muteUntil'>;

type ActiveSuppression = { endTime: string; isActive: boolean };

/** Server OffsetDateTime values have no zone suffix; UTC is the backend's time zone. */
export function parseServerTime(value?: string | null): number | null {
  if (!value) return null;
  const ms = Date.parse(value);
  return Number.isNaN(ms) ? null : ms;
}

/** The latest suppression whose window still covers `now` (0 when none). */
export function pickActiveMute(suppressions: ActiveSuppression[], now = Date.now()): number {
  return suppressions.reduce((latest, s) => {
    const end = parseServerTime(s.endTime);
    return s.isActive && end !== null && end > now ? Math.max(latest, end) : latest;
  }, 0);
}

async function withMuteState(device: DeviceResponse): Promise<Device> {
  try {
    const { data } = await client.get<ActiveSuppression[]>(`/devices/${device.id}/suppressions`, {
      params: { isActive: true },
    });
    const muteUntilMs = pickActiveMute(data);
    return muteUntilMs
      ? { ...device, isMuted: true, muteUntil: new Date(muteUntilMs).toISOString() }
      : { ...device, isMuted: false };
  } catch {
    // Device is still usable when the suppression probe fails; don't blank the list.
    return { ...device, isMuted: false };
  }
}

export const deviceService = {
  async getDevices(): Promise<Device[]> {
    const { data } = await client.get<DeviceResponse[]>(DEVICES.LIST);
    return Promise.all(data.map(withMuteState));
  },

  async getDevice(id: string): Promise<Device> {
    const { data } = await client.get<DeviceResponse>(DEVICES.DETAIL(id));
    return withMuteState(data);
  },

  async createDevice(payload: CreateDevicePayload): Promise<Device> {
    const { data } = await client.post<DeviceResponse>(DEVICES.CREATE, payload);
    return { ...data, isMuted: false };
  },

  async updateDevice(id: string, payload: UpdateDevicePayload): Promise<Device> {
    const { data } = await client.put<DeviceResponse>(DEVICES.UPDATE(id), payload);
    return withMuteState(data);
  },

  /** Remote power switch — PATCH /devices/:id/toggle */
  async toggleDevice(id: string, isEnabled: boolean): Promise<Device> {
    const { data } = await client.patch<DeviceResponse>(DEVICES.TOGGLE(id), { isEnabled });
    return withMuteState(data);
  },

  async deleteDevice(id: string): Promise<void> {
    await client.delete(DEVICES.DELETE(id));
  },

  /** Latest sensor row for the detail screen; null when the node never reported. */
  async getLatestInfo(id: string): Promise<DeviceInfoSnapshot | null> {
    try {
      const { data } = await client.get(INFOS.LATEST(id));
      return data ?? null;
    } catch {
      return null;
    }
  },
};
