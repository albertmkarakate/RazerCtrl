import { useEffect, useRef, useState } from 'react';
import { Fan } from 'lucide-react';
import { api, type ThermalModeState, type ThermalProfile } from '../api';

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

export const THERMAL_LABELS: Record<string, string> = {
  'low-power': 'Low power',
  cool: 'Cool',
  quiet: 'Quiet',
  balanced: 'Balanced',
  'balanced-performance': 'Balanced performance',
  performance: 'Performance',
  'max-power': 'Max power',
  custom: 'Custom',
};
const HINTS: Record<string, string> = {
  'low-power': 'The least power and fan noise.',
  cool: 'Keeps the case cool, with lower power limits.',
  quiet: 'Fans kept low; the firmware holds power back to stay quiet.',
  balanced: 'The firmware’s everyday mode.',
  'balanced-performance': 'More power, and fans that speed up sooner when there’s work.',
  performance: 'Full power, with the fans as fast as it takes.',
  'max-power': 'Everything the firmware allows, fans included.',
  custom: 'No mode is picked, so the fans follow the firmware’s own settings.',
};

/** The firmware's thermal mode (an Alienware's Quiet, Balanced…), set through the kernel's
 *  platform profile. Shown only when the firmware has one. Polls, since app rules change it.
 *  The mode picked here is kept: the backend puts it back at start if the firmware lost it. */
export function ThermalModeCard({ onChoices }: { onChoices?: (choices: ThermalProfile[] | null) => void }) {
  const [state, setState] = useState<ThermalModeState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const report = useRef(onChoices);
  report.current = onChoices;

  const adopt = (s: ThermalModeState) => {
    setState(s);
    report.current?.(s.available ? (s.choices ?? []) : null);
  };

  useEffect(() => {
    let cancelled = false;
    const load = () =>
      api
        .getThermalMode()
        .then((s) => !cancelled && (adopt(s), setError(null)))
        .catch((e) => !cancelled && setError(message(e)));
    void load();
    const timer = setInterval(load, 5000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, []);

  const choose = async (profile: ThermalProfile) => {
    setBusy(true);
    try {
      adopt(await api.setThermalMode(profile));
      setError(null);
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  };

  if (!state?.available) return null;
  const choices = state.choices ?? [];
  const current = state.profile ?? '';
  const columns = choices.length === 1 ? 'grid-cols-1' : choices.length === 3 ? 'grid-cols-3' : 'grid-cols-2';

  return (
    <section aria-labelledby="thermal-mode-heading" className="glass-card p-6 space-y-5">
      <div className="flex items-center gap-3">
        <Fan size={16} className="text-acid" />
        <h3 id="thermal-mode-heading" className="font-display font-bold uppercase tracking-widest text-sm">
          Thermal mode
        </h3>
        {state.driver && <span className="ml-auto text-[10px] text-white/30">{state.driver}</span>}
      </div>
      <div role="group" aria-label="Thermal mode" className={`grid ${columns} gap-2`}>
        {choices.map((p) => (
          <button
            key={p}
            aria-pressed={current === p}
            disabled={busy || !state.writable}
            onClick={() => void choose(p)}
            className={`px-3 py-2.5 rounded-lg border text-[11px] font-bold uppercase tracking-widest transition-colors disabled:opacity-50 ${
              current === p ? 'border-acid bg-acid/10 text-acid' : 'border-border bg-surface text-white/50 hover:text-white/80'
            }`}
          >
            {THERMAL_LABELS[p] ?? p}
          </button>
        ))}
      </div>
      <p className="text-[11px] text-white/40 leading-relaxed">
        {!choices.includes(current as ThermalProfile) && current
          ? `Now ${THERMAL_LABELS[current] ?? current}. ${HINTS[current] ?? 'A mode of the firmware’s own.'} Picking a mode here replaces it.`
          : HINTS[current]}{' '}
        The firmware’s own fan and power settings, apart from the power mode. App rules can switch it while a game runs.
      </p>
      {state.writable && (
        <p className="text-[11px] text-white/40 leading-relaxed">
          {state.remembered ? `Kept: ${THERMAL_LABELS[state.remembered] ?? state.remembered}.` : 'The mode you pick here is kept.'}{' '}
          If the firmware goes back to Custom, as it can after a restart, the Ctrl app puts it back when it starts.
        </p>
      )}
      {!state.writable && state.command && (
        <div className="space-y-2">
          <p className="text-[11px] text-amber-300 leading-relaxed">
            Only root can change it now. This lets the input group change it (you need to be in that group):
          </p>
          <code className="block p-3 rounded-lg bg-surface border border-border text-[11px] text-acid font-mono break-all select-all">
            {state.command}
          </code>
        </div>
      )}
      {error && (
        <p role="alert" className="text-[11px] text-red-300">
          {error}
        </p>
      )}
    </section>
  );
}
