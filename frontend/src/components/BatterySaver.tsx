import { useCallback, useEffect, useState } from 'react';
import { BatteryLow, Check } from 'lucide-react';
import { api, type BatteryRule, type BatteryStatus } from '../api';
import { useProfiles } from '../data/profiles';
import { Switch } from './Switch';

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));
const POLL_MS = 30_000;
const LEVELS = Array.from({ length: 16 }, (_, i) => 5 + i * 5); // 5% to 80%
const BRIGHTNESS = [0, 10, 25, 50];
const SLEEP = [60, 120, 180, 300];
const sleepLabel = (s: number) => `${s / 60} min`;
const time = (iso?: string) =>
  iso ? new Date(iso).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' }) : '';

const selectClass =
  'bg-surface border border-border rounded-lg px-2 py-1.5 text-xs text-white/80 outline-none focus:border-acid/50 disabled:opacity-40';

/** What the saver does when switched on with nothing picked: the slowest polling, lights off. */
function startingSaver(rule: BatteryRule, pollRates: number[], hasLights: boolean, hasSleep: boolean): BatteryRule['saver'] {
  const s = rule.saver;
  if (s.poll_rate != null || s.brightness != null || s.idle_time != null || s.profile) return s;
  return {
    poll_rate: pollRates.length > 1 ? Math.min(...pollRates) : null,
    brightness: hasLights ? 0 : null,
    idle_time: hasSleep ? 120 : null,
    profile: null,
  };
}

/** The status line: on since when and what it did, or when it last ended. */
function describe(status: BatteryStatus) {
  if (status.active) {
    const did = status.done?.length ? `: ${status.done.join(', ')}` : '';
    return `On since the battery reached ${status.level}%${status.since ? ` at ${time(status.since)}` : ''}${did}.`;
  }
  const now = status.battery != null ? `Battery ${status.battery}%${status.charging ? ', charging' : ''}.` : '';
  if (status.ended) return `Off. It ended at ${time(status.ended)} (${status.reason}). ${now}`;
  return `Off. ${now}`;
}

/** A wireless mouse's battery saver, on its Performance tab: lowers its polling rate, lights and
 * sleep timer (or applies a profile) when the battery runs low, and puts them back once it's
 * charged. The backend checks every minute, with the app closed too. */
export function BatterySaver({
  serial,
  pollRates,
  hasLights,
  hasSleep,
}: {
  serial: string;
  pollRates: number[];
  hasLights: boolean;
  hasSleep: boolean;
}) {
  const [rule, setRule] = useState<BatteryRule | null>(null);
  const [status, setStatus] = useState<BatteryStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { profiles } = useProfiles();
  const names = (profiles ?? []).map((p) => p.name);

  const load = useCallback(async () => {
    try {
      const r = await api.getBatteryRule(serial);
      setRule(r.rule);
      setStatus(r.status);
    } catch (e) {
      setError(message(e));
    }
  }, [serial]);

  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(), POLL_MS);
    return () => window.clearInterval(timer);
  }, [load]);

  if (!rule || !status) {
    return error ? <p className="text-[11px] text-red-300">Can't load the battery saver: {error}</p> : null;
  }

  const save = async (next: BatteryRule) => {
    const previous = rule;
    setRule(next);
    setBusy(true);
    try {
      const r = await api.putBatteryRule(serial, next);
      setRule(r.rule);
      setStatus(r.status);
      setError(null);
    } catch (e) {
      setRule(previous);
      setError(message(e));
    } finally {
      setBusy(false);
    }
  };
  const saver = (change: Partial<BatteryRule['saver']>) => void save({ ...rule, saver: { ...rule.saver, ...change } });
  const lowerRates = pollRates.filter((r) => r < Math.max(...pollRates));
  const off = !rule.enabled;

  return (
    <section aria-label="Battery saver" className="pt-8 border-t border-border space-y-5">
      <div className="flex items-start gap-3">
        <BatteryLow size={16} className={rule.enabled ? 'text-acid mt-0.5' : 'text-white/30 mt-0.5'} />
        <div className="flex-1">
          <h3 className="text-xs font-bold uppercase tracking-widest text-white/60">Battery saver</h3>
          <p className="text-[10px] text-white/30 leading-relaxed mt-1">
            When the battery runs low, the Ctrl app turns these down, and puts them back once it's charged. It checks every
            minute, with the app's window closed too.
          </p>
        </div>
        <Switch
          on={rule.enabled}
          label="Battery saver"
          disabled={busy}
          onChange={(v) => void save({ ...rule, enabled: v, saver: v ? startingSaver(rule, pollRates, hasLights, hasSleep) : rule.saver })}
        />
      </div>

      <div className={`space-y-4 text-xs ${off ? 'opacity-50' : ''}`}>
        <div className="flex flex-wrap items-center gap-2">
          <label htmlFor={`bs-low-${serial}`} className="text-white/50 w-16 shrink-0">
            Starts at
          </label>
          <select
            id={`bs-low-${serial}`}
            value={rule.low}
            disabled={busy}
            onChange={(e) => {
              const low = Number(e.target.value);
              void save({ ...rule, low, high: Math.max(rule.high, low + 10) });
            }}
            className={selectClass}
          >
            {LEVELS.map((l) => (
              <option key={l} value={l}>
                {l}% or lower
              </option>
            ))}
          </select>
          <span className="text-white/40">on battery</span>
        </div>

        <div className="space-y-2">
          <p className="text-white/50">While it's on</p>
          <div className="flex flex-col gap-2 pl-4">
            {lowerRates.length > 0 && (
              <span className="flex items-center gap-2">
                <input
                  type="checkbox"
                  id={`bs-poll-${serial}`}
                  checked={rule.saver.poll_rate != null}
                  disabled={busy}
                  onChange={(e) => saver({ poll_rate: e.target.checked ? Math.min(...lowerRates) : null })}
                  className="h-3.5 w-3.5 accent-[var(--color-acid)]"
                />
                <label htmlFor={`bs-poll-${serial}`} className="text-white/60">
                  Polling
                </label>
                <select
                  aria-label="Polling rate while saving"
                  value={rule.saver.poll_rate ?? Math.min(...lowerRates)}
                  disabled={busy || rule.saver.poll_rate == null}
                  onChange={(e) => saver({ poll_rate: Number(e.target.value) })}
                  className={selectClass}
                >
                  {lowerRates.map((r) => (
                    <option key={r} value={r}>
                      {r} Hz
                    </option>
                  ))}
                </select>
              </span>
            )}
            {hasLights && (
              <span className="flex items-center gap-2">
                <input
                  type="checkbox"
                  id={`bs-lights-${serial}`}
                  checked={rule.saver.brightness != null}
                  disabled={busy}
                  onChange={(e) => saver({ brightness: e.target.checked ? 0 : null })}
                  className="h-3.5 w-3.5 accent-[var(--color-acid)]"
                />
                <label htmlFor={`bs-lights-${serial}`} className="text-white/60">
                  Lights
                </label>
                <select
                  aria-label="Lights while saving"
                  value={rule.saver.brightness ?? 0}
                  disabled={busy || rule.saver.brightness == null}
                  onChange={(e) => saver({ brightness: Number(e.target.value) })}
                  className={selectClass}
                >
                  {BRIGHTNESS.map((b) => (
                    <option key={b} value={b}>
                      {b === 0 ? 'Off' : `${b}%`}
                    </option>
                  ))}
                </select>
              </span>
            )}
            {hasSleep && (
              <span className="flex items-center gap-2">
                <input
                  type="checkbox"
                  id={`bs-sleep-${serial}`}
                  checked={rule.saver.idle_time != null}
                  disabled={busy}
                  onChange={(e) => saver({ idle_time: e.target.checked ? 120 : null })}
                  className="h-3.5 w-3.5 accent-[var(--color-acid)]"
                />
                <label htmlFor={`bs-sleep-${serial}`} className="text-white/60">
                  Sleep after
                </label>
                <select
                  aria-label="Sleep timer while saving"
                  value={rule.saver.idle_time ?? 120}
                  disabled={busy || rule.saver.idle_time == null}
                  onChange={(e) => saver({ idle_time: Number(e.target.value) })}
                  className={selectClass}
                >
                  {SLEEP.map((s) => (
                    <option key={s} value={s}>
                      {sleepLabel(s)}
                    </option>
                  ))}
                </select>
              </span>
            )}
            <span className="flex items-center gap-2">
              <label htmlFor={`bs-profile-${serial}`} className="text-white/60">
                Profile
              </label>
              <select
                id={`bs-profile-${serial}`}
                value={rule.saver.profile ?? ''}
                disabled={busy}
                onChange={(e) => saver({ profile: e.target.value || null })}
                className={selectClass}
              >
                <option value="">None</option>
                {names.map((n) => (
                  <option key={n} value={n}>
                    {n}
                  </option>
                ))}
              </select>
            </span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <label htmlFor={`bs-high-${serial}`} className="text-white/50 w-16 shrink-0">
            Ends
          </label>
          <select
            id={`bs-high-${serial}`}
            value={rule.high}
            disabled={busy}
            onChange={(e) => void save({ ...rule, high: Number(e.target.value) })}
            className={selectClass}
          >
            {LEVELS.concat([85, 90, 95])
              .filter((l) => l >= rule.low + 10)
              .map((l) => (
                <option key={l} value={l}>
                  above {l}%
                </option>
              ))}
          </select>
          <span className="text-white/40">or when charging, and</span>
          <select
            aria-label="When it ends"
            value={rule.back_profile ?? ''}
            disabled={busy}
            onChange={(e) => void save({ ...rule, back_profile: e.target.value || null })}
            className={selectClass}
          >
            <option value="">puts back what it changed</option>
            {names.map((n) => (
              <option key={n} value={n}>
                applies {n}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div role="status" className={`flex items-start gap-2 text-[11px] leading-relaxed ${status.active ? 'text-acid' : 'text-white/40'}`}>
        {status.active && <Check size={12} className="mt-0.5 shrink-0" />}
        <span>{describe(status)}</span>
      </div>
      {status.problems?.map((p) => (
        <p key={p} className="text-[11px] text-amber-300/80">
          {p}
        </p>
      ))}
      {error && (
        <p role="alert" className="text-[11px] text-red-300">
          {error}
        </p>
      )}
    </section>
  );
}
