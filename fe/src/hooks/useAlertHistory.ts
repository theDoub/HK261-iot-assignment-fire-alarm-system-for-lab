/**
 * hooks/useAlertHistory.ts
 * Status-transition audit trail for one alert (GET /alerts/:id/histories).
 * The backend exposes no global paged history endpoint.
 */
import { useState, useEffect, useCallback } from 'react';
import { alertService } from '@/api/alertService';
import { getErrorMessage } from '@/api/errors';
import type { AlertHistoryEntry } from '@/types/alert';

export function useAlertHistory(alertId?: string) {
  const [entries, setEntries] = useState<AlertHistoryEntry[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const fetch = useCallback(async () => {
    if (!alertId) {
      setEntries([]);
      return;
    }
    setIsLoading(true);
    setError(null);
    try {
      setEntries(await alertService.getAlertHistories(alertId));
    } catch (e) {
      setError(getErrorMessage(e, 'Failed to fetch alert history'));
    } finally {
      setIsLoading(false);
    }
  }, [alertId]);

  useEffect(() => { fetch(); }, [fetch]);

  return { entries, isLoading, error, refetch: fetch };
}
