import { useEffect, useRef, useState } from 'react';
import { Circle, ListVideo, Plus, Save, Search, Square, Timer, Trash2, X } from 'lucide-react';
import { api, type Macro, type MacroInput, type MacroRepeat, type MacroStep } from '../api';
import { keyByCode, keyByEvdev } from '../data/keys';
import { REPEAT_LABELS, isPause, macroSummary, reloadMacros, useMacros } from '../data/macros';

const MOUSE_BUTTONS: [evdev: string, label: string, cap: string][] = [
  ['BTN_LEFT', 'Left click', 'L'],
  ['BTN_RIGHT', 'Right click', 'R'],
  ['BTN_MIDDLE', 'Middle click', 'M'],
  ['BTN_SIDE', 'Back (button 4)', 'M4'],
  ['BTN_EXTRA', 'Forward (button 5)', 'M5'],
];
const MAX_STEPS = 1000;
const MAX_PAUSE = 60000;
const REPEATS: MacroRepeat[] = ['once', 'while_held', 'toggle'];

const keyLabel = (k: string) =>
  MOUSE_BUTTONS.find(([e]) => e === k)?.[1] ?? keyByEvdev(k)?.label ?? k.replace(/^KEY_/, '');
const keyCap = (k: string) =>
  MOUSE_BUTTONS.find(([e]) => e === k)?.[2] ?? keyByEvdev(k)?.cap ?? k.replace(/^KEY_/, '');

/** The macro being edited; id is null until it is first saved. */
type Draft = MacroInput & { id: string | null };
const toDraft = (m: Macro): Draft => ({ id: m.id, name: m.name, repeat: m.repeat, steps: m.steps.map((s) => ({ ...s })) });
const body = (d: Draft): MacroInput => ({ name: d.name, repeat: d.repeat, steps: d.steps });
const sameAs = (d: Draft, m: Macro | undefined) => !!m && JSON.stringify(body(d)) === JSON.stringify(body(toDraft(m)));
const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

/**
 * Record, edit and save macros. A macro plays only from a key bound to it on a remapped device
 * (the backend has no way to play one on request), so nothing here types anything.
 */
export function MacrosPage() {
  const { macros, error } = useMacros();
  const [draft, setDraft] = useState<Draft | null>(null);
  const [query, setQuery] = useState('');
  const [recording, setRecording] = useState(false);
  const [keepTiming, setKeepTiming] = useState(true);
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [status, setStatus] = useState<{ kind: 'ok' | 'info' | 'error'; text: string } | null>(null);

  const stepCount = useRef(0);
  stepCount.current = draft?.steps.length ?? 0;
  const saved = draft?.id ? macros?.find((m) => m.id === draft.id) : undefined;
  const dirty = !!draft && (draft.id === null || !sameAs(draft, saved));
  const q = query.trim().toLowerCase();
  const listed = (macros ?? []).filter((m) => !q || m.name.toLowerCase().includes(q));

  // Open the first macro once they load, or after the open one is deleted.
  useEffect(() => {
    if (draft === null && macros?.length) setDraft(toDraft(macros[0]));
  }, [macros, draft]);

  useEffect(() => {
    if (!confirmDelete) return;
    const t = setTimeout(() => setConfirmDelete(false), 4000);
    return () => clearTimeout(t);
  }, [confirmDelete]);

  // Record key presses and releases, with the pause before each one.
  useEffect(() => {
    if (!recording) return;
    (document.activeElement as HTMLElement | null)?.blur();
    const held = new Set<string>();
    let last: number | null = null;
    const record = (e: KeyboardEvent, down: boolean) => {
      e.preventDefault();
      e.stopPropagation();
      const key = keyByCode(e.code);
      if (!key || e.repeat) return;
      // A key already down when recording started only has its release: skip it.
      if (down === held.has(key.evdev)) return;
      if (down) held.add(key.evdev);
      else held.delete(key.evdev);
      const now = performance.now();
      const steps: MacroStep[] = [];
      if (last !== null && keepTiming) {
        const ms = Math.min(MAX_PAUSE, Math.round(now - last));
        if (ms > 0) steps.push({ delay: ms });
      }
      last = now;
      steps.push({ key: key.evdev, down });
      if (stepCount.current + steps.length > MAX_STEPS) {
        setRecording(false);
        setStatus({ kind: 'info', text: `A macro can have at most ${MAX_STEPS} steps, so recording stopped.` });
        return;
      }
      stepCount.current += steps.length;
      setDraft((d) => d && { ...d, steps: [...d.steps, ...steps] });
    };
    const onDown = (e: KeyboardEvent) => record(e, true);
    const onUp = (e: KeyboardEvent) => record(e, false);
    const onBlur = () => setRecording(false);
    window.addEventListener('keydown', onDown, true);
    window.addEventListener('keyup', onUp, true);
    window.addEventListener('blur', onBlur);
    return () => {
      window.removeEventListener('keydown', onDown, true);
      window.removeEventListener('keyup', onUp, true);
      window.removeEventListener('blur', onBlur);
      // Keys still down when recording stops are released at the end.
      if (held.size) {
        const ups = [...held].map((key) => ({ key, down: false }));
        setDraft((d) => d && { ...d, steps: [...d.steps, ...ups] });
      }
    };
  }, [recording, keepTiming]);

  const blockedByChanges = () => {
    if (!dirty) return false;
    setStatus({ kind: 'info', text: 'Save or discard the changes to this macro first.' });
    return true;
  };

  const open = (m: Macro) => {
    if (m.id === draft?.id || blockedByChanges()) return;
    setRecording(false);
    setConfirmDelete(false);
    setStatus(null);
    setDraft(toDraft(m));
  };

  const newMacro = () => {
    if (blockedByChanges()) return;
    setConfirmDelete(false);
    setStatus(null);
    setDraft({ id: null, name: `Macro ${(macros?.length ?? 0) + 1}`, repeat: 'once', steps: [] });
  };

  const discard = () => {
    setRecording(false);
    setStatus(null);
    setDraft(saved ? toDraft(saved) : macros?.[0] ? toDraft(macros[0]) : null);
  };

  const edit = (patch: Partial<Draft>) => setDraft((d) => d && { ...d, ...patch });
  const editSteps = (fn: (steps: MacroStep[]) => MacroStep[]) => setDraft((d) => d && { ...d, steps: fn(d.steps) });

  const save = async () => {
    if (!draft) return;
    setBusy(true);
    try {
      const result = draft.id ? await api.updateMacro(draft.id, body(draft)) : await api.createMacro(body(draft));
      await reloadMacros();
      setDraft(toDraft(result));
      setStatus({
        kind: 'ok',
        text: 'Saved. To use it, open a device, go to Customize, pick a key and choose this macro under Macros.',
      });
    } catch (e) {
      setStatus({ kind: 'error', text: errorText(e) });
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    if (!draft) return;
    if (draft.id === null) return discard();
    if (!confirmDelete) return setConfirmDelete(true);
    setConfirmDelete(false);
    setBusy(true);
    try {
      await api.deleteMacro(draft.id);
      await reloadMacros();
      setStatus({ kind: 'ok', text: `Deleted “${draft.name}”. Keys bound to it are back to their default.` });
      setDraft(null);
    } catch (e) {
      setStatus({ kind: 'error', text: errorText(e) });
    } finally {
      setBusy(false);
    }
  };

  const canSave = !!draft && dirty && !!draft.name.trim() && !recording && !busy;

  return (
    <div className="p-8 h-full flex flex-col gap-8">
      <div className="flex justify-between items-end shrink-0 gap-6">
        <div>
          <h1 className="text-4xl font-display font-bold tracking-tight">MACRO EDITOR</h1>
          <p className="text-white/40 text-sm mt-1">
            Record key presses and pauses, then bind the macro to a key on a device's Customize tab.
          </p>
        </div>
        <button
          onClick={newMacro}
          className="px-6 py-2 rounded-lg bg-acid text-charcoal font-bold text-xs uppercase tracking-widest hover:brightness-110 transition-all flex items-center gap-2 shrink-0"
        >
          <Plus size={16} />
          New Macro
        </button>
      </div>

      <div className="flex-1 flex gap-6 overflow-hidden min-h-0">
        {/* Saved macros */}
        <div className="w-72 shrink-0 flex flex-col gap-4">
          <div className="relative">
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search macros..."
              aria-label="Search macros"
              className="w-full bg-surface border border-border rounded-lg px-10 py-3 text-xs font-medium outline-none focus:border-acid/50 transition-colors"
            />
            <Search size={14} className="absolute left-4 top-1/2 -translate-y-1/2 text-white/20" />
          </div>
          <div className="flex-1 overflow-y-auto custom-scrollbar space-y-2">
            {draft && draft.id === null && (
              <div className="p-4 rounded-lg border bg-acid/10 border-acid/30 text-acid">
                <div className="text-xs font-bold truncate">{draft.name || 'Untitled macro'}</div>
                <div className="text-[10px] uppercase tracking-widest mt-1 opacity-60">Not saved yet</div>
              </div>
            )}
            {macros === null ? (
              <p className="text-xs text-white/30 px-1">Loading macros…</p>
            ) : listed.length ? (
              listed.map((m) => {
                const active = m.id === draft?.id;
                return (
                  <button
                    key={m.id}
                    onClick={() => open(m)}
                    className={`w-full text-left p-4 rounded-lg border transition-all ${
                      active ? 'bg-acid/10 border-acid/30 text-acid' : 'bg-surface border-border text-white/40 hover:border-white/20'
                    }`}
                  >
                    <div className="text-xs font-bold truncate">
                      {m.name}
                      {active && dirty && <span className="text-amber-300"> · edited</span>}
                    </div>
                    <div className="text-[10px] uppercase tracking-widest mt-1 opacity-60">{macroSummary(m.steps)}</div>
                  </button>
                );
              })
            ) : error || q || draft?.id !== null ? (
              <p className="text-xs leading-relaxed text-white/40 px-1">
                {error ?? (q ? `No macro matches “${query}”.` : 'No macros yet. Press New Macro to record one.')}
              </p>
            ) : null}
          </div>
        </div>

        {/* Editor */}
        <div className="glass-card flex-1 flex flex-col p-0 overflow-hidden min-w-0">
          {!draft ? (
            <div className="flex-1 flex flex-col items-center justify-center gap-3 text-center p-8">
              <ListVideo className="w-8 h-8 text-white/20" />
              <p className="text-sm text-white/50 max-w-sm">
                A macro is a list of key presses and pauses. Bound to a key, it plays when you press that key.
              </p>
            </div>
          ) : (
            <>
              <div className="p-6 border-b border-white/5 bg-white/2 space-y-4">
                <input
                  value={draft.name}
                  onChange={(e) => edit({ name: e.target.value })}
                  maxLength={60}
                  placeholder="Macro name"
                  aria-label="Macro name"
                  className="w-full bg-transparent text-xl font-display font-bold tracking-wide outline-none border-b border-transparent focus:border-acid/40 pb-1"
                />
                <div className="flex flex-wrap gap-2">
                  {REPEATS.map((r) => (
                    <button
                      key={r}
                      onClick={() => edit({ repeat: r })}
                      className={`px-3 py-1.5 rounded-full border text-[10px] font-bold uppercase tracking-widest transition-colors ${
                        draft.repeat === r
                          ? 'bg-acid/10 border-acid/40 text-acid'
                          : 'bg-surface border-border text-white/40 hover:text-white'
                      }`}
                    >
                      {REPEAT_LABELS[r]}
                    </button>
                  ))}
                </div>
              </div>

              <div className="px-6 py-3 border-b border-white/5 flex flex-wrap items-center gap-3">
                <button
                  onClick={() => setRecording((r) => !r)}
                  className={`px-4 py-2 rounded-lg border font-bold text-[10px] uppercase tracking-widest flex items-center gap-2 transition-all ${
                    recording
                      ? 'bg-red-500 border-red-500 text-white animate-pulse'
                      : 'bg-red-500/10 border-red-500/30 text-red-400 hover:bg-red-500/20'
                  }`}
                >
                  {recording ? <Square size={12} /> : <Circle size={12} />}
                  {recording ? 'Stop' : 'Record'}
                </button>
                <label className={`flex items-center gap-2 text-[10px] font-bold uppercase tracking-widest ${recording ? 'text-white/20' : 'text-white/40'}`}>
                  <input
                    type="checkbox"
                    checked={keepTiming}
                    disabled={recording}
                    onChange={(e) => setKeepTiming(e.target.checked)}
                    className="accent-[var(--color-acid,#b4ff39)]"
                  />
                  Record pauses
                </label>
                <span className="h-5 w-px bg-white/10" />
                <button
                  onClick={() => editSteps((s) => [...s, { delay: 100 }])}
                  disabled={recording || draft.steps.length >= MAX_STEPS}
                  className="px-3 py-2 rounded-lg bg-surface border border-border text-[10px] font-bold uppercase tracking-widest text-white/60 hover:text-white disabled:opacity-30 flex items-center gap-2"
                >
                  <Timer size={12} /> Add pause
                </button>
                <select
                  value=""
                  disabled={recording || draft.steps.length + 2 > MAX_STEPS}
                  onChange={(e) => {
                    const key = e.target.value;
                    if (key) editSteps((s) => [...s, { key, down: true }, { key, down: false }]);
                  }}
                  aria-label="Add a mouse click"
                  className="px-3 py-2 rounded-lg bg-surface border border-border text-[10px] font-bold uppercase tracking-widest text-white/60 outline-none disabled:opacity-30"
                >
                  <option value="">Add a click…</option>
                  {MOUSE_BUTTONS.map(([evdev, label]) => (
                    <option key={evdev} value={evdev}>
                      {label}
                    </option>
                  ))}
                </select>
                {draft.steps.length > 0 && (
                  <button
                    onClick={() => editSteps(() => [])}
                    disabled={recording}
                    className="ml-auto px-3 py-2 rounded-lg text-[10px] font-bold uppercase tracking-widest text-white/30 hover:text-red-300 disabled:opacity-30"
                  >
                    Clear steps
                  </button>
                )}
              </div>

              <div className="flex-1 overflow-y-auto custom-scrollbar p-6">
                {recording && (
                  <div className="mb-4 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-2 text-xs text-red-200">
                    Recording: press keys, then click Stop. Keys you press now don't reach the page.
                  </div>
                )}
                {draft.steps.length === 0 ? (
                  <p className="text-sm text-white/40 leading-relaxed max-w-lg">
                    Press Record and type. Every key press and release is added, with the pause before it. You can
                    also add pauses and mouse clicks by hand.
                  </p>
                ) : (
                  <ol className="flex flex-wrap gap-2">
                    {draft.steps.map((step, i) => (
                      <li
                        key={i}
                        className={`group relative flex items-center gap-2 rounded-lg border px-3 py-2 ${
                          isPause(step) ? 'border-dashed border-border bg-surface' : step.down ? 'border-acid/30 bg-acid/5' : 'border-acid/15 bg-transparent'
                        }`}
                      >
                        {isPause(step) ? (
                          <>
                            <Timer size={12} className="text-white/30" />
                            <input
                              type="number"
                              min={0}
                              max={MAX_PAUSE}
                              value={step.delay}
                              disabled={recording}
                              aria-label={`Pause ${i + 1} in milliseconds`}
                              onChange={(e) => {
                                const ms = Math.max(0, Math.min(MAX_PAUSE, Math.round(Number(e.target.value) || 0)));
                                editSteps((s) => s.map((x, j) => (j === i ? { delay: ms } : x)));
                              }}
                              className="w-16 bg-transparent font-mono text-xs text-white/70 outline-none"
                            />
                            <span className="text-[10px] text-white/30">ms</span>
                          </>
                        ) : (
                          <span title={`${keyLabel(step.key)} ${step.down ? 'down' : 'up'}`} className="flex items-center gap-2">
                            <span className={`font-mono text-sm font-bold ${step.down ? 'text-acid' : 'text-acid/50'}`}>
                              {keyCap(step.key)}
                            </span>
                            <span className="text-[9px] font-bold uppercase tracking-widest text-white/40">
                              {step.down ? '↓ down' : '↑ up'}
                            </span>
                          </span>
                        )}
                        <button
                          onClick={() => editSteps((s) => s.filter((_, j) => j !== i))}
                          disabled={recording}
                          aria-label={`Remove step ${i + 1}`}
                          className="text-white/20 hover:text-red-300 disabled:hidden"
                        >
                          <X size={12} />
                        </button>
                      </li>
                    ))}
                  </ol>
                )}
                <div className="mt-8 space-y-2 text-[11px] leading-relaxed text-white/35 max-w-2xl">
                  <p>
                    {macroSummary(draft.steps)} in total. A macro plays on the device whose key it's bound to, while
                    Apply to device is on there. It never plays from this page.
                  </p>
                  <p>
                    The browser can't record shortcuts your desktop takes first (such as Super combos), or keys the
                    keyboard handles itself, such as Fn and some media keys.
                  </p>
                </div>
              </div>

              <div className="p-6 border-t border-white/5 bg-white/2 flex items-center gap-4">
                {status ? (
                  <p
                    className={`text-xs leading-relaxed min-w-0 ${
                      status.kind === 'ok' ? 'text-emerald-300' : status.kind === 'info' ? 'text-amber-200' : 'text-red-300'
                    }`}
                  >
                    {status.text}
                  </p>
                ) : dirty ? (
                  <p className="text-xs text-white/40">Unsaved changes</p>
                ) : (
                  <p className="text-xs text-white/30">{saved ? 'Saved' : ''}</p>
                )}
                <div className="ml-auto flex gap-3 shrink-0">
                  <button
                    onClick={remove}
                    disabled={busy || recording}
                    className={`px-4 py-2 rounded-lg border text-xs font-bold uppercase tracking-widest flex items-center gap-2 transition-colors disabled:opacity-30 ${
                      confirmDelete
                        ? 'bg-red-500/20 border-red-500/50 text-red-300'
                        : 'bg-surface border-border text-white/40 hover:text-red-300'
                    }`}
                  >
                    <Trash2 size={14} />
                    {draft.id === null ? 'Discard' : confirmDelete ? 'Click again to delete' : 'Delete'}
                  </button>
                  {dirty && draft.id !== null && (
                    <button
                      onClick={discard}
                      disabled={busy}
                      className="px-4 py-2 rounded-lg bg-surface border border-border text-xs font-bold uppercase tracking-widest hover:border-white/20 transition-colors disabled:opacity-30"
                    >
                      Discard changes
                    </button>
                  )}
                  <button
                    onClick={save}
                    disabled={!canSave}
                    className="px-6 py-2 rounded-lg bg-acid text-charcoal font-bold text-xs uppercase tracking-widest hover:brightness-110 transition-all flex items-center gap-2 disabled:opacity-30 disabled:hover:brightness-100"
                  >
                    <Save size={14} />
                    {busy ? 'Saving…' : 'Save Macro'}
                  </button>
                </div>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
