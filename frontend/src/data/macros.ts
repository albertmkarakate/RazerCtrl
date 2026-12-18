import { useEffect, useSyncExternalStore } from 'react';
import { api, type Macro, type MacroRepeat, type MacroStep } from '../api';

/**
 * Saved macros, shared by the Macros page, the binding picker and binding labels.
 * The backend keeps them; this is the browser's copy, refreshed after every change.
 */
type State = { macros: Macro[] | null; error: string | null };

let state: State = { macros: null, error: null };
let loading: Promise<void> | null = null;
const listeners = new Set<() => void>();

const set = (next: Partial<State>) => {
  state = { ...state, ...next };
  listeners.forEach((l) => l());
};

export function reloadMacros(): Promise<void> {
  loading ??= api
    .listMacros()
    .then((macros) => set({ macros, error: null }))
    .catch((e) => set({ macros: state.macros ?? [], error: e instanceof Error ? e.message : String(e) }))
    .finally(() => {
      loading = null;
    });
  return loading;
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};

/** The saved macros (null until loaded), loading them on first use. */
export function useMacros(): State {
  const snapshot = useSyncExternalStore(subscribe, () => state);
  useEffect(() => {
    if (state.macros === null) void reloadMacros();
  }, []);
  return snapshot;
}

export const macroById = (id: string) => state.macros?.find((m) => m.id === id);
export const macrosLoaded = () => state.macros !== null;

export const REPEAT_LABELS: Record<MacroRepeat, string> = {
  once: 'Play once',
  while_held: 'Repeat while held',
  toggle: 'Press to start, press again to stop',
};

export const isPause = (step: MacroStep): step is { delay: number } => 'delay' in step;

export function formatMs(ms: number): string {
  return ms >= 1000 ? `${(ms / 1000).toFixed(ms % 1000 ? 2 : 0)} s` : `${ms} ms`;
}

/** "4 keys · 120 ms" */
export function macroSummary(steps: MacroStep[]): string {
  const presses = steps.filter((s) => !isPause(s) && s.down).length;
  const time = steps.reduce((t, s) => t + (isPause(s) ? s.delay : 0), 0);
  return `${presses} ${presses === 1 ? 'press' : 'presses'} · ${formatMs(time)}`;
}
