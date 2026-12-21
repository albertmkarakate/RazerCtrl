import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { AlertTriangle, Check, FileUp, Headphones, Loader2, Merge, Plus, SlidersHorizontal, Trash2, X } from 'lucide-react';
import { api, type AudioDevice, type EffectsChange, type SoundEffectsState } from '../api';
import { Switch } from './Switch';

const POLL_MS = 5000;
/** After a change, polls wait this long so they don't undo what you're dragging. */
const HOLD_MS = 1500;
/** Band changes are sent this long after the slider stops moving (they go live, no restart). */
const SEND_MS = 120;
const MAX_HRIR_BYTES = 8 * 2 ** 20;

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));
const bandLabel = (hz: number) => (hz >= 1000 ? `${hz / 1000}k` : String(hz));
const signed = (db: number) => `${db > 0 ? '+' : db < 0 ? '−' : ''}${Math.abs(db).toFixed(Number.isInteger(db) ? 0 : 1)}`;
const STRENGTH: Record<string, string> = { light: 'Light', medium: 'Medium', strong: 'Strong' };

/** A file's contents as base64, for the JSON upload. */
async function base64(file: File) {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let text = '';
  for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(text);
}

function EffectCard({
  title,
  icon,
  on,
  onToggle,
  disabled,
  summary,
  children,
}: {
  title: string;
  icon: ReactNode;
  on: boolean;
  onToggle: (on: boolean) => void;
  disabled: boolean;
  summary: ReactNode;
  children?: ReactNode;
}) {
  return (
    <section aria-label={title} className={`glass-card p-6 space-y-4 transition-colors ${on ? 'border-acid/20' : ''}`}>
      <div className="flex items-start gap-3">
        <span className={on ? 'text-acid' : 'text-white/30'}>{icon}</span>
        <div className="flex-1 min-w-0">
          <h3 className="text-xs font-bold uppercase tracking-widest text-white/80">{title}</h3>
          <p className="text-[11px] text-white/40 leading-relaxed mt-1">{summary}</p>
        </div>
        <Switch on={on} label={title} disabled={disabled} onChange={onToggle} />
      </div>
      {children}
    </section>
  );
}

const selectClass =
  'bg-surface border border-border rounded-lg px-3 py-2 text-xs text-white/80 outline-none focus:border-acid/50 disabled:opacity-40 min-w-0';
const smallButton =
  'flex items-center gap-1.5 rounded-md border border-white/10 px-3 py-1.5 text-[10px] font-bold uppercase tracking-widest text-white/50 hover:text-acid hover:border-acid/40 transition disabled:opacity-30';

/** Ctrl's own effects: 7.1 surround for headphones, a 10-band equalizer with headphone correction,
 * and crossfeed. They run in PipeWire as the user service razerctrl-sound, so they keep working
 * with the app closed. */
export function SoundEffectsPanel({ outputs }: { outputs: AudioDevice[] | null }) {
  const [state, setState] = useState<SoundEffectsState | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [gains, setGains] = useState<number[] | null>(null);
  const [presetName, setPresetName] = useState('');
  const hold = useRef(0);
  const seq = useRef(0);
  const sendTimer = useRef<number | undefined>(undefined);
  const hrirInput = useRef<HTMLInputElement>(null);
  const eqInput = useRef<HTMLInputElement>(null);

  const load = useCallback(async (force = false) => {
    if (!force && Date.now() < hold.current) return;
    const mine = seq.current;
    try {
      const next = await api.getEffects();
      if (mine === seq.current && (force || Date.now() >= hold.current)) setState(next);
      setLoadError(null);
    } catch (e) {
      setLoadError(message(e));
    }
  }, []);

  useEffect(() => {
    void load(true);
    const timer = window.setInterval(() => void load(), POLL_MS);
    return () => {
      window.clearInterval(timer);
      window.clearTimeout(sendTimer.current);
    };
  }, [load]);

  /** Runs a change; `label` says what's happening while it does (starting the chain takes a moment). */
  const run = useCallback(
    async (call: () => Promise<SoundEffectsState>, label: string | null = null) => {
      hold.current = Date.now() + HOLD_MS;
      const mine = ++seq.current;
      if (label) setBusy(label);
      try {
        const next = await call();
        if (mine === seq.current) {
          setState(next);
          setGains(null);
        }
        setProblem(null);
        return true;
      } catch (e) {
        setProblem(message(e));
        seq.current++;
        void load(true);
        return false;
      } finally {
        if (label) setBusy(null);
      }
    },
    [load],
  );

  const change = (c: EffectsChange, label = 'Applying…') => run(() => api.changeEffects(c), label);

  const moveBand = (index: number, value: number) => {
    if (!state) return;
    const next = [...(gains ?? state.eq.gains)];
    next[index] = value;
    setGains(next);
    hold.current = Date.now() + HOLD_MS;
    window.clearTimeout(sendTimer.current);
    sendTimer.current = window.setTimeout(() => void run(() => api.changeEffects({ eq: { gains: next } })), SEND_MS);
  };

  const pickHrir = async (file: File) => {
    if (file.size > MAX_HRIR_BYTES) return setProblem('That file is over 8 MB. HeSuVi files are usually under 2 MB.');
    await run(async () => api.addHrir(file.name, await base64(file)), 'Adding…');
  };

  const pickCorrection = async (file: File) => {
    const name = file.name.replace(/\s*ParametricEQ\.txt$/i, '').replace(/\.txt$/i, '');
    await run(async () => api.setCorrection(name, await file.text()), 'Loading…');
  };

  if (!state) {
    return loadError ? (
      <div className="glass-card p-6 text-sm text-white/50">Can't load the sound effects: {loadError}</div>
    ) : (
      <div className="grid grid-cols-1 @5xl:grid-cols-2 gap-6">
        {[0, 1, 2].map((i) => (
          <div key={i} className="glass-card h-48 animate-pulse" />
        ))}
      </div>
    );
  }

  if (!state.available) {
    return (
      <div className="glass-card p-6 space-y-3 max-w-2xl">
        <div className="flex items-center gap-2 text-amber-300">
          <AlertTriangle size={16} />
          <h3 className="text-xs font-bold uppercase tracking-widest">Sound effects aren't available</h3>
        </div>
        <p className="text-sm text-white/70">{state.problem}</p>
        <p className="text-xs text-white/40">They run in PipeWire, so they need PipeWire and its tools (pw-cli) and systemd.</p>
      </div>
    );
  }

  const on = state.surround.enabled || state.eq.enabled || state.crossfeed.enabled;
  const stage = state.eq.enabled || state.crossfeed.enabled;
  const shown = gains ?? state.eq.gains;
  const hardware = (outputs ?? []).filter((o) => !o.virtual && o.through === undefined);
  const outputName = (id: string | null) => hardware.find((o) => o.id === id)?.name ?? id;
  const playing = state.output ?? hardware.find((o) => o.default)?.id ?? null;
  const hrir = state.hrirs.find((h) => h.id === state.surround.hrir);
  const preset = state.presets.find((p) => p.id === state.eq.preset);
  const disabled = busy !== null;

  return (
    <div className="space-y-6">
      {problem && (
        <div role="alert" className="flex items-start gap-3 p-4 rounded-xl border border-amber-400/30 bg-amber-400/5 text-xs text-amber-200">
          <AlertTriangle size={14} className="shrink-0 mt-0.5" />
          <span className="flex-1">{problem}</span>
          <button onClick={() => setProblem(null)} className="text-amber-200/60 hover:text-amber-100">
            Dismiss
          </button>
        </div>
      )}

      {state.others.map((other) => (
        <div key={other.id} className="flex flex-wrap items-start gap-3 p-4 rounded-xl border border-amber-400/30 bg-amber-400/5 text-xs text-amber-200">
          <AlertTriangle size={14} className="shrink-0 mt-0.5" />
          <div className="flex-1 min-w-60 space-y-1 leading-relaxed">
            <p>
              <strong>{other.name}</strong> is running too. Two surround effects would process your sound twice.
            </p>
            {other.problem && <p className="text-amber-200/70">{other.problem} That's why its surround doesn't work.</p>}
            <p className="text-amber-200/70">
              Turning it off stops its service (<code>{other.id}</code>) and keeps it from starting at login. You can turn it back on in
              Decky.
            </p>
          </div>
          <button
            onClick={() => void run(() => api.turnOffOtherEffect(other.id), 'Turning it off…')}
            disabled={disabled}
            className="px-3 py-1.5 rounded-md border border-amber-300/40 text-[10px] font-bold uppercase tracking-widest hover:bg-amber-300/10 disabled:opacity-40"
          >
            Turn it off
          </button>
        </div>
      ))}

      {/* What's on, and where it plays */}
      <section aria-label="Effects status" className="glass-card p-5 flex flex-wrap items-center gap-x-6 gap-y-3">
        <div className="flex items-center gap-2 text-xs" role="status">
          {busy ? (
            <>
              <Loader2 size={14} className="animate-spin text-acid" />
              <span className="text-white/70">{busy}</span>
            </>
          ) : state.error ? (
            <>
              <span className="h-2 w-2 rounded-full bg-red-400" />
              <span className="text-red-300">{state.error}</span>
            </>
          ) : on && state.running ? (
            <>
              <span className="h-2 w-2 rounded-full bg-acid animate-pulse" />
              <span className="text-white/80">Effects on</span>
            </>
          ) : on ? (
            <>
              <span className="h-2 w-2 rounded-full bg-amber-300" />
              <span className="text-amber-200">On, but not running</span>
            </>
          ) : (
            <>
              <span className="h-2 w-2 rounded-full bg-white/20" />
              <span className="text-white/50">Effects off</span>
            </>
          )}
        </div>
        <label className="flex items-center gap-3 text-xs text-white/50 ml-auto">
          Play through
          <select
            value={state.output ?? ''}
            disabled={disabled}
            onChange={(e) => void change({ output: e.target.value || null }, on ? 'Moving the effects…' : null)}
            className={selectClass}
          >
            <option value="">The default output{!state.output && playing ? ` (${outputName(playing)})` : ''}</option>
            {hardware.map((o) => (
              <option key={o.id} value={o.id}>
                {o.name}
              </option>
            ))}
            {state.output && !hardware.some((o) => o.id === state.output) && <option value={state.output}>{state.output}</option>}
          </select>
        </label>
        {stage && (
          <p className="basis-full text-[11px] text-white/40 leading-relaxed">
            While the equalizer or crossfeed is on, <strong className="text-white/60">Ctrl Sound</strong> is your default output, so every
            app goes through it. Turning them off puts your output back.
          </p>
        )}
        {state.mock && <p className="basis-full text-[11px] text-amber-200/70">Demo mode: nothing here changes your sound.</p>}
      </section>

      <div className="grid grid-cols-1 @5xl:grid-cols-2 gap-6 items-start">
        <div className="space-y-6">
          <EffectCard
            title="Surround 7.1"
            icon={<Headphones size={18} />}
            on={state.surround.enabled}
            disabled={disabled || state.hrirs.length === 0}
            onToggle={(v) => void change({ surround: { enabled: v } }, v ? 'Starting surround…' : 'Turning surround off…')}
            summary="Games and films in 7.1 sound like speakers around you, on any headphones."
          >
            <div className="flex flex-wrap items-center gap-3">
              <select
                aria-label="Surround sound"
                value={state.surround.hrir ?? ''}
                disabled={disabled || state.hrirs.length === 0}
                onChange={(e) => void change({ surround: { hrir: e.target.value } }, state.surround.enabled ? 'Switching…' : null)}
                className={`${selectClass} flex-1`}
              >
                {state.hrirs.length === 0 && <option value="">No surround files yet</option>}
                {state.hrirs.map((h) => (
                  <option key={h.id} value={h.id}>
                    {h.name}
                  </option>
                ))}
              </select>
              <button onClick={() => hrirInput.current?.click()} disabled={disabled} className={smallButton}>
                <FileUp size={12} /> Add a file
              </button>
              <input
                ref={hrirInput}
                type="file"
                accept=".wav,audio/wav"
                aria-label="Add a surround file"
                className="hidden"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  e.target.value = '';
                  if (file) void pickHrir(file);
                }}
              />
            </div>
            <p className="text-[11px] text-white/40 leading-relaxed">
              {hrir ? `${hrir.channels === 14 ? '14' : '7'}-channel HeSuVi file, ${hrir.rate / 1000} kHz. ` : ''}
              Each one is a different virtual room and set of ears: try a few. Files come from HeSuVi (.wav, 7 or 14 channels).
            </p>
            {state.surround.enabled && (
              <p className="text-[11px] text-white/50 leading-relaxed rounded-lg border border-white/5 bg-white/[0.02] p-3">
                For a game: on the Mixer tab, set its output to <strong className="text-white/70">Ctrl Surround 7.1</strong> while it plays,
                and set its audio to 7.1 or surround in the game's settings. Stereo apps don't change.
              </p>
            )}
          </EffectCard>

          <EffectCard
            title="Crossfeed"
            icon={<Merge size={18} />}
            on={state.crossfeed.enabled}
            disabled={disabled}
            onToggle={(v) => void change({ crossfeed: { enabled: v } }, v ? 'Starting crossfeed…' : 'Turning crossfeed off…')}
            summary="Lets each ear hear a little of the other side, as with speakers. Music mixed hard left or right is easier on long listens."
          >
            <div role="radiogroup" aria-label="Crossfeed strength" className="flex gap-2">
              {state.crossfeed_levels.map((level) => {
                const picked = state.crossfeed.strength === level;
                return (
                  <button
                    key={level}
                    role="radio"
                    aria-checked={picked}
                    disabled={disabled}
                    onClick={() => void change({ crossfeed: { strength: level } }, null)}
                    className={`flex-1 rounded-md border px-3 py-1.5 text-[10px] font-bold uppercase tracking-widest transition ${
                      picked ? 'border-acid/40 bg-acid/10 text-acid' : 'border-white/10 text-white/40 hover:text-white/70'
                    }`}
                  >
                    {STRENGTH[level] ?? level}
                  </button>
                );
              })}
            </div>
          </EffectCard>
        </div>

        <EffectCard
          title="Equalizer"
          icon={<SlidersHorizontal size={18} />}
          on={state.eq.enabled}
          disabled={disabled}
          onToggle={(v) => void change({ eq: { enabled: v } }, v ? 'Starting the equalizer…' : 'Turning the equalizer off…')}
          summary="10 bands, from deep bass (31 Hz) to air (16 kHz). Changes are heard at once."
        >
          <div role="group" aria-label="Presets" className="flex flex-wrap gap-2">
            {state.presets.map((p) => {
              const picked = p.id === state.eq.preset;
              return (
                <span key={p.id} className="flex">
                  <button
                    aria-pressed={picked}
                    disabled={disabled}
                    onClick={() => void change({ eq: { preset: p.id } }, null)}
                    className={`flex items-center gap-1.5 border px-3 py-1.5 text-[10px] font-bold uppercase tracking-widest transition ${
                      p.builtin ? 'rounded-md' : 'rounded-l-md'
                    } ${picked ? 'border-acid/40 bg-acid/10 text-acid' : 'border-white/10 text-white/40 hover:text-white/70'}`}
                  >
                    {picked && <Check size={11} />}
                    {p.name}
                  </button>
                  {!p.builtin && (
                    <button
                      aria-label={`Delete the preset ${p.name}`}
                      title="Delete this preset"
                      disabled={disabled}
                      onClick={() => void run(() => api.deleteEqPreset(p.id))}
                      className="rounded-r-md border border-l-0 border-white/10 px-2 text-white/30 hover:text-red-300"
                    >
                      <X size={11} />
                    </button>
                  )}
                </span>
              );
            })}
          </div>

          <div role="group" aria-label="Bands" className={`grid grid-cols-10 gap-1 pt-2 ${state.eq.enabled ? '' : 'opacity-60'}`}>
            {state.bands.map((hz, i) => (
              <label key={hz} className="flex flex-col items-center gap-2">
                <span className={`text-[10px] tabular-nums ${shown[i] ? 'text-acid' : 'text-white/40'}`}>{signed(shown[i])}</span>
                <span className="relative flex h-36 w-5 justify-center">
                  {/* The track, the 0 dB mark, and a bar from 0 dB to the band's gain. */}
                  <span className="absolute inset-y-[7px] w-0.5 rounded-full bg-white/10" />
                  <span className="absolute top-1/2 h-px w-3 bg-white/25" />
                  {shown[i] !== 0 && (
                    <span
                      className={`absolute w-1 rounded-full ${state.eq.enabled ? 'bg-acid/70' : 'bg-white/30'}`}
                      style={{
                        [shown[i] > 0 ? 'bottom' : 'top']: '50%',
                        height: `calc((100% - 14px) * ${Math.abs(shown[i]) / (2 * state.max_gain)})`,
                      }}
                    />
                  )}
                  <input
                    type="range"
                    min={-state.max_gain}
                    max={state.max_gain}
                    step={0.5}
                    value={shown[i]}
                    disabled={disabled}
                    aria-label={`${bandLabel(hz)}Hz`}
                    aria-valuetext={`${signed(shown[i])} dB`}
                    onChange={(e) => moveBand(i, Number(e.target.value))}
                    className={`eq-slider relative h-full w-5 ${state.eq.enabled ? '' : 'eq-off'}`}
                  />
                </span>
                <span className="text-[10px] text-white/40">{bandLabel(hz)}</span>
              </label>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <input
              value={presetName}
              onChange={(e) => setPresetName(e.target.value)}
              maxLength={40}
              placeholder={preset ? `Saved as ${preset.name}` : 'Name these bands'}
              aria-label="Preset name"
              className="flex-1 min-w-32 bg-surface border border-border rounded-lg px-3 py-1.5 text-xs outline-none focus:border-acid/50"
              onKeyDown={(e) => {
                if (e.key === 'Enter' && presetName.trim())
                  void run(() => api.saveEqPreset(presetName.trim())).then((ok) => ok && setPresetName(''));
              }}
            />
            <button
              disabled={disabled || !presetName.trim()}
              onClick={() => void run(() => api.saveEqPreset(presetName.trim())).then((ok) => ok && setPresetName(''))}
              className={smallButton}
            >
              <Plus size={12} /> Save preset
            </button>
          </div>

          <div className="space-y-2 rounded-lg border border-white/5 bg-white/[0.02] p-3">
            <div className="flex flex-wrap items-center gap-3">
              <div className="flex-1 min-w-40">
                <div className="text-[10px] font-bold uppercase tracking-widest text-white/50">Headphone correction</div>
                <div className="text-[11px] text-white/40 mt-0.5">
                  {state.correction
                    ? `${state.correction.name}: ${state.correction.filters.length} filters, ${signed(state.correction.preamp)} dB preamp`
                    : 'None. Load your headphones’ file from AutoEQ to make them sound neutral.'}
                </div>
              </div>
              <button onClick={() => eqInput.current?.click()} disabled={disabled} className={smallButton}>
                <FileUp size={12} /> {state.correction ? 'Replace' : 'Load file'}
              </button>
              {state.correction && (
                <button onClick={() => void run(() => api.clearCorrection())} disabled={disabled} className={smallButton} aria-label="Remove the correction">
                  <Trash2 size={12} />
                </button>
              )}
              <input
                ref={eqInput}
                type="file"
                accept=".txt,text/plain"
                aria-label="Load a headphone correction file"
                className="hidden"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  e.target.value = '';
                  if (file) void pickCorrection(file);
                }}
              />
            </div>
            <p className="text-[10px] text-white/30 leading-relaxed">
              AutoEQ (autoeq.app) has files for thousands of headphones: pick yours, choose “Equalizer APO” or “Parametric EQ”, and load
              the .txt file. It plays before the bands above.
            </p>
          </div>

          {state.eq.enabled && state.headroom < 0 && (
            <p className="text-[11px] text-white/40">
              Sound is turned down {signed(state.headroom)} dB first, so the boosts don't clip. Turn the volume up to make up for it.
            </p>
          )}
        </EffectCard>
      </div>
    </div>
  );
}
