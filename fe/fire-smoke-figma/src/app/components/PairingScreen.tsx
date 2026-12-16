import { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router';
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Loader2,
  Radio,
  RefreshCw,
  ShieldCheck,
  XCircle,
} from 'lucide-react';
import {
  fetchPairing,
  gatewayOrigin,
  gatewayToken,
  postPairing,
  type PairingApproved,
  type PairingHello,
  type PairingSnapshot,
  type PairingStation,
} from '../api';
import { formatAge } from '../session';
import {
  STATION_KEYS,
  STATION_LABELS,
  approvalBlockers,
  buildConfirmRequest,
  buildPairingRequest,
  confirmBlockers,
  formatMac,
  isHelloFresh,
  observedDiffers,
  pairingErrorMessage,
  parseChannel,
  reviewChanged,
  stationFreshnessChanged,
} from '../pairingState';

const POLL_MS = 2000;

function settingsKey(): string {
  return `${gatewayOrigin()}\u0000${gatewayToken()}`;
}

const STATE_STYLES: Record<string, string> = {
  pending: 'bg-gray-100 text-gray-700',
  staged: 'bg-orange-100 text-orange-700',
  active: 'bg-green-100 text-green-700',
};

function StateBadge({ state }: { state: string }) {
  return (
    <span className={`inline-flex items-center text-xs font-medium px-2 py-0.5 rounded-full ${STATE_STYLES[state] ?? 'bg-gray-100 text-gray-700'}`}>
      {state}
    </span>
  );
}

function HelloBadge({ hello }: { hello: PairingHello | undefined }) {
  if (!hello) return <span className="text-xs font-medium px-2 py-0.5 rounded-full bg-gray-100 text-gray-600">No hello</span>;
  const fresh = isHelloFresh(hello);
  return (
    <span className={`text-xs font-medium px-2 py-0.5 rounded-full ${fresh ? 'bg-green-100 text-green-700' : 'bg-orange-100 text-orange-700'}`}>
      {fresh ? 'Fresh' : 'Stale'}
    </span>
  );
}

function StationRow({ station, pairing }: { station: PairingStation; pairing: PairingSnapshot }) {
  const hello = pairing.seen[station];
  const approved = pairing.approved;
  const differs = observedDiffers(pairing, station);
  return (
    <div className="px-5 py-4">
      <div className="flex items-center justify-between gap-2 mb-3">
        <h3 className="font-bold text-gray-900 text-sm">{STATION_LABELS[station]}</h3>
        <HelloBadge hello={hello} />
      </div>

      {hello ? (
        <dl className="space-y-2 text-sm">
          <div className="flex items-baseline justify-between gap-3">
            <dt className="text-gray-500 shrink-0">Hello MAC</dt>
            <dd className="font-mono font-semibold tracking-wide text-gray-900 break-all text-right">{formatMac(hello.mac)}</dd>
          </div>
          <div className="flex items-baseline justify-between gap-3">
            <dt className="text-gray-500">Hello age</dt>
            <dd className="text-gray-900 text-right">
              {formatAge(hello.ageSec)} · gen {hello.generation}
            </dd>
          </div>
        </dl>
      ) : (
        <p className="text-sm text-gray-500">No hello observed yet.</p>
      )}

      <div className="mt-3 pt-3 border-t border-gray-100 text-sm">
        <p className="text-xs text-gray-500 mb-1">Approved identity</p>
        {approved ? (
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <span className="font-mono font-medium tracking-wide text-gray-900 break-all">{formatMac(approved.macs[station])}</span>
            <span className="flex items-center gap-2 text-xs text-gray-600">
              gen {approved.generation} <StateBadge state={approved.states[station]} />
            </span>
          </div>
        ) : (
          <p className="text-gray-500">Not approved</p>
        )}
        {differs && (
          <p className="text-xs text-orange-700 mt-2">Observed hello identity/generation differs from the approved pair.</p>
        )}
      </div>
    </div>
  );
}

function ApprovedSummary({ approved }: { approved: PairingApproved | null }) {
  return (
    <div className="bg-white rounded-xl shadow-sm mb-4 overflow-hidden">
      <div className="px-5 pt-5 pb-3 flex items-center gap-2">
        {approved?.confirmed ? <ShieldCheck className="w-5 h-5 text-green-600" /> : <Radio className="w-5 h-5 text-red-500" />}
        <h2 className="font-bold text-gray-900">Approved pair</h2>
      </div>
      {approved ? (
        <dl className="divide-y divide-gray-100 text-sm">
          <div className="px-5 py-3 flex justify-between gap-3">
            <dt className="text-gray-500">Generation</dt>
            <dd className="font-medium text-gray-900">{approved.generation}</dd>
          </div>
          <div className="px-5 py-3 flex justify-between gap-3">
            <dt className="text-gray-500">Channel</dt>
            <dd className="font-medium text-gray-900">{approved.channel}</dd>
          </div>
          <div className="px-5 py-3 flex justify-between items-center gap-3">
            <dt className="text-gray-500">Confirmation</dt>
            <dd>
              {approved.confirmed ? (
                <span className="inline-flex items-center gap-1 text-xs font-medium px-2 py-0.5 rounded-full bg-green-100 text-green-700">
                  <CheckCircle2 className="w-3.5 h-3.5" /> Confirmed
                </span>
              ) : (
                <span className="inline-flex items-center text-xs font-medium px-2 py-0.5 rounded-full bg-orange-100 text-orange-700">
                  Awaiting confirmation
                </span>
              )}
            </dd>
          </div>
        </dl>
      ) : (
        <p className="px-5 pb-5 text-sm text-gray-500">No pair approved yet.</p>
      )}
    </div>
  );
}

function BlockerList({ blockers }: { blockers: string[] }) {
  if (blockers.length === 0) return null;
  return (
    <ul className="text-xs text-orange-700 bg-orange-50 rounded-lg px-3 py-2 space-y-1">
      {blockers.map((blocker) => <li key={blocker}>{blocker}</li>)}
    </ul>
  );
}

export default function PairingScreen() {
  const [pairing, setPairing] = useState<PairingSnapshot | null>(null);
  const [pollError, setPollError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [submittingAction, setSubmittingAction] = useState<'approve' | 'rotate' | 'confirm' | null>(null);
  const [reloadTick, setReloadTick] = useState(0);
  const [channel, setChannel] = useState('');
  const [verifiedApproval, setVerifiedApproval] = useState(false);
  const [revokedReplacement, setRevokedReplacement] = useState(false);
  const [verifiedConfirm, setVerifiedConfirm] = useState(false);

  const pairingRef = useRef<PairingSnapshot | null>(null);
  const submittingRef = useRef(false);
  const epochRef = useRef(0);
  const mountedRef = useRef(true);
  const keyRef = useRef(settingsKey());
  const [settingsVersion, setSettingsVersion] = useState(0);

  const clearAllAttestation = useCallback(() => {
    setVerifiedApproval(false);
    setRevokedReplacement(false);
    setVerifiedConfirm(false);
  }, []);
  const clearConfirmAttestation = useCallback(() => {
    setVerifiedConfirm(false);
  }, []);

  const resetForSettings = useCallback(() => {
    keyRef.current = settingsKey();
    epochRef.current += 1;
    pairingRef.current = null;
    setPairing(null);
    setPollError(null);
    setActionError(null);
    setNotice(null);
    clearAllAttestation();
    setSettingsVersion(v => v + 1);
  }, [clearAllAttestation]);

  // Ignore late responses and avoid state updates after unmount.
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      epochRef.current += 1;
    };
  }, []);

  // Gateway origin/token changes in another tab invalidate the review and any attestation.
  useEffect(() => {
    const sync = () => {
      if (!mountedRef.current || settingsKey() === keyRef.current) return;
      resetForSettings();
    };
    window.addEventListener('storage', sync);
    return () => window.removeEventListener('storage', sync);
  }, [resetForSettings]);

  const applySnapshot = useCallback((next: PairingSnapshot) => {
    const previous = pairingRef.current;
    pairingRef.current = next;
    setPairing(next);
    if (!previous || reviewChanged(previous, next)) {
      clearAllAttestation();
      setActionError(null);
      setNotice(null);
      return;
    }
    if (stationFreshnessChanged(previous, next)) {
      clearAllAttestation();
    } else if (confirmBlockers(next).length > 0) {
      clearConfirmAttestation();
    }
  }, [clearAllAttestation, clearConfirmAttestation]);

  // Serial poll while this screen is mounted; a new poll starts only after the previous settles.
  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    const epoch = epochRef.current;
    const schedule = () => {
      if (!cancelled) timer = setTimeout(() => void poll(), POLL_MS);
    };
    const poll = async () => {
      if (cancelled) return;
      if (settingsKey() !== keyRef.current) {
        resetForSettings();
        return;
      }
      if (submittingRef.current) {
        schedule();
        return;
      }
      try {
        const next = await fetchPairing();
        if (cancelled || !mountedRef.current || epochRef.current !== epoch) return;
        applySnapshot(next);
        setPollError(null);
      } catch (error) {
        if (cancelled || !mountedRef.current || epochRef.current !== epoch) return;
        pairingRef.current = null;
        setPairing(null);
        setPollError(pairingErrorMessage(error));
        setActionError(null);
        setNotice(null);
        clearAllAttestation();
      }
      schedule();
    };
    void poll();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [applySnapshot, clearAllAttestation, resetForSettings, settingsVersion, reloadTick]);

  const submit = async (kind: 'approve' | 'rotate' | 'confirm') => {
    if (submittingRef.current || !mountedRef.current) return;
    if (settingsKey() !== keyRef.current) {
      resetForSettings();
      return;
    }
    const current = pairingRef.current;
    if (!current || pollError) return;
    const draft = kind === 'confirm'
      ? buildConfirmRequest(current, { verified: verifiedConfirm })
      : buildPairingRequest(current, { channel, verified: verifiedApproval, revokedReplacement });
    if (!draft.ok) {
      setActionError(draft.error);
      clearAllAttestation();
      return;
    }
    if (draft.action !== kind) return;

    // POST the reviewed revision immediately; the server atomically rejects stale revisions with 409.
    submittingRef.current = true;
    setSubmittingAction(kind);
    setActionError(null);
    setNotice(null);
    const epoch = ++epochRef.current;
    try {
      const result = await postPairing(draft.action, draft.body);
      if (!mountedRef.current || epochRef.current !== epoch) return;
      pairingRef.current = result;
      setPairing(result);
      setPollError(null);
      setNotice(
        draft.action === 'confirm'
          ? 'Confirmation recorded.'
          : draft.action === 'rotate'
            ? 'Pairing rotated. Waiting for both stations to stage and activate.'
            : 'Pairing approved. Waiting for both stations to stage and activate.',
      );
      setChannel('');
      clearAllAttestation();
    } catch (error) {
      if (!mountedRef.current || epochRef.current !== epoch) return;
      const status = typeof error === 'object' && error !== null && 'status' in error && typeof error.status === 'number' ? error.status : undefined;
      // Do not keep showing station MACs after an authentication/authorization failure.
      if (status === 401 || status === 403) {
        pairingRef.current = null;
        setPairing(null);
      }
      setActionError(pairingErrorMessage(error));
      clearAllAttestation();
    } finally {
      submittingRef.current = false;
      if (mountedRef.current) {
        setSubmittingAction(null);
        // The submit bumped the epoch to drop in-flight GETs; restart polling with the current epoch.
        setReloadTick(t => t + 1);
      }
    }
  };

  const busy = submittingAction !== null;
  const actionsDisabled = busy || !!pollError;
  const approved = pairing?.approved ?? null;
  const rotating = approved !== null;
  const channelResult = parseChannel(channel);
  const channelError = channel.trim() !== '' && !channelResult.ok ? channelResult.error : null;
  const approveBlockers = pairing ? approvalBlockers(pairing) : [];
  const confirmIssues = pairing ? confirmBlockers(pairing) : [];
  const canConfirm = !!pairing && confirmIssues.length === 0;
  const canApprove = !!pairing && !pollError && channelResult.ok && approveBlockers.length === 0;
  const approvalKind = rotating ? 'rotate' : 'approve';
  const approvalDisabled = actionsDisabled || !verifiedApproval || !canApprove || (rotating && !revokedReplacement);

  const approvalForm = (
    <form onSubmit={(e) => { e.preventDefault(); void submit(approvalKind); }}>
      <BlockerList blockers={approveBlockers} />
      <label className="block mt-4" htmlFor="pairing-channel">
        <span className="text-sm text-gray-600">{rotating ? 'New radio channel (1–13)' : 'Radio channel (1–13)'}</span>
        <input
          id="pairing-channel"
          type="text"
          inputMode="numeric"
          autoComplete="off"
          value={channel}
          onChange={(e) => setChannel(e.target.value)}
          disabled={actionsDisabled}
          aria-invalid={!!channelError}
          aria-describedby={channelError ? 'pairing-channel-error' : undefined}
          placeholder={rotating ? `Current: ${approved?.channel}` : 'e.g. 6'}
          className="mt-1.5 w-full px-4 py-3 bg-gray-50 border border-gray-200 rounded-xl focus:outline-none focus:ring-2 focus:ring-red-500 focus:border-transparent transition disabled:opacity-50"
        />
        {channelError && <span id="pairing-channel-error" className="text-xs text-red-600 mt-1 block">{channelError}</span>}
      </label>
      <label className="flex items-start gap-3 text-sm text-gray-700 mt-4">
        <input
          type="checkbox"
          className="mt-0.5 w-4 h-4 accent-red-500 shrink-0"
          checked={verifiedApproval}
          onChange={(e) => setVerifiedApproval(e.target.checked)}
          disabled={actionsDisabled}
        />
        <span>
          {rotating
            ? 'I verified both station MACs above and intend to rotate this pair.'
            : 'I verified both station MACs above and that no replaced station login is still active.'}
        </span>
      </label>
      {rotating && (
        <label className="flex items-start gap-3 text-sm text-gray-700 mt-3">
          <input
            type="checkbox"
            className="mt-0.5 w-4 h-4 accent-red-500 shrink-0"
            checked={revokedReplacement}
            onChange={(e) => setRevokedReplacement(e.target.checked)}
            disabled={actionsDisabled}
          />
          <span>I revoked any replaced station's login.</span>
        </label>
      )}
      <button
        type="submit"
        disabled={approvalDisabled}
        className="mt-4 w-full bg-red-500 hover:bg-red-600 active:bg-red-700 disabled:opacity-50 disabled:cursor-not-allowed text-white py-3.5 rounded-xl font-medium shadow-sm transition flex items-center justify-center gap-2"
      >
        {submittingAction === approvalKind && <Loader2 className="w-5 h-5 animate-spin" aria-hidden="true" />}
        {submittingAction === approvalKind
          ? (rotating ? 'Rotating…' : 'Approving…')
          : (rotating ? 'Rotate pairing' : 'Approve pairing')}
      </button>
    </form>
  );

  return (
    <div className="min-h-screen bg-gray-50">
      <div className="bg-white border-b border-gray-200 px-6 py-4 sticky top-0 z-10">
        <div className="flex items-center gap-4">
          <Link to="/profile" className="w-10 h-10 flex items-center justify-center hover:bg-gray-100 active:bg-gray-200 rounded-full transition" aria-label="Back to settings">
            <ArrowLeft className="w-5 h-5 text-gray-700" />
          </Link>
          <div>
            <h1 className="text-xl font-bold text-gray-900">ESP-NOW Pairing</h1>
            <p className="text-xs text-gray-500">Pairing journal · not radio link health</p>
          </div>
        </div>
      </div>

      <div className="px-6 py-5">
        {pollError && (
          <div role="alert" className="bg-red-50 border border-red-200 rounded-xl p-4 mb-4 flex items-start gap-3">
            <XCircle className="w-5 h-5 text-red-600 shrink-0 mt-0.5" />
            <div className="flex-1 min-w-0">
              <p className="text-sm font-medium text-red-800">{pollError}</p>
              <button
                type="button"
                onClick={() => setReloadTick(t => t + 1)}
                disabled={busy}
                className="mt-2 inline-flex items-center gap-1.5 text-sm font-medium text-red-700 hover:text-red-800 disabled:opacity-50"
              >
                <RefreshCw className="w-4 h-4" /> Retry now
              </button>
            </div>
          </div>
        )}

        {actionError && (
          <div role="alert" className="bg-red-50 border border-red-200 rounded-xl p-4 mb-4 flex items-start gap-3">
            <AlertTriangle className="w-5 h-5 text-red-600 shrink-0 mt-0.5" />
            <p className="text-sm font-medium text-red-800 flex-1 min-w-0">{actionError}</p>
          </div>
        )}

        {notice && (
          <div role="status" aria-live="polite" className="bg-green-50 border border-green-200 rounded-xl p-4 mb-4 flex items-start gap-3">
            <CheckCircle2 className="w-5 h-5 text-green-600 shrink-0 mt-0.5" />
            <p className="text-sm font-medium text-green-800 flex-1 min-w-0">{notice}</p>
          </div>
        )}

        {!pairing && !pollError && !actionError && (
          <div className="bg-white rounded-xl shadow-sm p-8 text-center">
            <Loader2 className="w-6 h-6 animate-spin text-gray-400 mx-auto mb-3" aria-hidden="true" />
            <p className="text-sm text-gray-500">Loading pairing state…</p>
          </div>
        )}

        {pairing && (
          <>
            {!pairing.approved && !pairing.seen.node1 && !pairing.seen.node2 && (
              <div className="bg-white rounded-xl shadow-sm p-4 mb-4">
                <p className="text-sm text-gray-700">No station hellos observed yet.</p>
                <p className="text-xs text-gray-500 mt-1">
                  Power both stations in Production mode and wait for fresh hellos.
                </p>
              </div>
            )}

            <div className="bg-white rounded-xl shadow-sm mb-4 overflow-hidden">
              <div className="px-5 pt-5 pb-2">
                <h2 className="font-bold text-gray-900">Station hellos</h2>
                <p className="text-xs text-gray-500 mt-1">Hellos within 90 s are fresh; MQTT hellos do not indicate ESP-NOW radio health.</p>
              </div>
              <div className="divide-y divide-gray-100">
                {STATION_KEYS.map((station) => (
                  <StationRow key={station} station={station} pairing={pairing} />
                ))}
              </div>
            </div>

            <ApprovedSummary approved={approved} />

            {approved && (
              <section className="bg-white rounded-xl shadow-sm p-5 mb-4">
                <h2 className="font-bold text-gray-900 mb-2">Confirm activation</h2>
                {approved.confirmed ? (
                  <p className="text-sm text-green-700 flex items-start gap-2">
                    <CheckCircle2 className="w-5 h-5 shrink-0" aria-hidden="true" />
                    Confirmed for generation {approved.generation}. No further confirmation is needed.
                  </p>
                ) : (
                  <>
                    <p className="text-sm text-gray-600 mb-3">
                      Confirmation attests that the receiver shows fresh encrypted frames for generation {approved.generation}; it is not a radio health test.
                    </p>
                    {canConfirm ? (
                      <p className="text-xs text-green-700 bg-green-50 rounded-lg px-3 py-2 mb-3">
                        Both ACKs are active and both hellos are fresh and match the approved MACs and generation.
                      </p>
                    ) : (
                      <div className="mb-3">
                        <p className="text-xs text-gray-500 mb-1">Waiting on:</p>
                        <BlockerList blockers={confirmIssues} />
                      </div>
                    )}
                    <label className="flex items-start gap-3 text-sm text-gray-700">
                      <input
                        type="checkbox"
                        className="mt-0.5 w-4 h-4 accent-red-500 shrink-0"
                        checked={verifiedConfirm}
                        onChange={(e) => setVerifiedConfirm(e.target.checked)}
                        disabled={actionsDisabled || !canConfirm}
                      />
                      <span>I observed fresh encrypted frames on the receiver for generation {approved.generation}.</span>
                    </label>
                    <button
                      type="button"
                      onClick={() => void submit('confirm')}
                      disabled={actionsDisabled || !canConfirm || !verifiedConfirm}
                      className="mt-4 w-full bg-gray-900 hover:bg-gray-800 active:bg-gray-700 disabled:opacity-50 disabled:cursor-not-allowed text-white py-3.5 rounded-xl font-medium transition flex items-center justify-center gap-2"
                    >
                      {submittingAction === 'confirm' && <Loader2 className="w-5 h-5 animate-spin" aria-hidden="true" />}
                      {submittingAction === 'confirm' ? 'Confirming…' : 'Confirm activation'}
                    </button>
                  </>
                )}
              </section>
            )}

            <section className="bg-white rounded-xl shadow-sm p-5 mb-4">
              {rotating ? (
                <details>
                  <summary className="font-bold text-gray-900 cursor-pointer select-none">Rotate pairing</summary>
                  <div className="pt-3">
                    <div className="bg-orange-50 border border-orange-200 rounded-lg px-3 py-2 text-xs text-orange-800 mb-3">
                      Rotation replaces both stations' keys and advances the generation from both current hellos. Do not rotate to retry activation or radio problems; resolve the cause first.
                    </div>
                    {approvalForm}
                  </div>
                </details>
              ) : (
                <>
                  <h2 className="font-bold text-gray-900 mb-2">First enrollment</h2>
                  <p className="text-sm text-gray-600 mb-3">
                    Approving records both observed MACs on the chosen channel. Verify the printed MACs of both stations and that no replaced station login remains active.
                  </p>
                  {approvalForm}
                </>
              )}
            </section>

            <p className="text-xs text-gray-500 px-1">
              Pairing data is read from the gateway while this screen is open and is not stored in this browser. Refreshes every 2 s.
            </p>
          </>
        )}
      </div>
    </div>
  );
}
