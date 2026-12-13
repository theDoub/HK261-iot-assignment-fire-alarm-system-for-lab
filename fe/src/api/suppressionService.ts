/**
 * api/suppressionService.ts
 * Interfaces with AlertSuppressionController (/api/devices/:id/suppressions).
 * A suppression is the device-specific timed mute that replaces "Cooking Mode".
 */
import client from './client';
import { SUPPRESSIONS } from './endpoints';
import { parseServerTime } from './deviceService';
import type { CreateSuppressionPayload, Suppression } from '@/types/suppression';

export const suppressionService = {
  async getSuppressions(deviceId: string, isActive?: boolean): Promise<Suppression[]> {
    const { data } = await client.get<Suppression[]>(SUPPRESSIONS.BY_DEVICE(deviceId), {
      params: isActive === undefined ? undefined : { isActive },
    });
    return data;
  },

  /** Create a mute window [startTime, endTime]. ISO-8601 strings are accepted by be. */
  async createSuppression(deviceId: string, payload: CreateSuppressionPayload): Promise<Suppression> {
    const { data } = await client.post<Suppression>(SUPPRESSIONS.CREATE(deviceId), payload);
    return data;
  },

  /** End a mute immediately and resolve the alerts it suppressed. */
  async deactivateSuppression(suppressionId: string): Promise<Suppression> {
    const { data } = await client.patch<Suppression>(SUPPRESSIONS.DEACTIVATE(suppressionId));
    return data;
  },

  /** Current mute for a device, if any (endTime in the future). */
  async getActiveSuppression(deviceId: string, now = Date.now()): Promise<Suppression | null> {
    const suppressions = await this.getSuppressions(deviceId, true);
    return suppressions.find((s) => (parseServerTime(s.endTime) ?? 0) > now) ?? null;
  },
};
