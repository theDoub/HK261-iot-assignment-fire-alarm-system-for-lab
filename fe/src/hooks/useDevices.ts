/**
 * hooks/useDevices.ts
 * Device CRUD + timed mute (AlertSuppression) for the ESP32 node list.
 */
import { useState, useEffect, useCallback } from 'react';
import { deviceService } from '@/api/deviceService';
import { suppressionService } from '@/api/suppressionService';
import { getErrorMessage } from '@/api/errors';
import { futureIso } from '@/utils/dateHelpers';
import type { Device, CreateDevicePayload, UpdateDevicePayload } from '@/types/device';
import type { MuteDuration } from '@/types/suppression';

interface UseDevicesResult {
  devices: Device[];
  isLoading: boolean;
  error: string | null;
  refetch: () => void;
  createDevice: (payload: CreateDevicePayload) => Promise<void>;
  updateDevice: (id: string, payload: UpdateDevicePayload) => Promise<void>;
  deleteDevice: (id: string) => Promise<void>;
  /** Mute this device for N minutes (device-specific suppression). */
  muteDevice: (id: string, durationMinutes: MuteDuration) => Promise<void>;
  /** End the active mute on this device now. */
  unmuteDevice: (id: string) => Promise<void>;
}

export function useDevices(): UseDevicesResult {
  const [devices, setDevices] = useState<Device[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const fetch = useCallback(async () => {
    setIsLoading(true);
    setError(null);
    try {
      setDevices(await deviceService.getDevices());
    } catch (e) {
      setError(getErrorMessage(e, 'Failed to load devices'));
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => { fetch(); }, [fetch]);

  const createDevice = async (payload: CreateDevicePayload) => {
    await deviceService.createDevice(payload);
    await fetch();
  };

  const updateDevice = async (id: string, payload: UpdateDevicePayload) => {
    const updated = await deviceService.updateDevice(id, payload);
    setDevices((prev) => prev.map((d) => (d.id === id ? updated : d)));
  };

  const deleteDevice = async (id: string) => {
    await deviceService.deleteDevice(id);
    setDevices((prev) => prev.filter((d) => d.id !== id));
  };

  const muteDevice = async (id: string, durationMinutes: MuteDuration) => {
    await suppressionService.createSuppression(id, {
      startTime: futureIso(0),
      endTime: futureIso(durationMinutes),
    });
    setDevices(await deviceService.getDevices());
  };

  const unmuteDevice = async (id: string) => {
    const active = await suppressionService.getActiveSuppression(id);
    if (active) await suppressionService.deactivateSuppression(active.id);
    setDevices(await deviceService.getDevices());
  };

  return { devices, isLoading, error, refetch: fetch, createDevice, updateDevice, deleteDevice, muteDevice, unmuteDevice };
}
