import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { Keyboard, ListVideo, Search, X } from 'lucide-react';
import { Glyph } from './Glyph';
import { COMBO_MODIFIERS, KEYS, KEY_GROUPS, keyByCode, type KeyDef } from '../data/keys';
import {
  ACTION_CATEGORIES,
  MAX_TEXT,
  PASSTHROUGH,
  STICK_MODES,
  TYPE_TEXT,
  UNAVAILABLE_ACTIONS,
  actionHint,
  bindingGlyph,
  bindingHint,
  bindingLabel,
  hotspotLabel,
  isBound,
  isStickCode,
  keysBinding,
  macroBinding,
  parseBinding,
  textBinding,
  textProblem,
} from '../data/bindings';
import { formatButtonId } from '../data/catalog';
import { REPEAT_LABELS, macroSummary, useMacros } from '../data/macros';
import type { Macro } from '../api';

const KEYBOARD = 'Keyboard';
const MACROS = 'Macros';
const ACTION_NAMES = ACTION_CATEGORIES.map((c) => c.name);
// Macros sit after Mouse, where the old placeholder Macros actions were.
const CATEGORIES = [KEYBOARD, ...ACTION_NAMES.slice(0, 1), MACROS, ...ACTION_NAMES.slice(1)];
const MODIFIER_FLAGS = [
  ['ctrlKey', 'KEY_LEFTCTRL'],
  ['shiftKey', 'KEY_LEFTSHIFT'],
  ['altKey', 'KEY_LEFTALT'],
  ['metaKey', 'KEY_LEFTMETA'],
] as const;

interface Props {
  /** Selected control's hotspot id, or null when nothing is selected. */
  buttonId: string | null;
  binding: string | undefined;
  onChange: (binding: string) => void;
  /** evdev code of the selected control, for its keycap label. */
  code?: string;
  /** Shown under the control, e.g. why its binding won't reach the device. */
  note?: string;
  /** Shown under the control's name: what it sends, and finding that out (DetectControl). */
  detect?: ReactNode;
}

/**
 * Choose what a control does: a captured key press, any keyboard key or combo, or an action.
 * A controller stick instead gets a stick mode (mouse pointer, scroll, WASD, arrow keys).
 */
export function BindingPicker({ buttonId, binding, onChange, code, note, detect }: Props) {
  const [category, setCategory] = useState(KEYBOARD);
  const [query, setQuery] = useState('');
  const [mods, setMods] = useState<string[]>([]);
  const [capturing, setCapturing] = useState(false);
  // Type Text's text, while it is being written (null when the field is closed).
  const [text, setText] = useState<string | null>(null);
  const { macros, error: macrosError } = useMacros();
  const onChangeRef = useRef(onChange);
  onChangeRef.current = onChange;

  // Stop capturing when another control is selected.
  useEffect(() => setCapturing(false), [buttonId]);

  // Capture the next key press (with held modifiers). A modifier pressed and released alone binds itself.
  useEffect(() => {
    if (!capturing) return;
    const held = new Set<string>();
    const finish = (keys: string[]) => {
      onChangeRef.current(keysBinding(keys));
      setCapturing(false);
    };
    const onDown = (e: KeyboardEvent) => {
      e.preventDefault();
      e.stopPropagation();
      if (e.repeat) return;
      const key = keyByCode(e.code);
      if (e.code === 'Escape' && held.size === 0) return setCapturing(false);
      if (!key) return;
      if (key.group === 'Modifiers') {
        held.add(key.evdev);
        return;
      }
      const flagged = MODIFIER_FLAGS.filter(([flag]) => e[flag]).map(([, evdev]) => evdev);
      const families = new Set([...held].map((k) => k.replace(/^KEY_(LEFT|RIGHT)/, '')));
      const extra = flagged.filter((k) => !families.has(k.replace(/^KEY_(LEFT|RIGHT)/, '')));
      finish([...held, ...extra, key.evdev]);
    };
    const onUp = (e: KeyboardEvent) => {
      e.preventDefault();
      e.stopPropagation();
      if (held.size && keyByCode(e.code)?.group === 'Modifiers') finish([...held]);
    };
    const cancel = () => setCapturing(false);
    window.addEventListener('keydown', onDown, true);
    window.addEventListener('keyup', onUp, true);
    window.addEventListener('blur', cancel);
    return () => {
      window.removeEventListener('keydown', onDown, true);
      window.removeEventListener('keyup', onUp, true);
      window.removeEventListener('blur', cancel);
    };
  }, [capturing]);

  useEffect(() => setText(null), [buttonId]);

  const q = query.trim().toLowerCase();
  const matchingKeys = useMemo(
    () =>
      q
        ? KEYS.filter((k) => [k.label, k.cap, k.evdev, k.group].some((s) => s.toLowerCase().includes(q)))
        : [],
    [q],
  );
  const matchingActions = useMemo(
    () => (q ? ACTION_CATEGORIES.flatMap((c) => c.actions).filter((a) => a.toLowerCase().includes(q)) : []),
    [q],
  );

  if (!buttonId) {
    return (
      <div className="glass-card p-5 text-[11px] text-white/40 leading-relaxed">
        Pick a control on the device or in the list to choose what it does.
      </div>
    );
  }

  const glyph = bindingGlyph(binding);
  const bindKey = (key: KeyDef) => onChange(keysBinding([...mods, key.evdev]));
  const toggleMod = (evdev: string) =>
    setMods((m) => (m.includes(evdev) ? m.filter((x) => x !== evdev) : [...m, evdev]));

  const keyGrid = (keys: KeyDef[]) => (
    <div className="grid grid-cols-6 gap-1">
      {keys.map((k) => {
        const value = keysBinding([...mods, k.evdev]);
        return (
          <button
            key={k.evdev}
            title={k.label}
            onClick={() => bindKey(k)}
            className={`h-8 px-1 rounded-md border font-mono text-[11px] truncate transition-colors ${
              binding === value
                ? 'bg-acid text-charcoal border-acid'
                : 'bg-surface border-border text-white/70 hover:border-acid/40 hover:text-white'
            }`}
          >
            {k.cap}
          </button>
        );
      })}
    </div>
  );

  const parsed = parseBinding(binding);
  const problem = text === null ? null : textProblem(text);
  const applyText = () => {
    if (text === null || problem) return;
    onChange(textBinding(text));
    setText(null);
  };
  const textField = (
    <form
      className="mt-1 mb-2 space-y-1.5"
      onSubmit={(e) => {
        e.preventDefault();
        applyText();
      }}
    >
      <div className="flex gap-1.5">
        <input
          autoFocus
          aria-label="Text to type"
          value={text ?? ''}
          maxLength={MAX_TEXT}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => e.key === 'Escape' && setText(null)}
          placeholder="Text to type"
          className="flex-1 min-w-0 bg-surface border border-border rounded-md px-2.5 py-1.5 text-[11px] text-white placeholder:text-white/30 focus:outline-none focus:border-acid/40"
        />
        <button
          type="submit"
          disabled={!!problem}
          className="px-3 rounded-md bg-acid text-charcoal text-[10px] font-bold uppercase tracking-widest disabled:opacity-40"
        >
          Use
        </button>
      </div>
      {problem && text ? <p className="text-[10px] leading-relaxed text-amber-200/80">{problem}</p> : null}
    </form>
  );

  const actionList = (actions: string[]) => (
    <div className="space-y-1">
      {actions.map((a) => {
        const g = bindingGlyph(a);
        const unavailable = UNAVAILABLE_ACTIONS[a];
        const typeText = a === TYPE_TEXT;
        const selected = typeText ? parsed.kind === 'text' : binding === a;
        return (
          <div key={a}>
            <button
              disabled={!!unavailable}
              title={unavailable ?? actionHint(a)}
              onClick={() =>
                typeText ? setText((t) => (t === null ? (parsed.kind === 'text' ? parsed.text : '') : null)) : onChange(a)
              }
              className={`w-full flex items-center gap-3 px-3 py-2 rounded-md border text-left text-[11px] font-bold transition-colors ${
                selected
                  ? 'bg-acid/10 border-acid/40 text-acid'
                  : unavailable
                    ? 'bg-surface border-border text-white/25 cursor-not-allowed'
                    : 'bg-surface border-border text-white/60 hover:border-white/20 hover:text-white'
              }`}
            >
              <span className={`w-8 shrink-0 flex justify-center font-mono text-[10px] ${unavailable ? 'text-white/25' : 'text-acid/80'}`}>
                {g && <Glyph glyph={g} />}
              </span>
              <span className="min-w-0">
                <span className="block truncate">{a}</span>
                {unavailable && (
                  <span className="block text-[10px] leading-snug font-normal text-white/30">
                    {unavailable}
                  </span>
                )}
              </span>
            </button>
            {typeText && text !== null && textField}
          </div>
        );
      })}
    </div>
  );

  const macroList = (list: Macro[]) => (
    <div className="space-y-1">
      {list.map((m) => {
        const value = macroBinding(m.id);
        return (
          <button
            key={m.id}
            onClick={() => onChange(value)}
            title={REPEAT_LABELS[m.repeat]}
            className={`w-full flex items-center gap-3 px-3 py-2 rounded-md border text-left transition-colors ${
              binding === value
                ? 'bg-acid/10 border-acid/40 text-acid'
                : 'bg-surface border-border text-white/60 hover:border-white/20 hover:text-white'
            }`}
          >
            <span className="w-8 shrink-0 flex justify-center text-acid/80">
              <ListVideo className="w-3.5 h-3.5" />
            </span>
            <span className="min-w-0">
              <span className="block truncate text-[11px] font-bold">{m.name}</span>
              <span className="block truncate text-[10px] text-white/35">
                {macroSummary(m.steps)} · {REPEAT_LABELS[m.repeat]}
              </span>
            </span>
          </button>
        );
      })}
    </div>
  );
  const matchingMacros = q ? (macros ?? []).filter((m) => m.name.toLowerCase().includes(q)) : [];

  const stick = isStickCode(code);

  if (stick) {
    const options = [PASSTHROUGH, ...STICK_MODES];
    return (
      <div className="space-y-4">
        <div className="glass-card p-4 space-y-3">
          <div className="flex items-center gap-3">
            <span className="min-w-8 h-8 px-1.5 rounded-md border border-acid/50 bg-charcoal flex items-center justify-center font-mono text-xs font-bold text-white/80">
              {hotspotLabel(buttonId, code)}
            </span>
            <div className="min-w-0">
              <div className="text-xs font-bold uppercase tracking-wider truncate">{formatButtonId(buttonId)}</div>
              <div className="text-[11px] text-white/40 truncate">
                {isBound(binding) ? bindingLabel(binding).replace(/^Stick: /, '') : 'Default (moves the stick in games)'}
              </div>
            </div>
          </div>
          <p className="text-[10px] leading-relaxed text-white/40">
            With a mode on, the stick drives the mouse or keys instead, and games stop seeing it move.
          </p>
          {note && (
            <p className="text-[10px] leading-relaxed text-amber-200/80 bg-amber-500/10 border border-amber-500/20 rounded-md px-2.5 py-2">
              {note}
            </p>
          )}
        </div>
        <div className="space-y-1">
          {options.map((o) => {
            const selected = o === PASSTHROUGH ? !isBound(binding) : binding === o;
            const g = o === PASSTHROUGH ? null : bindingGlyph(o);
            return (
              <button
                key={o}
                onClick={() => onChange(o)}
                className={`w-full flex items-center gap-3 px-3 py-2 rounded-md border text-left text-[11px] font-bold transition-colors ${
                  selected
                    ? 'bg-acid/10 border-acid/40 text-acid'
                    : 'bg-surface border-border text-white/60 hover:border-white/20 hover:text-white'
                }`}
              >
                <span className="w-8 shrink-0 flex justify-center font-mono text-[10px] text-acid/80">
                  {g && <Glyph glyph={g} />}
                </span>
                <span className="truncate">{o === PASSTHROUGH ? 'Default (game stick)' : o.replace(/^Stick: /, '')}</span>
              </button>
            );
          })}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* Selected control */}
      <div className="glass-card p-4 space-y-3">
        <div className="flex items-center gap-3">
          <span className="min-w-8 h-8 px-1.5 rounded-md border border-acid/50 bg-charcoal flex items-center justify-center font-mono text-xs font-bold text-white/80">
            {hotspotLabel(buttonId, code)}
          </span>
          <div className="min-w-0">
            <div className="text-xs font-bold uppercase tracking-wider truncate">{formatButtonId(buttonId)}</div>
            <div className="text-[11px] text-white/40 flex items-center gap-1.5 min-w-0">
              {glyph && (
                <span className="text-acid font-mono">
                  <Glyph glyph={glyph} />
                </span>
              )}
              <span className="truncate">{isBound(binding) ? bindingLabel(binding) : 'Default (not remapped)'}</span>
            </div>
            {bindingHint(binding) && (
              <div className="text-[10px] leading-snug text-white/40 mt-0.5">{bindingHint(binding)}</div>
            )}
          </div>
          {isBound(binding) && (
            <button
              onClick={() => onChange(PASSTHROUGH)}
              className="ml-auto p-1.5 rounded-md text-white/30 hover:text-red-300 hover:bg-red-500/10"
              title="Clear binding"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          )}
        </div>
        {detect}
        <button
          onClick={() => setCapturing((c) => !c)}
          className={`w-full flex items-center justify-center gap-2 py-2.5 rounded-lg border text-[11px] font-bold uppercase tracking-widest transition-colors ${
            capturing
              ? 'border-acid bg-acid/15 text-acid animate-pulse'
              : 'border-border bg-surface text-white/60 hover:border-acid/40 hover:text-acid'
          }`}
        >
          <Keyboard className="w-3.5 h-3.5" />
          {capturing ? 'Press a key or combo… (Esc cancels)' : 'Press a key…'}
        </button>
        {note && (
          <p className="text-[10px] leading-relaxed text-amber-200/80 bg-amber-500/10 border border-amber-500/20 rounded-md px-2.5 py-2">
            {note}
          </p>
        )}
      </div>

      {/* Search */}
      <div className="relative">
        <Search className="w-3.5 h-3.5 absolute left-3 top-1/2 -translate-y-1/2 text-white/30" />
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search keys and actions"
          aria-label="Search keys and actions"
          className="w-full bg-surface border border-border rounded-lg py-2 pl-9 pr-3 text-[11px] text-white placeholder:text-white/30 focus:outline-none focus:border-acid/40"
        />
      </div>

      {q ? (
        <div className="space-y-4">
          {matchingKeys.length > 0 && keyGrid(matchingKeys)}
          {matchingMacros.length > 0 && macroList(matchingMacros)}
          {matchingActions.length > 0 && actionList(matchingActions)}
          {!matchingKeys.length && !matchingActions.length && !matchingMacros.length && (
            <p className="text-[11px] text-white/30">Nothing matches “{query}”.</p>
          )}
        </div>
      ) : (
        <>
          {/* Categories */}
          <div className="flex flex-wrap gap-1.5">
            {CATEGORIES.map((c) => (
              <button
                key={c}
                onClick={() => setCategory(c)}
                className={`px-2.5 py-1 rounded-full border text-[10px] font-bold uppercase tracking-widest transition-colors ${
                  category === c
                    ? 'bg-acid/10 border-acid/30 text-acid'
                    : 'bg-surface border-border text-white/40 hover:text-white'
                }`}
              >
                {c}
              </button>
            ))}
          </div>

          {category === KEYBOARD ? (
            <div className="space-y-4">
              <div className="space-y-1.5">
                <div className="text-[10px] font-bold uppercase tracking-widest text-white/40">Hold with</div>
                <div className="grid grid-cols-4 gap-1">
                  {COMBO_MODIFIERS.map((m) => (
                    <button
                      key={m.evdev}
                      onClick={() => toggleMod(m.evdev)}
                      className={`h-7 rounded-md border text-[10px] font-bold transition-colors ${
                        mods.includes(m.evdev)
                          ? 'bg-acid/15 border-acid/50 text-acid'
                          : 'bg-surface border-border text-white/50 hover:text-white'
                      }`}
                    >
                      {m.symbol} {m.label}
                    </button>
                  ))}
                </div>
              </div>
              {KEY_GROUPS.map((g) => (
                <div key={g} className="space-y-1.5">
                  <div className="text-[10px] font-bold uppercase tracking-widest text-white/40">{g}</div>
                  {keyGrid(KEYS.filter((k) => k.group === g))}
                </div>
              ))}
            </div>
          ) : category === MACROS ? (
            macros === null ? (
              <p className="text-[11px] text-white/30">Loading macros…</p>
            ) : macros.length ? (
              macroList(macros)
            ) : (
              <p className="text-[11px] leading-relaxed text-white/40">
                {macrosError ?? 'No macros yet. Record one on the Macros page, then pick it here.'}
              </p>
            )
          ) : (
            actionList(ACTION_CATEGORIES.find((c) => c.name === category)?.actions ?? [])
          )}
        </>
      )}
    </div>
  );
}
