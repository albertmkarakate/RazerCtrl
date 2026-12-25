import { useCallback, useEffect, useRef, useState, type Key, type ReactNode } from 'react';
import {
  AlertTriangle,
  AudioLines,
  Headphones,
  Mic,
  MicOff,
  Monitor,
  Sparkles,
  Speaker,
  Volume2,
  VolumeX,
  Webcam,
} from 'lucide-react';
import {
  api,
  type AudioChange,
  type AudioDevice,
  type AudioKind,
  type AudioState,
  type AudioStream,
} from '../api';
import { OutputQualityPanel } from './OutputQualityPanel';
import { SoundEffectsPanel } from './SoundEffectsPanel';
import { TabPanel, Tabs, saveTab, savedTab } from './Tabs';

export type AudioTab = 'mixer' | 'effects' | 'quality';
export const AUDIO_TABS: { id: AudioTab; label: string; hint: string }[] = [
  { id: 'mixer', label: 'Mixer', hint: 'Volume, default devices and where each app plays' },
  { id: 'effects', label: 'Effects', hint: 'Surround, equalizer and crossfeed for your headphones' },
  { id: 'quality', label: 'Quality', hint: 'What your outputs play, and how well' },
];
/** The tab the Audio page opened on last. */
export const AUDIO_TAB_KEY = 'razerctrl.audioTab';

const POLL_MS = 2000;
/** After a change, polls wait this long so they don't undo what you're dragging. */
const HOLD_MS = 1200;

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

type Change = (kind: AudioKind, id: string | number, change: AudioChange) => void;

function deviceIcon(d: AudioDevice, kind: 'output' | 'input') {
  if (d.through !== undefined) return Sparkles;
  if (kind === 'input') return d.form === 'webcam' ? Webcam : Mic;
  if (d.form === 'headset' || d.form === 'headphone') return Headphones;
  if (d.form === 'hdmi' || d.form === 'tv') return Monitor;
  return Speaker;
}

const BUS: Record<string, string> = { usb: 'USB', pci: 'Built-in', bluetooth: 'Bluetooth', firewire: 'FireWire' };

function deviceDetails(d: AudioDevice) {
  const kind = d.through !== undefined ? 'Effect' : d.virtual ? 'Virtual' : d.bus ? BUS[d.bus] ?? d.bus.toUpperCase() : null;
  return [kind, d.port, d.running && 'In use'].filter(Boolean).join(' · ');
}

/** Mute button, slider and level. Sends while you drag, at most every 100 ms. */
function VolumeControl({ volume, muted, label, mic, onVolume, onMute }: {
  volume: number | null;
  muted: boolean;
  label: string;
  mic?: boolean;
  onVolume: (v: number) => void;
  onMute: () => void;
}) {
  const [local, setLocal] = useState<number | null>(null);
  // Above 100 amplifies: the scale only stretches to 150 for something already set that high.
  const [max, setMax] = useState((volume ?? 0) > 100 ? 150 : 100);
  useEffect(() => {
    if ((volume ?? 0) > 100) setMax(150);
  }, [volume]);
  const last = useRef(0);
  const trailing = useRef<number | undefined>(undefined);
  const release = useRef<number | undefined>(undefined);
  useEffect(
    () => () => {
      window.clearTimeout(trailing.current);
      window.clearTimeout(release.current);
    },
    [],
  );

  const shown = local ?? volume ?? 0;
  const change = (v: number) => {
    setLocal(v);
    window.clearTimeout(trailing.current);
    const wait = 100 - (Date.now() - last.current);
    const send = () => {
      last.current = Date.now();
      onVolume(v);
    };
    if (wait <= 0) send();
    else trailing.current = window.setTimeout(send, wait);
    window.clearTimeout(release.current);
    release.current = window.setTimeout(() => setLocal(null), HOLD_MS);
  };

  const pct = Math.min((shown / max) * 100, 100);
  const MuteIcon = mic ? (muted ? MicOff : Mic) : muted ? VolumeX : Volume2;
  return (
    <div className="flex items-center gap-3">
      <button
        onClick={onMute}
        title={muted ? 'Unmute' : 'Mute'}
        aria-label={`${muted ? 'Unmute' : 'Mute'} ${label}`}
        aria-pressed={muted}
        className={`shrink-0 p-1.5 rounded-md transition-colors ${
          muted ? 'text-red-400 bg-red-500/10 hover:bg-red-500/20' : 'text-white/50 hover:text-acid hover:bg-white/5'
        }`}
      >
        <MuteIcon size={14} />
      </button>
      <div className="relative h-5 flex-1 flex items-center">
        <div className="relative w-full h-1 bg-border rounded-full overflow-hidden">
          <div
            className={`absolute inset-y-0 left-0 ${muted ? 'bg-white/20' : 'bg-acid shadow-glow'}`}
            style={{ width: `${pct}%` }}
          />
          {max > 100 && <div className="absolute inset-y-0 w-px bg-white/40" style={{ left: `${(100 / max) * 100}%` }} />}
        </div>
        <div
          className={`absolute h-3 w-3 -ml-1.5 rounded-full pointer-events-none ${muted ? 'bg-white/40' : 'bg-acid'}`}
          style={{ left: `${pct}%` }}
        />
        <input
          type="range"
          min={0}
          max={max}
          step={1}
          value={shown}
          disabled={volume == null}
          onChange={(e) => change(Number(e.target.value))}
          aria-label={`${label} volume`}
          className="absolute inset-0 w-full h-full opacity-0 cursor-pointer disabled:cursor-not-allowed"
        />
      </div>
      <span
        className={`w-11 shrink-0 text-right text-xs font-mono ${
          muted ? 'text-white/30 line-through' : shown > 100 ? 'text-amber-300' : 'text-acid'
        }`}
        title={shown > 100 ? 'Above 100% amplifies and can distort' : undefined}
      >
        {volume == null ? '—' : `${shown}%`}
      </span>
    </div>
  );
}

const selectClass =
  'min-w-0 max-w-full truncate bg-charcoal border border-border rounded-md px-2 py-1 text-[11px] text-white/70 hover:border-acid/40 focus:border-acid focus:outline-none';

function DeviceRow({ d, kind, outputs, onChange }: {
  d: AudioDevice;
  kind: 'output' | 'input';
  outputs: AudioDevice[];
  onChange: (change: AudioChange) => void;
  key?: Key;
}) {
  const Icon = deviceIcon(d, kind);
  const targets = outputs.filter((o) => o.id !== d.id && o.through === undefined);
  return (
    <div className={`p-4 rounded-xl border space-y-3 ${d.default ? 'border-acid/30 bg-acid/[0.04]' : 'border-border bg-surface'}`}>
      <div className="flex items-start gap-3">
        <div
          className={`w-9 h-9 rounded-lg flex items-center justify-center shrink-0 ${
            d.default ? 'bg-acid/15 text-acid' : 'bg-white/5 text-white/50'
          }`}
        >
          <Icon size={16} />
        </div>
        <div className="min-w-0 flex-1">
          <div className="text-sm font-bold truncate" title={d.name}>
            {d.name}
          </div>
          <div className="text-[10px] text-white/40 truncate">{deviceDetails(d) || ' '}</div>
        </div>
        {d.default ? (
          <span className="shrink-0 px-2 py-1 rounded-md bg-acid/15 text-acid text-[9px] font-bold uppercase tracking-widest">
            Default
          </span>
        ) : (
          <button
            onClick={() => onChange({ default: true })}
            title={kind === 'output' ? 'Play sound here unless an app is told otherwise' : 'Record from here unless an app is told otherwise'}
            className="shrink-0 px-2 py-1 rounded-md border border-border text-[9px] font-bold uppercase tracking-widest text-white/50 hover:text-acid hover:border-acid/40 transition-colors"
          >
            Make default
          </button>
        )}
      </div>
      <VolumeControl
        volume={d.volume}
        muted={d.muted}
        label={d.name}
        mic={kind === 'input'}
        onVolume={(volume) => onChange({ volume })}
        onMute={() => onChange({ muted: !d.muted })}
      />
      {d.through !== undefined && (
        <label className="flex items-center gap-2 text-[10px] text-white/40">
          <span className="shrink-0">Plays through</span>
          <select value={d.through ?? ''} onChange={(e) => onChange({ device: e.target.value })} className={selectClass}>
            {d.through == null && <option value="">Nothing</option>}
            {targets.map((o) => (
              <option key={o.id} value={o.id}>
                {o.name}
              </option>
            ))}
          </select>
        </label>
      )}
    </div>
  );
}

function StreamRow({ s, kind, devices, onChange }: {
  s: AudioStream;
  kind: 'playback' | 'recording';
  devices: AudioDevice[];
  onChange: (change: AudioChange) => void;
  key?: Key;
}) {
  // An app recording what another app plays uses a monitor, which isn't in the inputs list.
  const options = devices.map((d) => ({ id: d.id, name: d.name }));
  if (s.device && !options.some((o) => o.id === s.device)) options.push({ id: s.device, name: s.device_name ?? s.device });
  return (
    <div className="p-4 rounded-xl border border-border bg-surface space-y-3">
      <div className="flex items-center gap-3">
        <div className="relative w-9 h-9 rounded-lg bg-white/5 flex items-center justify-center shrink-0 font-display font-bold text-white/70">
          {s.app.charAt(0).toUpperCase()}
          {s.playing && (
            <span
              className="absolute -top-0.5 -right-0.5 h-2 w-2 rounded-full bg-acid animate-pulse"
              title={kind === 'playback' ? 'Playing' : 'Recording'}
            />
          )}
        </div>
        <div className="min-w-0 flex-1">
          <div className="text-sm font-bold truncate" title={s.app}>
            {s.app}
          </div>
          <div className="text-[10px] text-white/40 truncate" title={s.title ?? undefined}>
            {s.title ?? (s.playing ? (kind === 'playback' ? 'Playing' : 'Recording') : 'Paused')}
          </div>
        </div>
        <select
          value={s.device ?? ''}
          onChange={(e) => onChange({ device: e.target.value })}
          aria-label={`${kind === 'playback' ? 'Output' : 'Input'} for ${s.app}`}
          className={`${selectClass} max-w-[45%]`}
        >
          {!s.device && <option value="">—</option>}
          {options.map((o) => (
            <option key={o.id} value={o.id}>
              {o.name}
            </option>
          ))}
        </select>
      </div>
      <VolumeControl
        volume={s.volume}
        muted={s.muted}
        label={s.app}
        mic={kind === 'recording'}
        onVolume={(volume) => onChange({ volume })}
        onMute={() => onChange({ muted: !s.muted })}
      />
    </div>
  );
}

function Card({ title, icon, children, note }: { title: string; icon: ReactNode; children: ReactNode; note?: ReactNode }) {
  return (
    <section className="glass-card p-6 space-y-4">
      <div className="flex justify-between items-center">
        <h3 className="text-xs font-bold uppercase tracking-widest text-white/60">{title}</h3>
        {icon}
      </div>
      {note}
      {children}
    </section>
  );
}

const Empty = ({ children }: { children: ReactNode }) => (
  <p className="p-4 rounded-xl border border-dashed border-border text-xs text-white/40">{children}</p>
);

/** Volume, default devices and which output each app uses, through PipeWire or PulseAudio. */
export function AudioPage() {
  const [tab, setTab] = useState<AudioTab>(() => savedTab(AUDIO_TAB_KEY, AUDIO_TABS, 'mixer'));
  const [state, setState] = useState<AudioState | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const hold = useRef(0);
  const seq = useRef(0);

  const load = useCallback(async (force = false) => {
    if (!force && Date.now() < hold.current) return;
    const mine = seq.current;
    try {
      const next = await api.getAudio();
      // A change made while this was loading has a newer answer.
      if (mine === seq.current && (force || Date.now() >= hold.current)) setState(next);
      setLoadError(null);
    } catch (e) {
      setLoadError(message(e));
    }
  }, []);

  useEffect(() => {
    void load(true);
    const timer = window.setInterval(() => void load(), POLL_MS);
    return () => window.clearInterval(timer);
  }, [load]);

  const change: Change = useCallback(
    async (kind, id, c) => {
      hold.current = Date.now() + HOLD_MS;
      const mine = ++seq.current;
      try {
        const next = await api.changeAudio(kind, id, c);
        if (mine === seq.current) setState(next);
        setProblem(null);
      } catch (e) {
        setProblem(message(e));
        seq.current++;
        void load(true);
      }
    },
    [load],
  );

  const live = state?.available ? state : null;
  const current = AUDIO_TABS.find((t) => t.id === tab) ?? AUDIO_TABS[0];
  const pick = (next: AudioTab) => {
    setTab(next);
    saveTab(AUDIO_TAB_KEY, next, 'mixer');
  };
  return (
    <div className="@container p-8 space-y-8">
      <div className="flex flex-wrap justify-between items-end gap-4">
        <div>
          <h1 className="text-4xl font-display font-bold tracking-tight">AUDIO</h1>
          <p className="text-white/40 text-sm mt-1">{current.hint}</p>
        </div>
        {live && tab === 'mixer' && (
          <span
            className="flex items-center gap-2 text-[10px] font-bold uppercase tracking-widest text-white/30"
            title={loadError ? `Not updating: ${loadError}` : 'Updates every 2 seconds'}
          >
            <span className={`h-1.5 w-1.5 rounded-full ${loadError ? 'bg-amber-300' : 'bg-acid animate-pulse'}`} />
            {live.server}
          </span>
        )}
      </div>

      <Tabs label="Audio" idPrefix="audio" tabs={AUDIO_TABS} current={tab} onChange={pick} />

      {tab === 'effects' ? (
        <TabPanel idPrefix="audio" tab="effects">
          <SoundEffectsPanel outputs={live ? live.outputs : null} />
        </TabPanel>
      ) : tab === 'quality' ? (
        <TabPanel idPrefix="audio" tab="quality">
          <OutputQualityPanel />
        </TabPanel>
      ) : (
        <TabPanel idPrefix="audio" tab="mixer" className="space-y-8">
        {problem && (
          <div role="alert" className="flex items-start gap-3 p-4 rounded-xl border border-amber-400/30 bg-amber-400/5 text-xs text-amber-200">
            <AlertTriangle size={14} className="shrink-0 mt-0.5" />
            <span className="flex-1">That change didn't go through: {problem}</span>
            <button onClick={() => setProblem(null)} className="text-amber-200/60 hover:text-amber-100">
              Dismiss
            </button>
          </div>
        )}

        {!state ? (
          loadError ? (
            <div className="glass-card p-6 text-sm text-white/50">Can't load the sound settings: {loadError}</div>
          ) : (
            <div className="grid grid-cols-1 @5xl:grid-cols-2 gap-6">
              {[0, 1].map((i) => (
                <div key={i} className="glass-card h-64 animate-pulse" />
              ))}
            </div>
          )
        ) : state.available === false ? (
          <div className="glass-card p-6 space-y-3 max-w-2xl">
            <div className="flex items-center gap-2 text-amber-300">
              <AlertTriangle size={16} />
              <h3 className="text-xs font-bold uppercase tracking-widest">Sound control isn't available</h3>
            </div>
            <p className="text-sm text-white/70">{state.error}</p>
            <p className="text-xs text-white/40">
              The Ctrl app changes sound through <code className="text-white/60">pactl</code>, which works with PipeWire and
              PulseAudio. This page checks again every few seconds.
            </p>
          </div>
        ) : (
          <div className="grid grid-cols-1 @5xl:grid-cols-2 gap-6 items-start">
            <div className="space-y-6">
              <Card title="Output" icon={<Volume2 size={16} className="text-acid" />}>
                {state.outputs.length ? (
                  state.outputs.map((d) => (
                    <DeviceRow key={d.id} d={d} kind="output" outputs={state.outputs} onChange={(c) => change('output', d.id, c)} />
                  ))
                ) : (
                  <Empty>No outputs. Is a sound card, headset or speaker connected?</Empty>
                )}
              </Card>
              <Card title="Input" icon={<Mic size={16} className="text-acid" />}>
                {state.inputs.length ? (
                  state.inputs.map((d) => (
                    <DeviceRow key={d.id} d={d} kind="input" outputs={state.outputs} onChange={(c) => change('input', d.id, c)} />
                  ))
                ) : (
                  <Empty>No microphones.</Empty>
                )}
              </Card>
            </div>
            <Card
              title="Apps"
              icon={<AudioLines size={16} className="text-acid" />}
              note={<p className="text-[11px] text-white/40">Each app's own volume, and which output it plays through.</p>}
            >
              {state.playback.length ? (
                state.playback.map((s) => (
                  <StreamRow key={s.id} s={s} kind="playback" devices={state.outputs} onChange={(c) => change('playback', s.id, c)} />
                ))
              ) : (
                <Empty>No app is playing sound right now. Apps show up here while they play.</Empty>
              )}
              {state.recording.length > 0 && (
                <>
                  <h4 className="pt-2 text-[10px] font-bold uppercase tracking-widest text-white/40">Recording</h4>
                  {state.recording.map((s) => (
                    <StreamRow key={s.id} s={s} kind="recording" devices={state.inputs} onChange={(c) => change('recording', s.id, c)} />
                  ))}
                </>
              )}
            </Card>
          </div>
        )}
        </TabPanel>
      )}
    </div>
  );
}
