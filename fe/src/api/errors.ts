/**
 * api/errors.ts — One place to turn an axios/network failure into user-facing text.
 */
import { isAxiosError } from 'axios';

export function getErrorMessage(e: unknown, fallback: string): string {
  if (isAxiosError(e)) {
    const body = e.response?.data as { message?: string; error?: string } | undefined;
    if (!e.response) return `Cannot reach the server (${fallback})`;
    return body?.message ?? body?.error ?? `${fallback} (HTTP ${e.response.status})`;
  }
  return e instanceof Error && e.message ? e.message : fallback;
}
