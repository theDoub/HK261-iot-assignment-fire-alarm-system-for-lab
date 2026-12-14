/**
 * api/labService.ts
 * Live Laboratory Telemetry & Remote Buzzer Mute via Spring Boot -> Local IoT Gateway (T08).
 */
import AsyncStorage from '@react-native-async-storage/async-storage';
import client from './client';
import { LAB } from './endpoints';

export interface LabLiveState {
  reachable: boolean;
  coreiotConnected: boolean;
  node1: {
    online: boolean;
    temperature: number | null;
    humidity: number | null;
    smoke: number | null;
    smokeFault: 'warming' | 'invalid' | 'saturated' | null;
    sensorFault: boolean;
    lastSeenAgoSec: number | null;
  };
  node2: {
    online: boolean;
    buzzerStatus: boolean;
    ledStatus: boolean;
    fireStatus: string;
    muted: boolean;
    gatewayOnline: boolean;
    lastSeenAgoSec: number | null;
  };
}

const MOCK_LIVE_STATE: LabLiveState = {
  reachable: true,
  coreiotConnected: true,
  node1: {
    online: true,
    temperature: 29.5,
    humidity: 60.0,
    smoke: 120,
    smokeFault: null,
    sensorFault: false,
    lastSeenAgoSec: 2.1,
  },
  node2: {
    online: true,
    buzzerStatus: false,
    ledStatus: false,
    fireStatus: 'NORMAL',
    muted: false,
    gatewayOnline: true,
    lastSeenAgoSec: 1.8,
  },
};

export const labService = {
  async getLiveState(): Promise<LabLiveState> {
    const token = await AsyncStorage.getItem('access_token');
    if (token === 'mock_access_token') {
      return Promise.resolve(MOCK_LIVE_STATE);
    }
    const { data } = await client.get<LabLiveState>(LAB.LIVE);
    return data;
  },

  async muteBuzzer(): Promise<{ queued: boolean }> {
    const token = await AsyncStorage.getItem('access_token');
    if (token === 'mock_access_token') {
      return Promise.resolve({ queued: true });
    }
    const { data } = await client.post<{ queued: boolean }>(LAB.MUTE, {});
    return data;
  },
};
