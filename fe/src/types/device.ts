/**
 * types/device.ts — ESP32 Device domain types (mirrors be DeviceResponse).
 * `isMuted`/`muteUntil` are not stored on the device row: they are derived from
 * the device's active AlertSuppression and attached by deviceService.
 */

export type DeviceStatus = 'ONLINE' | 'OFFLINE';

export interface Device {
  id: string;
  name: string;
  location: string | null;
  /** be DeviceResponse.serialNum (used as the node MAC address) */
  serialNum: string | null;
  status: DeviceStatus;
  isEnable: boolean;
  lastSeen: string | null;
  createdAt: string;
  updatedAt: string | null;
  /** True while an active, unexpired AlertSuppression covers this device */
  isMuted: boolean;
  /** ISO-8601 end of the active suppression */
  muteUntil?: string;
}

export interface CreateDevicePayload {
  name: string;
  location?: string;
  serialNum?: string;
}

export interface UpdateDevicePayload {
  name?: string;
  location?: string;
}
