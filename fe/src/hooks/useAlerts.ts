/**
 * hooks/useAlerts.ts
 * Data-fetching hook for the live alerts list with severity filtering.
 * Polls every 2 s while mounted AND focused. The acceptance target is end-to-end
 * (< 5 s from sensor to phone), so the client budget leaves room for the gateway
 * bridge and network; requests never overlap and never run in the background.
 */
import { useState, useEffect, useCallback, useRef } from 'react';
import { AppState } from 'react-native';
import { useIsFocused } from '@react-navigation/native';
import { alertService, type AlertsFilter } from '@/api/alertService';
import { getErrorMessage } from '@/api/errors';
import type { Alert, AlertSeverity } from '@/types/alert';

export const ALERT_REFRESH_MS = 2_000;

interface UseAlertsResult {
  alerts: Alert[];
  isLoading: boolean;
  error: string | null;
  refetch: () => void;
  setFilter: (severity: AlertSeverity | undefined) => void;
}

export function useAlerts(initialSeverity?: AlertSeverity): UseAlertsResult {
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<AlertsFilter>({ severity: initialSeverity });

  const inFlight = useRef(false);
  const hasLoaded = useRef(false);
  const filterRef = useRef(filter);
  filterRef.current = filter;
  const isFocused = useIsFocused();

  const fetch = useCallback(async () => {
    if (inFlight.current) return; // never stack polls on a slow server
    inFlight.current = true;
    // Only the first load shows the full-screen spinner; later polls update in place.
    setIsLoading(!hasLoaded.current);
    try {
      setAlerts(await alertService.getAlerts(filterRef.current));
      hasLoaded.current = true;
      setError(null);
    } catch (e) {
      setError(getErrorMessage(e, 'Failed to fetch alerts'));
    } finally {
      inFlight.current = false;
      setIsLoading(false);
    }
  }, []);

  useEffect(() => { fetch(); }, [fetch, filter]);

  const active = isFocused && AppState.currentState === 'active';
  useEffect(() => {
    if (!active) return;
    const id = setInterval(fetch, ALERT_REFRESH_MS);
    return () => clearInterval(id);
  }, [active, fetch]);

  const setFilterSeverity = (severity: AlertSeverity | undefined) =>
    setFilter((prev) => ({ ...prev, severity }));

  return { alerts, isLoading, error, refetch: fetch, setFilter: setFilterSeverity };
}
