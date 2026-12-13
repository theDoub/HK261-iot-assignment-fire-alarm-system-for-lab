/**
 * api/authService.ts
 * Interfaces with AuthController (/auth) and revalidates via GET /auth/me.
 * The backend returns { accessToken, tokenType, user } and no refresh token;
 * sessions are re-validated by rehydrating the stored user snapshot.
 */
import AsyncStorage from '@react-native-async-storage/async-storage';
import client from './client';
import { AUTH } from './endpoints';
import type { AuthResponse, LoginPayload, RegisterPayload, UserProfile } from '@/types/auth';

export const USER_KEY = 'auth_user';

async function persistSession(data: AuthResponse): Promise<UserProfile> {
  await AsyncStorage.setItem('access_token', data.accessToken);
  await AsyncStorage.setItem(USER_KEY, JSON.stringify(data.user));
  return data.user;
}

export const authService = {
  async login(payload: LoginPayload): Promise<UserProfile> {
    const { data } = await client.post<AuthResponse>(AUTH.LOGIN, payload);
    return persistSession(data);
  },

  async register(payload: RegisterPayload): Promise<UserProfile> {
    const { data } = await client.post<AuthResponse>(AUTH.REGISTER, payload);
    return persistSession(data);
  },

  /** No server logout route exists; clearing the JWT is enough for a stateless API. */
  async logout(): Promise<void> {
    await AsyncStorage.multiRemove(['access_token', 'refresh_token', USER_KEY]);
  },

  async getProfile(): Promise<UserProfile> {
    const { data } = await client.get<UserProfile>(AUTH.ME);
    await AsyncStorage.setItem(USER_KEY, JSON.stringify(data));
    return data;
  },

  /** Cached profile for offline boot; null when the session was never persisted. */
  async getCachedProfile(): Promise<UserProfile | null> {
    const raw = await AsyncStorage.getItem(USER_KEY);
    if (!raw) return null;
    try {
      return JSON.parse(raw) as UserProfile;
    } catch {
      return null;
    }
  },
};
