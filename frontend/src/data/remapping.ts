import { useEffect, useSyncExternalStore } from 'react';
import { api, type Remapping } from '../api';

/**
 * The switch for all of the app's remapping, shared by the top bar, Customize and Game mode. The
 * backend keeps it (the panic combo turns it off too); this is the browser's copy.
 */
type State = { remapping: Remapping | null; busy: boolean; error: string | null };

let state: State = { remapping: null, busy: false, error: null };
let changes = 0; // an answer asked for before the last change is out of date
const listeners = new Set<() => void>();

const set = (next: Partial<State>) => {
  state = { ...state, ...next };
  listeners.forEach((l) => l());
};

/** Ask the backend again. While it can't answer, the last state it gave stays. */
export async function reloadRemapping(): Promise<void> {
  const asked = changes;
  try {
    const remapping = await api.getRemapping();
    if (asked === changes) set({ remapping });
  } catch {
    // The top bar already says when the backend is offline.
  }
}

export async function setRemapping(on: boolean): Promise<void> {
  changes += 1;
  set({ busy: true, error: null });
  try {
    const remapping = await api.setRemapping(on);
    changes += 1;
    set({ remapping });
  } catch (e) {
    set({ error: e instanceof Error ? e.message : String(e) });
    await reloadRemapping(); // it may have been done, but not saved
  } finally {
    set({ busy: false });
  }
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};

/** The switch as last heard (null until then), asking for it on first use. */
export function useRemapping(): State {
  const snapshot = useSyncExternalStore(subscribe, () => state);
  useEffect(() => {
    if (state.remapping === null) void reloadRemapping();
  }, []);
  return snapshot;
}
