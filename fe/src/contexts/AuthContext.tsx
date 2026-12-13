/**
 * contexts/AuthContext.tsx
 * Provides global auth state (user, token, isAuthenticated).
 * The JWT is stateless and has no refresh route: boot revalidates the stored
 * token against GET /auth/me and falls back to the cached profile offline.
 */
import React, { createContext, useContext, useState, useEffect, ReactNode } from 'react';
import AsyncStorage from '@react-native-async-storage/async-storage';
import { isAxiosError } from 'axios';
import { authService } from '@/api/authService';
import { setUnauthorizedHandler } from '@/api/client';
import type { UserProfile, LoginPayload, RegisterPayload } from '@/types/auth';

interface AuthContextValue {
  user: UserProfile | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  login: (payload: LoginPayload) => Promise<void>;
  register: (payload: RegisterPayload) => Promise<void>;
  logout: () => Promise<void>;
  refreshProfile: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  useEffect(() => {
    setUnauthorizedHandler(() => setUser(null));
    return () => setUnauthorizedHandler(null);
  }, []);

  useEffect(() => {
    (async () => {
      try {
        if (!(await AsyncStorage.getItem('access_token'))) return;
        try {
          setUser(await authService.getProfile());
        } catch (e) {
          // 401 (expired/revoked JWT) already cleared storage; a network failure keeps the cache.
          if (!isAxiosError(e) || !e.response) setUser(await authService.getCachedProfile());
        }
      } catch {
        await authService.logout();
      } finally {
        setIsLoading(false);
      }
    })();
  }, []);

  const login = async (payload: LoginPayload) => {
    setUser(await authService.login(payload));
  };

  const register = async (payload: RegisterPayload) => {
    setUser(await authService.register(payload));
  };

  const logout = async () => {
    await authService.logout();
    setUser(null);
  };

  const refreshProfile = async () => {
    try {
      setUser(await authService.getProfile());
    } catch (e) {
      if (isAxiosError(e) && e.response?.status === 401) setUser(null);
      throw e;
    }
  };

  return (
    <AuthContext.Provider value={{ user, isAuthenticated: !!user, isLoading, login, register, logout, refreshProfile }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used within AuthProvider');
  return ctx;
}
