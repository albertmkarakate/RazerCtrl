import { useEffect, useRef, useState } from 'react';
import { Radar, RotateCcw } from 'lucide-react';
import type { DetectedControl } from '../api';
import { codeLabel, isCombo, pressesLabel } from '../data/bindings';

/** How long Detect waits for the control to be pressed. */
export const DETECT_SECONDS = 5;

interface Props {
  /** Selected control's hotspot id and name. */
  controlId: string;
  controlName: string;
  deviceName: string;
  /** The code the control sends out of the box; absent when the device handles it itself. */
  usual?: string;
  /** What it was found to send instead, when that isn't its usual code. */
  sent?: string;
  /** Names of the other controls that send the same code: they share one binding. */
  twins: string[];
  /** Listen to the device until a control is pressed. */
  onDetect: () => Promise<DetectedControl>;
  /** Save what the control sends; null puts its usual code back. */
  onSent: (code: string | null) => Promise<void>;
  disabled?: boolean;
  /** A mock device (mock mode): nothing can be pressed on it. */
  mock?: boolean;
}

const plural = (names: string[], one: string, many: string) => (names.length === 1 ? one : many);

/**
 * What a control really sends, and a way to find out: vendor software (Synapse, say) can store a
 * mapping on the device itself, so a side button may send V instead of Mouse button 4, and a
 * binding on its usual code would never fire. Detect listens to the device (without taking it
 * over) for the next press; the control's binding then uses whatever it sent.
 */
export function DetectControl({
  controlId,
  controlName,
  deviceName,
  usual,
  sent,
  twins,
  onDetect,
  onSent,
  disabled = false,
  mock = false,
}: Props) {
  const [listening, setListening] = useState(false);
  const [left, setLeft] = useState(DETECT_SECONDS);
  const [result, setResult] = useState<DetectedControl | null>(null);
  const [error, setError] = useState<string | null>(null);
  const current = useRef(controlId);
  current.current = controlId;

  // Another control was selected: forget this one's result (a detect still running is ignored).
  useEffect(() => {
    setResult(null);
    setError(null);
    setListening(false);
  }, [controlId]);

  useEffect(() => {
    if (!listening) return;
    setLeft(DETECT_SECONDS);
    const t = setInterval(() => setLeft((s) => Math.max(s - 1, 0)), 1000);
    return () => clearInterval(t);
  }, [listening]);

  const detect = () => {
    const id = controlId;
    setListening(true);
    setResult(null);
    setError(null);
    onDetect()
      .then(async (found) => {
        if (current.current !== id) return;
        setResult(found);
        if (found.code) await onSent(found.code === usual ? null : found.code);
      })
      .catch((e) => current.current === id && setError(e instanceof Error ? e.message : String(e)))
      .finally(() => current.current === id && setListening(false));
  };

  const code = sent ?? usual;
  const found = result?.code ? result : null;
  const several = found && found.presses.length > 1;
  return (
    <div className="rounded-lg border border-border bg-charcoal/40 p-3 space-y-2.5">
      <div className="flex items-center gap-2">
        <div className="min-w-0 flex-1">
          <div className="text-[10px] font-bold uppercase tracking-widest text-white/40">Sends</div>
          <div className="text-[11px] leading-snug text-white/80 break-words" title={code}>
            {code ? codeLabel(code) : 'Not known'}{' '}
            <span className={sent ? 'text-amber-200/80' : 'text-white/35'}>
              {sent ? '(set on the device itself)' : code ? '(its usual code)' : ''}
            </span>
          </div>
        </div>
        {sent && (
          <button
            onClick={() => {
              setResult(null);
              onSent(null).catch((e) => setError(e instanceof Error ? e.message : String(e)));
            }}
            disabled={disabled || listening}
            title={usual ? `Use its usual code (${codeLabel(usual)}) again` : 'Forget what it sends'}
            className="shrink-0 flex items-center gap-1 px-2 py-1 rounded-md border border-border text-[10px] font-bold text-white/50 hover:text-white hover:border-white/20 disabled:opacity-40"
          >
            <RotateCcw className="w-3 h-3" />
            Reset
          </button>
        )}
      </div>
      <button
        onClick={detect}
        disabled={disabled || listening}
        className={`w-full flex items-center justify-center gap-2 py-2 rounded-lg border text-[11px] font-bold uppercase tracking-widest transition-colors disabled:cursor-default ${
          listening
            ? 'border-acid bg-acid/15 text-acid animate-pulse'
            : 'border-border bg-surface text-white/60 hover:border-acid/40 hover:text-acid disabled:opacity-40'
        }`}
      >
        <Radar className="w-3.5 h-3.5" />
        {listening ? `Press ${controlName} now… ${left}s` : 'Detect what it sends'}
      </button>
      {!result && !error && !listening && !sent && (
        <p className="text-[10px] leading-relaxed text-white/35">
          A button can send something else when its software stored a mapping on the {deviceName}. Detect listens
          for the next press, without changing anything.
        </p>
      )}
      {result && !result.code && (
        <p className="text-[10px] leading-relaxed text-white/50">
          {mock
            ? `Nothing came: the ${deviceName} is a mock device, with no controls to press.`
            : `Nothing came from the ${deviceName} in ${DETECT_SECONDS} s. It may handle this control itself.`}
        </p>
      )}
      {found && found.code === usual && !several && (
        <p className="text-[10px] leading-relaxed text-acid/80">It sends its usual code.</p>
      )}
      {found && (found.code !== usual || several) && (
        <p className="text-[10px] leading-relaxed text-amber-200/80 bg-amber-500/10 border border-amber-500/20 rounded-md px-2.5 py-2">
          Sends {pressesLabel(found.presses)}
          {usual && found.code !== usual ? `, not ${codeLabel(usual)}` : ''}
          {found.code !== usual ? ': set on the device itself.' : '.'}{' '}
          {several && isCombo(found.presses)
            ? `Its binding uses ${codeLabel(found.code!)}; the rest is still held with it.`
            : several
              ? `Several keys: probably a macro stored on the device. Its binding uses the first, ${codeLabel(found.code!)}, and the rest still go through.`
              : found.code !== usual
                ? `Its binding now uses ${codeLabel(found.code!)}.`
                : ''}
        </p>
      )}
      {code && twins.length > 0 && (
        <p className="text-[10px] leading-relaxed text-amber-200/80">
          {twins.join(', ')} {plural(twins, 'sends', 'send')} {codeLabel(code)} too, so{' '}
          {plural(twins, 'it shares', 'they share')} this binding.
        </p>
      )}
      {error && <p className="text-[10px] leading-relaxed text-red-300">{error}</p>}
    </div>
  );
}
