/**
 * api/client.ts
 * Central Axios instance — backend base URL, JWT interceptor, and 401 auto-logout.
 * All feature services import this instance instead of raw axios.
 */
import axios, { AxiosInstance, InternalAxiosRequestConfig, AxiosError } from 'axios';
import AsyncStorage from '@react-native-async-storage/async-storage';
import { NativeModules, Platform } from 'react-native';

// Spring Boot defaults: port 8080 with SERVER_SERVLET_CONTEXT_PATH=/api.
const PORT = 8080;

/**
 * Resolves the backend base URL without hand editing:
 *   1. EXPO_PUBLIC_API_URL — explicit override (device LAN IP, tunnel, staging).
 *   2. The host serving the Metro bundle (`expo start`) — normally the PC running Spring Boot.
 *   3. Platform fallback: Android emulator 10.0.2.2, web/iOS simulator localhost.
 */
export function resolveBaseUrl(): string {
  const override = process.env.EXPO_PUBLIC_API_URL?.trim();
  if (override) return override.replace(/\/+$/, '');
  // scriptURL is e.g. http://192.168.1.20:8081/index.bundle?platform=android
  const scriptUrl: string | undefined = NativeModules.SourceCode?.scriptURL;
  const host = scriptUrl?.match(/^https?:\/\/([^/:]+)/)?.[1];
  if (host && host !== 'localhost') return `http://${host}:${PORT}/api`;
  return Platform.OS === 'android' ? `http://10.0.2.2:${PORT}/api` : `http://localhost:${PORT}/api`;
}

export const BASE_URL = resolveBaseUrl();

const client: AxiosInstance = axios.create({
  baseURL: BASE_URL,
  timeout: 10_000,
  headers: { 'Content-Type': 'application/json' },
});

// Set by AuthProvider: a mid-session 401 must drop the app back to the login stack.
let unauthorizedHandler: (() => void) | null = null;
export function setUnauthorizedHandler(fn: (() => void) | null): void {
  unauthorizedHandler = fn;
}

client.interceptors.request.use(
  async (config: InternalAxiosRequestConfig) => {
    const token = await AsyncStorage.getItem('access_token');
    if (token && config.headers) {
      config.headers.Authorization = `Bearer ${token}`;
    }
    return config;
  },
  (error: AxiosError) => Promise.reject(error),
);

// A 401 means the JWT expired or was revoked; require the user to sign in again.
client.interceptors.response.use(
  (response) => response,
  async (error: AxiosError) => {
    if (error.response?.status === 401) {
      await AsyncStorage.multiRemove(['access_token', 'refresh_token', 'auth_user']);
      unauthorizedHandler?.();
    }
    return Promise.reject(error);
  },
);

export default client;
