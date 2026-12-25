import { useEffect, useRef, useState } from 'react';
import { MonitorCog } from 'lucide-react';
import { api, type GpuChanges, type GpuClockKey, type GpuFanMode, type GpuState } from '../api';

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

const LEVELS = [
  { id: 'auto', label: 'Auto', hint: 'clocks down when idle' },
  { id: 'low', label: 'Low', hint: 'lowest clocks, always' },
  { id: 'high', label: 'High', hint: 'highest clocks, always' },
] as const;
const FAN_TEMPS = [40, 50, 60, 70, 80];
/** amdgpu's temperature sensors, by the names LACT gives them. */
const TEMP_NAMES: Record<string, string> = {
  edge: 'Edge',
  junction: 'Hotspot',
  mem: 'Memory temp',
  vrgfx: 'VRM core',
  vrsoc: 'VRM SoC',
};

const CLOCKS: { key: GpuClockKey; label: string }[] = [
  { key: 'core_clock', label: 'Highest core clock' },
  { key: 'memory_clock', label: 'Highest memory clock' },
  { key: 'voltage_offset', label: 'Voltage offset' },
];
const clockText = (key: GpuClockKey, value: number) =>
  key === 'voltage_offset' ? `${value > 0 ? '+' : value < 0 ? '−' : ''}${Math.abs(value)} mV` : `${value} MHz`;

/** "3D_FULL_SCREEN" → "3D full screen". */
const modeName = (name: string) => {
  const words = name.toLowerCase().replace(/_/g, ' ');
  return words.charAt(0).toUpperCase() + words.slice(1);
};
const gib = (bytes: number | null | undefined) => (bytes == null ? null : `${(bytes / 2 ** 30).toFixed(1)} GiB`);

/** The graphics card through LACT. Every change is put back by LACT after a few seconds unless
 *  it's kept, so a setting that hangs the screen undoes itself; this asks Keep or Undo. */
export function GpuCard({ onProfiles }: { onProfiles?: (names: string[] | null) => void }) {
  const [gpu, setGpu] = useState<GpuState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // Seconds until LACT puts the last change back, counted down here.
  const [pending, setPending] = useState(0);
  const [cap, setCap] = useState<number | null>(null);
  const [fanMode, setFanMode] = useState<GpuFanMode>('auto');
  const [fanSpeed, setFanSpeed] = useState(50);
  const [curve, setCurve] = useState<number[]>([30, 35, 50, 75, 100]);
  // Clock and voltage sliders moved but not applied yet.
  const [clocks, setClocks] = useState<Partial<Record<GpuClockKey, number>>>({});
  const [newProfile, setNewProfile] = useState('');
  const capTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const loaded = useRef(false);
  const waiting = useRef(false);

  const adopt = (s: GpuState) => {
    setGpu(s);
    // The time to keep a change ran out: LACT put it back, so the controls go back too.
    if (waiting.current && !s.pending_seconds) loaded.current = false;
    waiting.current = Boolean(s.pending_seconds);
    onProfiles?.(s.available ? (s.profiles?.names ?? []) : null);
    if (!loaded.current && s.available) {
      loaded.current = true;
      setCap(s.power_cap?.current ?? null);
      setClocks({});
      if (s.fan) {
        setFanMode(s.fan.mode);
        setFanSpeed(s.fan.static_percent);
        if (s.fan.curve.every((p) => p.percent != null)) setCurve(s.fan.curve.map((p) => p.percent as number));
      }
    }
    if (s.pending_seconds) setPending(Math.ceil(s.pending_seconds));
  };

  useEffect(() => {
    let cancelled = false;
    const load = () =>
      api
        .getGpu()
        .then((s) => !cancelled && (adopt(s), setError(null)))
        .catch((e) => !cancelled && setError(message(e)));
    void load();
    const timer = setInterval(load, 3000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, []);

  useEffect(() => {
    if (pending <= 0) return;
    const t = setTimeout(() => setPending((p) => p - 1), 1000);
    return () => clearTimeout(t);
  }, [pending]);

  const reload = async () => {
    loaded.current = false;
    adopt(await api.getGpu());
  };

  const send = async (changes: GpuChanges) => {
    setBusy(true);
    try {
      const { revert_in } = await api.setGpu(changes);
      setPending(Math.ceil(revert_in));
      setError(null);
      adopt(await api.getGpu());
    } catch (e) {
      setError(message(e));
      await reload().catch(() => undefined);
    } finally {
      setBusy(false);
    }
  };

  const confirm = async (keep: boolean) => {
    setBusy(true);
    try {
      loaded.current = false;
      adopt(await api.confirmGpu(keep));
      setPending(0);
      setError(null);
    } catch (e) {
      setError(message(e));
      setPending(0);
      await reload().catch(() => undefined);
    } finally {
      setBusy(false);
    }
  };

  const changeCap = (watts: number) => {
    setCap(watts);
    if (capTimer.current) clearTimeout(capTimer.current);
    capTimer.current = setTimeout(() => void send({ power_cap: watts }), 600);
  };

  const switchProfile = async (name: string | null) => {
    setBusy(true);
    try {
      loaded.current = false;
      adopt(await api.setGpuProfile(name));
      setError(null);
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  };

  const addProfile = async () => {
    const name = newProfile.trim();
    if (!name) return;
    setBusy(true);
    try {
      loaded.current = false;
      adopt(await api.createGpuProfile(name));
      setNewProfile('');
      setError(null);
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  };

  const offered = CLOCKS.flatMap(({ key, label }) => {
    const info = gpu?.clocks?.[key];
    return info ? [{ key, label, info, value: clocks[key] ?? info.current }] : [];
  });
  const moved = offered.filter(({ info, value }) => value !== info.current);
  const setClocksNow = offered.filter(({ info }) => info.set != null);
  const applyClocks = () =>
    // The card's own value is no setting at all, so LACT forgets the clock.
    void send(Object.fromEntries(moved.map(({ key, info, value }) => [key, value === info.default ? null : value])));
  const resetClocks = () => void send(Object.fromEntries(setClocksNow.map(({ key }) => [key, null])));

  const heading = (
    <div className="flex items-center gap-3">
      <MonitorCog size={16} className="text-acid" />
      <h3 id="gpu-heading" className="font-display font-bold uppercase tracking-widest text-sm">
        Graphics card
      </h3>
      {gpu?.available && <span className="ml-auto text-[10px] text-white/30 truncate">{gpu.name}</span>}
    </div>
  );

  if (!gpu || !gpu.available) {
    return (
      <section aria-labelledby="gpu-heading" className="glass-card p-6 space-y-4">
        {heading}
        {!gpu ? (
          <p className="text-xs text-white/40">{error ? `Can’t reach the backend: ${error}` : 'Loading…'}</p>
        ) : (
          <>
            <p className="text-xs text-white/50 leading-relaxed">
              The card’s power limit, clocks, power profile and fan are set through LACT, a GPU tool for Linux whose
              service runs as root. {gpu.error}
            </p>
            {gpu.enable && (
              <code className="block p-3 rounded-lg bg-surface border border-border text-[11px] text-acid font-mono select-all">
                {gpu.enable}
              </code>
            )}
            <p className="text-[10px] text-white/30">Run it in a terminal; this page picks it up within a few seconds.</p>
          </>
        )}
      </section>
    );
  }

  const stats = gpu.stats;
  const capInfo = gpu.power_cap;
  const temps = Object.entries(stats?.temps ?? {});
  const readings: [string, string | null][] = [
    ['Load', stats?.busy_percent != null ? `${stats.busy_percent}%` : null],
    ['Core', stats?.core_mhz != null ? `${stats.core_mhz} MHz` : null],
    ['Memory', stats?.memory_mhz != null ? `${stats.memory_mhz} MHz` : null],
    ['Voltage', stats?.core_mv != null ? `${stats.core_mv} mV` : null],
    ['Power', stats?.power_w != null ? `${Math.round(stats.power_w)} W` : null],
    ...temps.map(([k, v]) => [TEMP_NAMES[k] ?? k.charAt(0).toUpperCase() + k.slice(1), `${v}°C`] as [string, string]),
    ['Fan', gpu.fan?.rpm != null ? `${gpu.fan.rpm} RPM${gpu.fan.percent != null ? ` · ${gpu.fan.percent}%` : ''}` : null],
    ['VRAM', stats?.vram_total ? `${gib(stats.vram_used)} / ${gib(stats.vram_total)}` : null],
  ];
  const locked = busy || pending > 0;
  const level = gpu.performance_level ?? null;

  return (
    <section aria-labelledby="gpu-heading" className="glass-card p-6 space-y-6 @container">
      {heading}

      <dl className="grid grid-cols-2 @lg:grid-cols-3 gap-2 text-xs">
        {readings
          .filter(([, v]) => v)
          .map(([k, v]) => (
            <div key={k} className="flex justify-between gap-3 p-2.5 rounded-lg bg-surface border border-border">
              <dt className="text-white/40 font-bold uppercase tracking-widest text-[10px]">{k}</dt>
              <dd className="font-mono text-white/80 truncate">{v}</dd>
            </div>
          ))}
      </dl>

      {pending > 0 && (
        // Stays in view, as there are only seconds to answer and the controls run further down.
        <div
          role="alert"
          className="sticky top-2 z-20 p-3 rounded-lg border border-amber-400/40 bg-[color-mix(in_srgb,var(--color-amber-400)_12%,var(--color-surface))] shadow-lg shadow-black/40 space-y-2"
        >
          <p className="text-[11px] text-amber-200">
            Keep these settings? LACT puts them back in {pending} s unless you keep them.
          </p>
          <div className="flex gap-2">
            <button
              onClick={() => void confirm(true)}
              disabled={busy}
              className="px-3 py-1.5 rounded-md bg-acid text-black text-[11px] font-bold uppercase tracking-widest disabled:opacity-50"
            >
              Keep
            </button>
            <button
              onClick={() => void confirm(false)}
              disabled={busy}
              className="px-3 py-1.5 rounded-md border border-border text-white/70 text-[11px] font-bold uppercase tracking-widest disabled:opacity-50"
            >
              Undo
            </button>
          </div>
        </div>
      )}

      <div className="space-y-2">
        <label htmlFor="gpu-profile" className="text-[10px] font-bold uppercase tracking-widest text-white/40">
          GPU profile
        </label>
        <div className="flex gap-2">
          <select
            id="gpu-profile"
            value={gpu.profiles?.current ?? ''}
            disabled={locked}
            onChange={(e) => void switchProfile(e.target.value || null)}
            className="flex-1 bg-surface border border-border rounded-lg px-3 py-2 text-xs"
          >
            <option value="">Default</option>
            {gpu.profiles?.names.map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
          <input
            aria-label="New GPU profile name"
            placeholder="New profile"
            value={newProfile}
            maxLength={64}
            onChange={(e) => setNewProfile(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && void addProfile()}
            className="w-32 bg-surface border border-border rounded-lg px-3 py-2 text-xs"
          />
          <button
            onClick={() => void addProfile()}
            disabled={locked || !newProfile.trim()}
            className="px-3 rounded-lg border border-border text-[11px] font-bold uppercase tracking-widest text-white/60 disabled:opacity-40"
          >
            Add
          </button>
        </div>
        <p className="text-[10px] text-white/30 leading-relaxed">
          The settings below belong to this profile. Switching resets the card to its defaults, then applies the
          profile; app rules can switch it while a game runs.
        </p>
      </div>

      {capInfo?.max ? (
        <div className="space-y-2">
          <div className="flex justify-between">
            <label htmlFor="gpu-cap" className="text-[10px] font-bold uppercase tracking-widest text-white/40">
              Power limit
            </label>
            <span className="font-mono text-xs text-acid">{cap ?? capInfo.current} W</span>
          </div>
          <input
            id="gpu-cap"
            type="range"
            min={Math.max(capInfo.min ?? 0, 1)}
            max={capInfo.max}
            step={1}
            value={cap ?? capInfo.current ?? capInfo.max}
            disabled={locked}
            onChange={(e) => changeCap(Number(e.target.value))}
            className="w-full accent-[var(--color-acid)]"
          />
          <p className="text-[10px] text-white/30">
            Lower runs cooler and quieter. The most this card takes is {capInfo.max} W
            {capInfo.default ? `; its default is ${capInfo.default} W` : ''}.
          </p>
        </div>
      ) : null}

      <div className="grid grid-cols-2 gap-4">
        <div className="space-y-2">
          <label htmlFor="gpu-level" className="text-[10px] font-bold uppercase tracking-widest text-white/40">
            Performance level
          </label>
          <select
            id="gpu-level"
            value={LEVELS.some((l) => l.id === level) ? (level as string) : ''}
            disabled={locked}
            onChange={(e) => void send({ performance_level: e.target.value as 'auto' | 'low' | 'high' })}
            className="w-full bg-surface border border-border rounded-lg px-3 py-2 text-xs"
          >
            {!LEVELS.some((l) => l.id === level) && (
              <option value="">{level === 'manual' ? 'Manual: for the power profile' : (level ?? 'Unknown')}</option>
            )}
            {LEVELS.map((l) => (
              <option key={l.id} value={l.id}>
                {l.label}: {l.hint}
              </option>
            ))}
          </select>
          {level === 'high' && (
            <p className="text-[10px] text-amber-300 leading-relaxed">
              {gpu.level_set
                ? 'High keeps the card at its top clocks, even when idle. Auto lets it clock down.'
                : 'Something outside LACT forced High, so the card never clocks down. Auto lets it rest when idle.'}
            </p>
          )}
        </div>
        {gpu.power_profile && gpu.power_profile.modes.length > 0 && (
          <div className="space-y-2">
            <label htmlFor="gpu-power-profile" className="text-[10px] font-bold uppercase tracking-widest text-white/40">
              Power profile
            </label>
            <select
              id="gpu-power-profile"
              value={gpu.power_profile.active ?? ''}
              disabled={locked}
              onChange={(e) => void send({ power_profile: Number(e.target.value) })}
              className="w-full bg-surface border border-border rounded-lg px-3 py-2 text-xs"
            >
              {gpu.power_profile.modes.map((m) => (
                <option key={m.index} value={m.index}>
                  {modeName(m.name)}
                </option>
              ))}
            </select>
            <p className="text-[10px] text-white/30">
              The driver’s tuning for a kind of work. It only works on the Manual level, so picking one sets Manual;
              picking Auto, Low or High again clears it.
            </p>
          </div>
        )}
      </div>

      <fieldset className="space-y-3" disabled={locked}>
        <legend className="text-[10px] font-bold uppercase tracking-widest text-white/40">Fan</legend>
        <div role="group" aria-label="Fan control" className="grid grid-cols-3 gap-2">
          {(
            [
              ['auto', 'Automatic'],
              ['static', 'Fixed'],
              ['curve', 'Curve'],
            ] as [GpuFanMode, string][]
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              aria-pressed={fanMode === id}
              onClick={() => setFanMode(id)}
              className={`px-3 py-2 rounded-lg border text-[11px] font-bold uppercase tracking-widest ${
                fanMode === id ? 'border-acid bg-acid/10 text-acid' : 'border-border bg-surface text-white/50'
              }`}
            >
              {label}
            </button>
          ))}
        </div>
        {fanMode === 'static' && (
          <div className="flex items-center gap-3">
            <input
              type="range"
              aria-label="Fixed fan speed"
              min={20}
              max={100}
              value={fanSpeed}
              onChange={(e) => setFanSpeed(Number(e.target.value))}
              className="flex-1 accent-[var(--color-acid)]"
            />
            <span className="font-mono text-xs text-acid w-10 text-right">{fanSpeed}%</span>
          </div>
        )}
        {fanMode === 'curve' && (
          <div className="grid grid-cols-5 gap-2">
            {FAN_TEMPS.map((t, i) => (
              <label key={t} className="space-y-1 text-center">
                <span className="block text-[10px] text-white/40">{t}°C</span>
                <input
                  type="number"
                  aria-label={`Fan speed at ${t}°C`}
                  min={0}
                  max={100}
                  value={curve[i]}
                  onChange={(e) => setCurve((c) => c.map((v, j) => (j === i ? Number(e.target.value) : v)))}
                  className="w-full bg-surface border border-border rounded-lg px-2 py-1.5 text-xs text-center"
                />
              </label>
            ))}
          </div>
        )}
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={() =>
              void send({
                fan:
                  fanMode === 'auto'
                    ? { mode: 'auto' }
                    : fanMode === 'static'
                      ? { mode: 'static', percent: fanSpeed }
                      : { mode: 'curve', curve },
              })
            }
            className="px-3 py-1.5 rounded-md border border-acid/50 text-acid text-[11px] font-bold uppercase tracking-widest disabled:opacity-40"
          >
            Apply fan
          </button>
          <p className="text-[10px] text-white/30">
            {fanMode === 'auto'
              ? 'The card runs its own fan curve.'
              : fanMode === 'static'
                ? 'One speed, whatever the temperature.'
                : 'Speed by edge temperature, rising as it warms.'}
          </p>
        </div>
      </fieldset>

      {offered.length > 0 && (
        <fieldset className="space-y-4" disabled={locked}>
          <legend className="text-[10px] font-bold uppercase tracking-widest text-white/40">Clocks and voltage</legend>
          {offered.map(({ key, label, info, value }) => (
            <div key={key} className="space-y-2">
              <div className="flex justify-between">
                <label htmlFor={`gpu-${key}`} className="text-xs text-white/60">
                  {label}
                </label>
                <span className="font-mono text-xs text-acid">
                  {clockText(key, value)}
                  {info.default != null && value !== info.default && (
                    <span className="text-white/30"> · default {clockText(key, info.default)}</span>
                  )}
                </span>
              </div>
              <input
                id={`gpu-${key}`}
                type="range"
                min={info.min}
                max={info.max}
                step={1}
                value={value}
                aria-valuetext={clockText(key, value)}
                onChange={(e) => setClocks((c) => ({ ...c, [key]: Number(e.target.value) }))}
                className="w-full accent-[var(--color-acid)]"
              />
            </div>
          ))}
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={applyClocks}
              disabled={moved.length === 0}
              className="px-3 py-1.5 rounded-md border border-acid/50 text-acid text-[11px] font-bold uppercase tracking-widest disabled:opacity-40"
            >
              Apply clocks
            </button>
            {setClocksNow.length > 0 && (
              <button
                type="button"
                onClick={resetClocks}
                className="px-3 py-1.5 rounded-md border border-border text-white/70 text-[11px] font-bold uppercase tracking-widest disabled:opacity-50"
              >
                Back to default
              </button>
            )}
          </div>
          <p className="text-[10px] text-white/30 leading-relaxed">
            The card still picks its own speed, up to these clocks.
            {gpu.clocks?.voltage_offset
              ? ' A lower voltage runs cooler and can hold higher clocks; too low, and games crash. The Ctrl app never raises it.'
              : ''}
          </p>
          <p className="text-[10px] text-amber-300 leading-relaxed">
            The few seconds to keep a change only catch one that fails at once. Test it with a game, in a GPU profile of
            its own: what you keep is applied again at every start.
          </p>
        </fieldset>
      )}

      {!gpu.overdrive && (
        <p className="text-[10px] text-white/30 leading-relaxed">
          Overclocking is off in the amdgpu driver, so clock and voltage settings aren’t offered. Turning it on needs
          the kernel option {gpu.overdrive_option ?? 'amdgpu.ppfeaturemask'} and a restart; the README has the steps.
        </p>
      )}

      {error && (
        <p role="alert" className="text-[11px] text-red-300">
          {error}
        </p>
      )}
    </section>
  );
}
