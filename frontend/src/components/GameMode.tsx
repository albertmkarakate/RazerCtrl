import { useEffect, useState } from 'react';
import { Gamepad2 } from 'lucide-react';
import { api, type GameMode as GameModeState, type GameModeBlock, type RemapState } from '../api';
import { useRemapping } from '../data/remapping';
import { RemappingOffNote } from './RemappingSwitch';
import { Switch } from './Switch';

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

const BLOCKS: { id: GameModeBlock; label: string; why: string }[] = [
  { id: 'meta', label: 'Windows key', why: 'opens the launcher' },
  { id: 'alt_tab', label: 'Alt+Tab', why: 'switches windows' },
  { id: 'alt_f4', label: 'Alt+F4', why: 'closes the game' },
];

/** A keyboard's Game mode, on its Performance tab: the Ctrl app's remapper stops it sending the
 * keys that take you out of a game. It runs whether the keyboard's remapping is on or not. */
export function GameMode({ remapId, first }: { remapId: string; first: boolean }) {
  const [remap, setRemap] = useState<RemapState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const off = useRemapping().remapping?.on === false;

  useEffect(() => {
    let cancelled = false;
    api
      .getRemap(remapId)
      .then((r) => !cancelled && setRemap(r))
      .catch((e) => !cancelled && setError(message(e)));
    return () => {
      cancelled = true;
    };
  }, [remapId, off]);

  if (!remap) {
    return error ? <p className="text-[11px] text-red-300">Can't load Game mode: {error}</p> : null;
  }
  const game: GameModeState = remap.game_mode ?? { enabled: false, block: ['alt_f4', 'alt_tab', 'meta'] };

  const save = async (next: GameModeState) => {
    setBusy(true);
    try {
      setRemap(await api.putGameMode(remapId, next));
      setError(null);
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  };
  const toggle = (id: GameModeBlock, on: boolean) => {
    const block = on ? [...game.block, id] : game.block.filter((b) => b !== id);
    if (game.enabled && block.length === 0) {
      void save({ enabled: false, block: [] });
      return;
    }
    void save({ ...game, block });
  };
  const running = game.enabled && remap.active;

  return (
    <section aria-label="Game mode" className={`space-y-5 ${first ? '' : 'pt-8 border-t border-border'}`}>
      <div className="flex items-start gap-3">
        <Gamepad2 size={16} className={game.enabled ? 'text-acid mt-0.5' : 'text-white/30 mt-0.5'} />
        <div className="flex-1">
          <h3 className="text-xs font-bold uppercase tracking-widest text-white/60">Game mode</h3>
          <p className="text-[10px] text-white/30 leading-relaxed mt-1">
            Stops this keyboard sending the keys that take you out of a game. Left Ctrl + Left Alt + Backspace turns it
            off, with all remapping.
          </p>
        </div>
        <Switch
          on={game.enabled}
          label="Game mode"
          disabled={busy || !remap.available}
          onChange={(on) => void save({ ...game, enabled: on, block: game.block.length ? game.block : BLOCKS.map((b) => b.id) })}
        />
      </div>
      <fieldset className="space-y-2" disabled={busy || !remap.available}>
        <legend className="sr-only">Keys Game mode blocks</legend>
        {BLOCKS.map((b) => (
          <label key={b.id} className="flex items-center gap-3 text-xs">
            <input
              type="checkbox"
              checked={game.block.includes(b.id)}
              onChange={(e) => toggle(b.id, e.target.checked)}
              className="h-3.5 w-3.5 accent-[var(--color-acid)]"
            />
            <span className="text-white/70 font-mono">{b.label}</span>
            <span className="text-white/30">{b.why}</span>
          </label>
        ))}
      </fieldset>
      <p role="status" className={`text-[11px] ${running ? 'text-acid' : 'text-white/40'}`}>
        {!remap.available
          ? 'Game mode needs python-evdev, which the backend is missing.'
          : running
            ? `On: ${BLOCKS.filter((b) => game.block.includes(b.id))
                .map((b) => b.label)
                .join(', ')} blocked.${remap.mock ? ' (Mock device: nothing is blocked.)' : ''}`
            : game.enabled && off
              ? 'Not running while all remapping is off.'
            : game.enabled
              ? `Not running${remap.error ? `: ${remap.error}` : ''}.`
              : 'Off.'}
      </p>
      {game.enabled && <RemappingOffNote />}
      {error && (
        <p role="alert" className="text-[11px] text-red-300">
          {error}
        </p>
      )}
    </section>
  );
}
