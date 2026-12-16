// Pure pairing review/submission logic. Pairing data is never persisted in the browser.
import type { PairingRequest, PairingSnapshot, PairingStation } from './api';

export const STATION_KEYS: readonly PairingStation[] = ['node1', 'node2'];
export const STATION_LABELS: Record<PairingStation, string> = {
  node1: 'Station 1 · Node 1 sensor',
  node2: 'Station 2 · Node 2 actuator',
};
export const HELLO_FRESH_SEC = 90;
export const CHANNEL_MIN = 1;
export const CHANNEL_MAX = 13;

export function formatMac(mac: string): string {
  if (!/^[0-9a-fA-F]{12}$/.test(mac)) return mac;
  return mac.toUpperCase().match(/../g)!.join(':');
}

export function isHelloFresh(hello: PairingSnapshot['seen'][PairingStation]): boolean {
  return !!hello && hello.fresh && hello.ageSec >= 0 && hello.ageSec <= HELLO_FRESH_SEC;
}

export function parseChannel(value: string): { ok: true; channel: number } | { ok: false; error: string } {
  const trimmed = value.trim();
  if (!/^\d+$/.test(trimmed)) return { ok: false, error: 'Enter a whole radio channel from 1 to 13.' };
  const channel = Number(trimmed);
  if (!Number.isSafeInteger(channel) || channel < CHANNEL_MIN || channel > CHANNEL_MAX) {
    return { ok: false, error: 'Channel must be a whole number from 1 to 13.' };
  }
  return { ok: true, channel };
}

// Reasons the backend would reject approve/rotate even after operator verification.
export function approvalBlockers(pairing: PairingSnapshot): string[] {
  const blockers: string[] = [];
  for (const station of STATION_KEYS) {
    const hello = pairing.seen[station];
    const name = station === 'node1' ? 'Node 1' : 'Node 2';
    if (!hello) blockers.push(`${name} has not sent a hello.`);
    else if (!isHelloFresh(hello)) blockers.push(`${name} hello is older than ${HELLO_FRESH_SEC} s; wait for a fresh hello.`);
  }
  const a = pairing.seen.node1?.mac;
  const b = pairing.seen.node2?.mac;
  if (a && b && a.toLowerCase() === b.toLowerCase()) blockers.push('Both stations report the same MAC; each station needs a distinct address.');
  return blockers;
}

// Confirmation requires both active ACKs plus fresh observed identities matching the approved generation.
export function confirmBlockers(pairing: PairingSnapshot): string[] {
  const approved = pairing.approved;
  if (!approved) return ['Approve a pair before confirming.'];
  if (approved.confirmed) return ['This pairing is already confirmed.'];
  const blockers: string[] = [];
  for (const station of STATION_KEYS) {
    const name = station === 'node1' ? 'Node 1' : 'Node 2';
    if (approved.states[station] !== 'active') {
      blockers.push(`${name} ACK state is ${approved.states[station] ?? 'unknown'}, not active.`);
    }
    const hello = pairing.seen[station];
    if (!hello) {
      blockers.push(`${name} has not sent a post-activation hello.`);
      continue;
    }
    if (!isHelloFresh(hello)) blockers.push(`${name} hello is older than ${HELLO_FRESH_SEC} s; wait for a fresh hello.`);
    if (hello.mac.toLowerCase() !== approved.macs[station]?.toLowerCase()) {
      blockers.push(`${name} observed MAC does not match the approved MAC.`);
    }
    if (hello.generation !== approved.generation) {
      blockers.push(`${name} observed generation ${hello.generation} does not match approved generation ${approved.generation}.`);
    }
  }
  return blockers;
}

export function observedDiffers(pairing: PairingSnapshot, station: PairingStation): boolean {
  const approved = pairing.approved;
  const hello = pairing.seen[station];
  if (!approved || !hello) return false;
  return hello.mac.toLowerCase() !== approved.macs[station]?.toLowerCase() || hello.generation !== approved.generation;
}

export type PairingRequestDraft =
  | { ok: true; action: 'approve' | 'rotate'; body: PairingRequest }
  | { ok: true; action: 'confirm'; body: PairingRequest }
  | { ok: false; error: string };

export function buildPairingRequest(
  pairing: PairingSnapshot,
  input: { channel: string; verified: boolean; revokedReplacement: boolean },
): PairingRequestDraft {
  const rotating = pairing.approved !== null;
  if (rotating) {
    if (!input.verified) return { ok: false, error: 'Verify both station MACs before rotating.' };
    if (!input.revokedReplacement) return { ok: false, error: 'Confirm that any replaced station login was revoked before rotating.' };
  } else if (!input.verified) {
    return { ok: false, error: 'Verify both station MACs before approving.' };
  }
  const blockers = approvalBlockers(pairing);
  if (blockers.length > 0) return { ok: false, error: blockers[0] };
  const channel = parseChannel(input.channel);
  if (!channel.ok) return { ok: false, error: channel.error };
  return {
    ok: true,
    action: rotating ? 'rotate' : 'approve',
    body: { revision: pairing.revision, verified: true, channel: channel.channel },
  };
}

export function buildConfirmRequest(
  pairing: PairingSnapshot,
  input: { verified: boolean },
): PairingRequestDraft {
  if (!input.verified) return { ok: false, error: 'Confirm you observed fresh encrypted frames on the receiver.' };
  const blockers = confirmBlockers(pairing);
  if (blockers.length > 0) return { ok: false, error: blockers[0] };
  return { ok: true, action: 'confirm', body: { revision: pairing.revision, verified: true } };
}

export function reviewChanged(previous: PairingSnapshot | null, next: PairingSnapshot): boolean {
  return !previous || previous.revision !== next.revision;
}

// True when either station's hello freshness eligibility flips, so attestations gathered earlier may be stale.
export function stationFreshnessChanged(previous: PairingSnapshot, next: PairingSnapshot): boolean {
  return STATION_KEYS.some((station) => isHelloFresh(previous.seen[station]) !== isHelloFresh(next.seen[station]));
}

export function pairingErrorMessage(error: unknown): string {
  let status: number | undefined;
  let message = '';
  if (typeof error === 'object' && error !== null) {
    if ('status' in error && typeof error.status === 'number') status = error.status;
    if ('message' in error && typeof error.message === 'string') message = error.message;
  }
  if (status === 401) return 'Gateway rejected the token (HTTP 401). Check X-Gateway-Token in Settings.';
  if (status === 403) return 'Pairing is disabled on the gateway (HTTP 403). Set a nonblank GATEWAY_API_TOKEN and save the matching token in Settings.';
  if (status === 409) return message || 'Pairing state changed or a precondition failed. Review the latest state and try again.';
  if (status === 0) return message || 'Cannot reach the gateway. Check that it is running and the API origin in Settings.';
  if (status !== undefined) return message || `Gateway request failed (HTTP ${status}).`;
  return message || 'Pairing request failed. Check the gateway and try again.';
}
