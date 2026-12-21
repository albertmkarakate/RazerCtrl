import { useEffect, useState } from 'react';
import { Gauge } from 'lucide-react';
import { api, type PowerModeState, type PowerProfile } from '../api';

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

export const POWER_LABELS: Record<PowerProfile, string> = {
  'power-saver': 'Power saver',
  balanced: 'Balanced',
  performance: 'Performance',
};
const HINTS: Record<PowerProfile, string> = {
  'power-saver': 'Quieter and cooler; the CPU prefers saving power.',
  balanced: 'The CPU speeds up when there’s work and saves power when idle.',
  performance: 'The CPU prefers speed, at the cost of power and heat.',
};

/** The computer's power mode (power-profiles-daemon, as KDE's power applet sets it) and what the
 *  CPU is set to. Polls every 5 s, since games and app rules hold modes too. */
export function PowerModeCard() {
  const [state, setState] = useState<PowerModeState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    const load = () =>
      api
        .getPowerMode()
        .then((s) => !cancelled && (setState(s), setError(null)))
        .catch((e) => !cancelled && setError(message(e)));
    void load();
    const timer = setInterval(load, 5000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, []);

  const choose = async (profile: PowerProfile) => {
    setBusy(true);
    try {
      setState(await api.setPowerMode(profile));
      setError(null);
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  };

  const cpu = state?.cpu;
  const rows: [string, string | null][] = cpu
    ? [
        ['Driver', cpu.driver ? `${cpu.driver}${cpu.mode ? ` (${cpu.mode})` : ''}` : null],
        ['Governor', cpu.governor],
        ['Energy preference', cpu.epp],
        ['Boost', cpu.boost == null ? null : cpu.boost ? 'On' : 'Off'],
        ['Top clock', cpu.max_mhz ? `${cpu.max_mhz.toLocaleString()} MHz` : null],
      ]
    : [];

  return (
    <section aria-labelledby="power-mode-heading" className="glass-card p-6 space-y-5">
      <div className="flex items-center gap-3">
        <Gauge size={16} className="text-acid" />
        <h3 id="power-mode-heading" className="font-display font-bold uppercase tracking-widest text-sm">
          Power mode
        </h3>
      </div>
      {!state ? (
        <p className="text-xs text-white/40">{error ? `Can’t read the power mode: ${error}` : 'Loading…'}</p>
      ) : !state.available ? (
        <p className="text-xs text-white/40 leading-relaxed">
          {state.error}. The power mode comes from power-profiles-daemon, which KDE and GNOME use for theirs.
        </p>
      ) : (
        <>
          <div role="group" aria-label="Power mode" className="grid grid-cols-3 gap-2">
            {(['power-saver', 'balanced', 'performance'] as PowerProfile[])
              .filter((p) => state.choices.includes(p))
              .map((p) => (
                <button
                  key={p}
                  aria-pressed={state.profile === p}
                  disabled={busy}
                  onClick={() => void choose(p)}
                  className={`px-3 py-2.5 rounded-lg border text-[11px] font-bold uppercase tracking-widest transition-colors disabled:opacity-50 ${
                    state.profile === p
                      ? 'border-acid bg-acid/10 text-acid'
                      : 'border-border bg-surface text-white/50 hover:text-white/80'
                  }`}
                >
                  {POWER_LABELS[p]}
                </button>
              ))}
          </div>
          <p className="text-[11px] text-white/40 leading-relaxed">
            {state.profile ? HINTS[state.profile] : null} The same modes as the power applet in your panel.
          </p>
          {state.holds.length > 0 && (
            <div className="space-y-1">
              {state.holds.map((h, i) => (
                <p key={i} className="text-[11px] text-amber-300">
                  Held at {POWER_LABELS[h.profile] ?? h.profile} by {h.reason || h.app}.
                </p>
              ))}
              <p className="text-[10px] text-white/30">Choosing a mode here ends these holds.</p>
            </div>
          )}
          {state.degraded && (
            <p className="text-[11px] text-amber-300">Performance is held back: {state.degraded.replace(/-/g, ' ')}.</p>
          )}
        </>
      )}
      {state && rows.some(([, v]) => v) && (
        <dl className="grid grid-cols-2 gap-2 text-xs">
          {rows
            .filter(([, v]) => v)
            .map(([k, v]) => (
              <div key={k} className="flex justify-between gap-3 p-2.5 rounded-lg bg-surface border border-border">
                <dt className="text-white/40 font-bold uppercase tracking-widest text-[10px]">{k}</dt>
                <dd className="font-mono text-white/80 truncate">{v}</dd>
              </div>
            ))}
        </dl>
      )}
      {state && error && (
        <p role="alert" className="text-[11px] text-red-300">
          {error}
        </p>
      )}
    </section>
  );
}
