import { useCallback, useEffect, useState } from 'react';
import { api, type ControllerSettings as Settings, type DeviceCapabilities } from '../api';

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));
// While a change is on its way, how often to look whether the controller has it.
const PENDING_POLL_MS = 1500;

const selectClass =
  'bg-surface border border-border rounded-lg px-2 py-1.5 text-xs text-white/80 outline-none focus:border-acid/50 disabled:opacity-40';
const sleepLabel = (m: number) => (m === 0 ? 'Never' : `After ${m} min`);

/** A controller's own settings (the GameSir T4 Kaleid's), on its Performance tab: how often it
 * reports to the PC, how hard it rumbles, and when its lights sleep. The controller keeps them,
 * and saving them takes it out of XInput mode for about two seconds. */
export function ControllerSettings({
  serial,
  caps,
  initial,
}: {
  serial: string;
  caps: DeviceCapabilities;
  initial: Settings | undefined;
}) {
  const [settings, setSettings] = useState<Settings | null>(initial ?? null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const reload = useCallback(async () => {
    try {
      const state = await api.getDeviceState(serial);
      if (state.controller) setSettings(state.controller);
    } catch (e) {
      setError(message(e));
    }
  }, [serial]);

  useEffect(() => setSettings(initial ?? null), [initial]);

  // Follow a change until the controller has it.
  const pending = !!settings?.pending;
  useEffect(() => {
    if (!pending) return;
    const timer = window.setInterval(() => void reload(), PENDING_POLL_MS);
    return () => window.clearInterval(timer);
  }, [pending, reload]);

  const change = async (data: { report_rate?: number; rumble?: [number, number]; lights_off?: number }) => {
    setBusy(true);
    try {
      await api.setControllerSettings({ serial, ...data });
      setError(null);
      await reload();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  };
  const read = async () => {
    setBusy(true);
    try {
      await api.readControllerSettings(serial);
      setError(null);
      await reload();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  };

  const rates = caps.report_rates ?? [];
  const levels = caps.rumble_levels ?? [];
  const sleeps = caps.lights_off_minutes ?? [];
  const rumble = settings?.rumble ?? null;

  return (
    <section aria-label="Controller settings" className="space-y-8">
      <div className="space-y-4">
        <h3 className="text-xs font-bold uppercase tracking-widest text-white/60">Report rate</h3>
        <div role="group" aria-label="Report rate" className="grid grid-cols-3 gap-2">
          {rates.map((rate) => (
            <button
              key={rate}
              aria-pressed={settings?.report_rate === rate}
              disabled={busy}
              onClick={() => void change({ report_rate: rate })}
              className={`py-2 rounded-lg border text-[10px] font-bold font-mono transition-all disabled:opacity-50 ${settings?.report_rate === rate ? 'bg-acid/10 border-acid text-acid' : 'bg-surface border-border text-white/40 hover:border-white/20'}`}
            >
              {rate} Hz
            </button>
          ))}
        </div>
        <p className="text-[10px] text-white/30 leading-relaxed">
          How often the controller tells the PC what you're pressing: 1000 Hz is every millisecond, 250 Hz every four.
        </p>
      </div>

      <div className="pt-8 border-t border-border space-y-4">
        <h3 className="text-xs font-bold uppercase tracking-widest text-white/60">Rumble and lights</h3>
        <div className="grid grid-cols-[auto_1fr] items-center gap-x-4 gap-y-3 text-xs">
          {(['Left', 'Right'] as const).map((side, i) => (
            <label key={side} className="contents">
              <span className="text-white/50">{side} rumble</span>
              <select
                value={rumble ? rumble[i] : ''}
                disabled={busy}
                onChange={(e) => {
                  const next: [number, number] = rumble ? [...rumble] : [levels[0], levels[0]];
                  next[i] = Number(e.target.value);
                  void change({ rumble: next });
                }}
                className={`${selectClass} justify-self-start`}
              >
                {!rumble && <option value="">Unknown</option>}
                {levels.map((l) => (
                  <option key={l} value={l}>
                    {l}%
                  </option>
                ))}
              </select>
            </label>
          ))}
          <label className="contents">
            <span className="text-white/50">Lights sleep</span>
            <select
              value={settings?.lights_off ?? ''}
              disabled={busy}
              onChange={(e) => void change({ lights_off: Number(e.target.value) })}
              className={`${selectClass} justify-self-start`}
            >
              {settings?.lights_off == null && <option value="">Unknown</option>}
              {sleeps.map((m) => (
                <option key={m} value={m}>
                  {sleepLabel(m)}
                </option>
              ))}
            </select>
          </label>
        </div>
        <p className="text-[10px] text-white/30 leading-relaxed">
          The lights sleep after this long without use. Rumble can't be switched off here: the Ctrl app reaches the
          controller's settings by rumbling it.
        </p>
      </div>

      <div className="pt-8 border-t border-border space-y-3">
        <p role="status" className={`text-[11px] leading-relaxed ${settings?.status === 'error' ? 'text-amber-300/80' : 'text-white/40'}`}>
          {settings?.pending
            ? 'Saving to the controller. It disconnects for about two seconds.'
            : settings?.status === 'error'
              ? "The last change didn't reach the controller. Change a setting again to retry."
              : settings?.known
                ? 'The controller keeps these itself, on any PC or console.'
                : "The Ctrl app hasn't read these from the controller yet."}
        </p>
        {!settings?.known && !settings?.pending && (
          <button
            disabled={busy}
            onClick={() => void read()}
            className="px-3 py-1.5 rounded-lg border border-border text-[10px] font-bold uppercase tracking-widest text-white/60 hover:text-white hover:border-white/20 disabled:opacity-40"
          >
            Read from the controller
          </button>
        )}
        <p className="text-[10px] text-white/30 leading-relaxed">
          Each change takes the controller out of XInput mode for about two seconds while it's saved, so don't change
          these mid-game.
        </p>
        {error && (
          <p role="alert" className="text-[11px] text-red-300">
            {error}
          </p>
        )}
      </div>
    </section>
  );
}
