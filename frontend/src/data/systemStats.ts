import { useEffect, useSyncExternalStore } from 'react';
import { api, type SystemStats } from '../api';

/**
 * Live system readings, polled every few seconds while something shows them, with a short
 * history for sparklines. Polling stops when nothing is listening.
 */
export const POLL_MS = 3000;
const HISTORY = 120; // six minutes

export type Sample = { t: number; cpu: number | null; gpu: number | null; memory: number | null };
type State = { stats: SystemStats | null; error: string | null; history: Sample[] };

let state: State = { stats: null, error: null, history: [] };
const listeners = new Set<() => void>();
let users = 0;
let timer: number | undefined;

const set = (next: Partial<State>) => {
  state = { ...state, ...next };
  listeners.forEach((l) => l());
};

async function poll() {
  try {
    const stats = await api.getSystemStats();
    const now = Date.now();
    const last = state.history[state.history.length - 1];
    // After a pause (the dashboard was closed), start a fresh line rather than join the gap.
    const history = last && now - last.t > POLL_MS * 4 ? [] : state.history;
    const sample: Sample = {
      t: now,
      cpu: stats.cpu?.temp ?? stats.cpu?.load ?? null,
      gpu: stats.gpus?.[0]?.temp ?? null,
      memory: stats.memory ? (100 * stats.memory.used) / stats.memory.total : null,
    };
    set({ stats, error: null, history: [...history, sample].slice(-HISTORY) });
  } catch (e) {
    set({ error: e instanceof Error ? e.message : String(e) });
  }
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};

export function useSystemStats(): State {
  const snapshot = useSyncExternalStore(subscribe, () => state);
  useEffect(() => {
    users += 1;
    if (users === 1) {
      void poll();
      timer = window.setInterval(() => void poll(), POLL_MS);
    }
    return () => {
      users -= 1;
      if (users === 0) window.clearInterval(timer);
    };
  }, []);
  return snapshot;
}
