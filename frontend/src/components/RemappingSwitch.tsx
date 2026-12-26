import { Shuffle } from 'lucide-react';
import type { Device } from '../api';
import { setRemapping, useRemapping } from '../data/remapping';
import { Switch } from './Switch';

/** The top bar's switch for all of the app's remapping. Off, games and other programs (Steam
 *  Input, say) have every controller, mouse and keyboard to themselves. */
export function RemappingSwitch({ devices }: { devices: Device[] | null }) {
  const { remapping, busy, error } = useRemapping();
  if (!remapping?.available) return null;
  const names = remapping.active.map((id) => devices?.find((d) => d.remap_id === id)?.name ?? id);
  const doing = !remapping.on
    ? 'Off: games and other apps have your devices to themselves. Your bindings are kept.'
    : names.length
      ? `On: Ctrl is remapping ${names.join(', ')}.`
      : 'On: nothing is being remapped right now.';
  return (
    <div className="relative flex items-center gap-2" title={doing}>
      <Shuffle size={12} aria-hidden className={remapping.on ? 'text-acid' : 'text-white/40'} />
      <span className="text-[10px] font-bold uppercase tracking-widest text-white/60">Remapping</span>
      <Switch on={remapping.on} label="All remapping" disabled={busy} onChange={(on) => void setRemapping(on)} />
      <span role="status" className="sr-only">
        {doing}
      </span>
      {error && (
        <p role="alert" className="absolute right-0 top-full mt-3 z-30 w-64 glass-card p-3 text-[11px] text-red-300 leading-relaxed">
          {error}
        </p>
      )}
    </div>
  );
}

/** Shown where a device's remap or Game mode would run, while all remapping is switched off. */
export function RemappingOffNote() {
  const { remapping, busy } = useRemapping();
  if (!remapping || remapping.on) return null;
  return (
    <div className="flex items-center justify-between gap-3 rounded-lg border border-border bg-surface/60 px-3 py-2">
      <p className="text-[11px] text-amber-200/80 leading-relaxed">All remapping is off, so nothing here runs.</p>
      <button
        disabled={busy}
        onClick={() => void setRemapping(true)}
        className="shrink-0 text-[10px] font-bold uppercase tracking-widest text-acid hover:underline disabled:opacity-40"
      >
        Turn it on
      </button>
    </div>
  );
}
