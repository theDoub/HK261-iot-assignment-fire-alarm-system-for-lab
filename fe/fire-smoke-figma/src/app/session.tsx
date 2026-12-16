import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { acknowledge, dismissAlarm, fetchDevices, fetchState, muteBuzzer, unmuteBuzzer, type CommandResult, type GatewaySnapshot } from './api';
import {
  IDLE_ACTION,
  deriveAlerts,
  physicalAlarm,
  mutedConfirmed,
  unmutedConfirmed,
  dismissConfirmed,
  toDevices,
  type ActionState,
  type Alert,
  type DeviceNames,
  type Incident,
  type Session,
} from './sessionState';

export {
  formatAge,
  formatSmoke,
  formatTime,
  incidentAlarmActive,
  physicalAlarm,
  type Alert,
  type AlertStatus,
  type GatewayDevice,
  type Level,
  type Readiness,
  type Session,
} from './sessionState';

const POLL_MS = 2000;
const CONFIRM_POLL_MS = 250;
const PHYSICAL_MUTE_TIMEOUT_MS = 2000;

function delay(ms: number): Promise<void> {
  const { promise, resolve } = Promise.withResolvers<void>();
  setTimeout(resolve, ms);
  return promise;
}

const SessionContext = createContext<Session | null>(null);

export function useSession(): Session {
  const session = useContext(SessionContext);
  if (!session) throw new Error('useSession must be used inside <GatewaySession>');
  return session;
}


export function GatewaySession({ children }: { children: ReactNode }) {
  const [snapshot, setSnapshot] = useState<GatewaySnapshot | null>(null);
  const [connectionError, setConnectionError] = useState<string | null>(null);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [muteState, setMuteState] = useState<ActionState>(IDLE_ACTION);
  const [dismissState, setDismissState] = useState<ActionState>(IDLE_ACTION);
  const [ackState, setAckState] = useState<ActionState>(IDLE_ACTION);
  const [observedAt, setObservedAt] = useState<number | null>(null);
  const [names, setNames] = useState<DeviceNames>({});
  const namesRef = useRef<DeviceNames>({});
  const incident = useRef<Incident | null>(null);
  const alertsRef = useRef<Alert[]>([]);
  const live = useRef(true);
  const inflight = useRef<Promise<GatewaySnapshot> | null>(null);

  const observe = useCallback((next: GatewaySnapshot) => {
    if (!live.current) return;
    setSnapshot(next);
    setObservedAt(Date.now());
    // Drop a stale action confirmation once the physical state it described is gone.
    if (!physicalAlarm(next)) {
      setAckState(s => (s.confirmedAt ? { ...s, confirmedAt: null } : s));
      setMuteState(s => (s.confirmedAt ? { ...s, confirmedAt: null } : s));
    } else {
      // A dismissal describes the NORMAL state, so it goes stale when a new physical alarm appears.
      setDismissState(s => (s.confirmedAt ? { ...s, confirmedAt: null } : s));
    }
    const derived = deriveAlerts(next, alertsRef.current, incident.current, Date.now(), namesRef.current.actuator);
    alertsRef.current = derived.alerts;
    incident.current = derived.incident;
    setAlerts(derived.alerts);
  }, []);

  // Single flight: the poll loop and the mute confirmation loop share one /api/state request and one observation.
  const refreshState = useCallback(() => {
    if (!inflight.current) {
      inflight.current = (async () => {
        try {
          const next = await fetchState();
          observe(next);
          if (live.current) setConnectionError(null);
          return next;
        } catch (error) {
          if (live.current) {
            // A lost gateway must not keep showing its last snapshot as if it were live.
            setConnectionError((error as Error).message);
            setSnapshot(null);
            setObservedAt(null);
          }
          throw error;
        } finally {
          inflight.current = null;
        }
      })();
    }
    return inflight.current;
  }, [observe]);

  useEffect(() => {
    live.current = true;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        await refreshState();
        const devices = await fetchDevices().catch(() => null);
        if (live.current && devices) {
          const nextNames = Object.fromEntries(devices.map(d => [d.role, d.name])) as DeviceNames;
          namesRef.current = nextNames;
          setNames(nextNames);
        }
      } catch {
        // refreshState already recorded the connection error.
      }
      if (live.current) timer = setTimeout(poll, POLL_MS);
    };
    poll();
    return () => {
      live.current = false;
      clearTimeout(timer);
    };
  }, [refreshState]);

  const ack = useCallback(async () => {
    setAckState({ pending: true, error: null, confirmedAt: null });
    try {
      const result = await acknowledge();
      if (!result.acknowledged) throw new Error('The gateway has no active alarm to acknowledge');
      setAckState({ pending: false, error: null, confirmedAt: Date.now() });
    } catch (error) {
      setAckState({ pending: false, error: (error as Error).message, confirmedAt: null });
    }
  }, []);

  const runActuatorCommand = useCallback(async (
    send: () => Promise<CommandResult>,
    confirmed: (snapshot: GatewaySnapshot | null, issuedAt: number, receivedAt: number) => boolean,
    timeoutMessage: string,
    setState: (state: ActionState) => void,
  ) => {
    setState({ pending: true, error: null, confirmedAt: null });
    // Capture before the POST: a report from during the round trip is still newer than the command.
    const issuedAt = Date.now();
    try {
      if (!(await send()).queued) throw new Error('Command was not sent: local MQTT is disconnected');
      // The POST only queues the command. Poll faster than the 2 s loop and accept only a fresh,
      // online board report newer than the command; never infer success from silence or from offline data.
      const deadline = issuedAt + PHYSICAL_MUTE_TIMEOUT_MS;
      while (live.current && Date.now() < deadline) {
        const next = await refreshState();
        const receivedAt = Date.now();
        if (confirmed(next, issuedAt, receivedAt)) {
          setState({ pending: false, error: null, confirmedAt: receivedAt });
          return;
        }
        await delay(CONFIRM_POLL_MS);
      }
      throw new Error(timeoutMessage);
    } catch (error) {
      setState({ pending: false, error: (error as Error).message, confirmedAt: null });
    }
  }, [refreshState]);

  const mute = useCallback(
    () => snapshot?.node2.muted
      ? runActuatorCommand(unmuteBuzzer, unmutedConfirmed, 'Actuator did not confirm sound was restored', setMuteState)
      : runActuatorCommand(muteBuzzer, mutedConfirmed, 'Actuator did not report a silenced buzzer', setMuteState),
    [runActuatorCommand, snapshot?.node2.muted],
  );

  const dismiss = useCallback(
    () => runActuatorCommand(dismissAlarm, dismissConfirmed, 'Actuator did not report a cleared alarm', setDismissState),
    [runActuatorCommand],
  );

  const value = useMemo<Session>(() => ({
    snapshot,
    connectionError,
    devices: toDevices(snapshot, names),
    alerts,
    muteState,
    dismissState,
    ackState,
    observedAt,
    ack,
    mute,
    dismiss,
  }), [snapshot, names, connectionError, alerts, muteState, dismissState, ackState, observedAt, ack, mute, dismiss]);

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}
