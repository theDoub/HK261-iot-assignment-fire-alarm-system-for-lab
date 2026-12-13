/**
 * types/suppression.ts — AlertSuppression (timed mute) domain types.
 * Mirrors be AlertSuppressionResponse.
 */

export interface Suppression {
  id: string;
  deviceId: string;
  /** ISO-8601 datetime when the mute starts */
  startTime: string;
  /** ISO-8601 datetime when the mute expires */
  endTime: string;
  isActive: boolean;
  createdAt: string;
}

export interface CreateSuppressionPayload {
  /** ISO-8601 datetime */
  startTime: string;
  /** ISO-8601 datetime */
  endTime: string;
}

/** Duration options for the UI toggle picker (in minutes) */
export const MUTE_DURATION_OPTIONS = [15, 30, 60, 120] as const;
export type MuteDuration = (typeof MUTE_DURATION_OPTIONS)[number];
