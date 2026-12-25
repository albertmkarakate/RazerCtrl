import { useCallback, useEffect, useState } from 'react';
import { AlertTriangle, Cpu, Info, Speaker, Usb } from 'lucide-react';
import { api, type OutputQuality, type QualityState, type SampleSpec } from '../api';
import { Switch } from './Switch';

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));
export const khz = (rate: number) => `${+(rate / 1000).toFixed(1)} kHz`;
const CHANNELS: Record<number, string> = { 1: 'mono', 2: 'stereo', 6: '5.1', 8: '7.1' };

export function describeSpec(spec: SampleSpec) {
  const depth = spec.float ? `${spec.bits ?? 32}-bit float` : spec.bits ? `${spec.bits}-bit` : null;
  return [depth, khz(spec.rate), CHANNELS[spec.channels] ?? `${spec.channels} channels`].filter(Boolean).join(' · ');
}

function OutputCard({
  output,
  state,
  busy,
  onMatch,
}: {
  output: OutputQuality;
  state: QualityState;
  busy: boolean;
  onMatch: (on: boolean, rates: number[]) => void;
}) {
  const Icon = output.bus === 'usb' ? Usb : output.bus === 'pci' ? Cpu : Speaker;
  const allowed = state.clock?.allowed ?? [];
  // On for this output when PipeWire switches between rates it plays.
  const matching = state.match && allowed.every((r) => output.music_rates.includes(r));
  const canMatch = output.music_rates.length > 1;
  const best = output.bits?.length ? Math.max(...output.bits) : null;
  const top = output.rates?.length ? Math.max(...output.rates) : null;

  return (
    <section aria-label={output.name} className="glass-card p-6 space-y-4">
      <div className="flex items-start gap-3">
        <Icon size={18} className="text-acid shrink-0 mt-0.5" />
        <div className="min-w-0 flex-1">
          <h3 className="text-sm font-bold truncate">{output.name}</h3>
          <p className="text-[10px] uppercase tracking-widest text-white/30 mt-0.5">
            {[output.card, output.bus === 'usb' ? 'USB' : output.bus === 'pci' ? 'Built-in' : output.bus].filter(Boolean).join(' · ')}
          </p>
        </div>
        {best && top && (
          <span className="shrink-0 rounded-md border border-acid/30 bg-acid/5 px-2 py-1 text-[10px] font-bold tracking-widest text-acid">
            UP TO {best}-BIT / {khz(top).toUpperCase()}
          </span>
        )}
      </div>

      <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-xs">
        <dt className="text-white/40">Playing at</dt>
        <dd className="text-white/80">{output.now ? describeSpec(output.now) : 'Unknown'}</dd>
        <dt className="text-white/40">It takes</dt>
        <dd className="text-white/80">
          {output.formats ? (
            <ul className="space-y-0.5">
              {output.formats.map((f) => (
                <li key={`${f.format}-${f.channels}`}>
                  {f.bits ? `${f.bits}-bit` : f.format} at {f.rates.map(khz).join(', ')}
                  {f.channels && f.channels !== 2 ? `, ${CHANNELS[f.channels] ?? `${f.channels} channels`}` : ''}
                </li>
              ))}
            </ul>
          ) : (
            <span className="text-white/40">This card doesn't list its formats; PipeWire picks the best it takes.</span>
          )}
        </dd>
      </dl>

      <div className="flex items-start gap-3 rounded-lg border border-white/5 bg-white/[0.02] p-3">
        <div className="flex-1 space-y-1">
          <div className="text-[10px] font-bold uppercase tracking-widest text-white/60">Play music at its own rate</div>
          <p className="text-[11px] text-white/40 leading-relaxed">
            {canMatch
              ? `CD-quality music is 44.1 kHz, films and games 48 kHz. This output plays ${output.music_rates.map(khz).join(', ')}, so PipeWire can switch to each song's rate instead of converting it.`
              : output.formats
                ? `This output plays music only at ${output.music_rates.length ? khz(output.music_rates[0]) : 'one rate'}, so there's nothing to switch: other rates are converted to it, in high quality.`
                : "This card doesn't say which rates it takes, so the app leaves the rate to PipeWire."}
          </p>
        </div>
        <Switch
          on={matching}
          label={`Play music at its own rate on ${output.name}`}
          disabled={busy || !canMatch}
          onChange={(v) => onMatch(v, output.music_rates)}
        />
      </div>
    </section>
  );
}

/** What each output's hardware plays, what it runs at now, and whether PipeWire may switch
 * rates to match the music. */
export function OutputQualityPanel() {
  const [state, setState] = useState<QualityState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setState(await api.getQuality());
      setError(null);
    } catch (e) {
      setError(message(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const match = async (on: boolean, rates: number[]) => {
    setBusy(true);
    try {
      setState(await api.setRateMatch(on, on ? rates : undefined));
      setProblem(null);
    } catch (e) {
      setProblem(message(e));
    } finally {
      setBusy(false);
    }
  };

  if (!state) {
    return error ? (
      <div className="glass-card p-6 text-sm text-white/50">Can't read the outputs: {error}</div>
    ) : (
      <div className="glass-card h-48 animate-pulse" />
    );
  }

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

      <div className="grid grid-cols-1 @5xl:grid-cols-2 gap-6 items-start">
        {state.outputs.length ? (
          state.outputs.map((o) => <OutputCard key={o.id} output={o} state={state} busy={busy} onMatch={(on, rates) => void match(on, rates)} />)
        ) : (
          <p className="p-4 rounded-xl border border-dashed border-border text-xs text-white/40">No sound cards found.</p>
        )}
      </div>

      <section aria-label="About sound quality" className="glass-card p-6 space-y-3 max-w-3xl">
        <div className="flex items-center gap-2 text-white/60">
          <Info size={14} />
          <h3 className="text-xs font-bold uppercase tracking-widest">What software can and can't change</h3>
        </div>
        <ul className="space-y-2 text-xs text-white/50 leading-relaxed list-disc pl-4">
          <li>
            The <strong className="text-white/70">DAC</strong> is the chip that turns sound into the signal your headphones play. It's
            hardware: in your headset, USB adapter or sound card. No app can replace it or make it better than it is.
          </li>
          <li>
            What software controls is everything before it. PipeWire and the effects work in 32-bit float, so the equalizer and surround
            don't add noise or clip, and the output gets the most bits it takes.
          </li>
          <li>
            {state.clock?.rate
              ? `PipeWire runs at ${khz(state.clock.rate)}${state.match ? ` and switches between ${state.clock.allowed.map(khz).join(', ')}` : ''}.`
              : 'PipeWire picks the rate.'}{' '}
            For better sound than an output gives, an external USB DAC or a DAC/amp for your headphones is the upgrade that makes a
            difference.
          </li>
        </ul>
      </section>
    </div>
  );
}
