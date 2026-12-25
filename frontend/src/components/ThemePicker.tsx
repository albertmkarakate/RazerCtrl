import { useState } from 'react';
import { Check } from 'lucide-react';
import { THEMES, chooseTheme, savedTheme, type Theme } from '../data/themes';

/** A small picture of a theme: its background, a panel with a line in the accent, and a lit dot. */
function Swatch({ theme }: { theme: Theme }) {
  return (
    <div
      aria-hidden="true"
      className="relative h-16 rounded-lg overflow-hidden border"
      style={{ background: theme.background, borderColor: theme.border }}
    >
      <div className="absolute inset-y-2 left-2 w-7 rounded-md" style={{ background: theme.surface }}>
        <div className="mx-auto mt-2 w-3 h-1 rounded-full" style={{ background: theme.accent }} />
        <div className="mx-auto mt-1.5 w-3 h-1 rounded-full opacity-25 bg-white" />
        <div className="mx-auto mt-1.5 w-3 h-1 rounded-full opacity-25 bg-white" />
      </div>
      <div
        className="absolute right-3 top-3 w-5 h-5 rounded-full"
        style={{ background: theme.accent, boxShadow: `0 0 12px ${theme.accent}` }}
      />
      <div className="absolute left-12 right-3 bottom-3 h-1.5 rounded-full" style={{ background: theme.border }}>
        <div className="h-full w-2/3 rounded-full" style={{ background: theme.accent }} />
      </div>
    </div>
  );
}

/** The System page's theme choice. Picking one shows it at once and remembers it in this browser. */
export function ThemePicker() {
  const [current, setCurrent] = useState(() => savedTheme().id);
  return (
    <section aria-labelledby="theme-heading" className="space-y-4">
      <div>
        <h2 id="theme-heading" className="text-xs font-bold uppercase tracking-widest text-white/60">
          Theme
        </h2>
        <p className="text-xs text-white/40 mt-1">The app's colours. Your choice is kept in this browser.</p>
      </div>
      <div role="radiogroup" aria-labelledby="theme-heading" className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-3">
        {THEMES.map((theme) => {
          const picked = theme.id === current;
          return (
            <button
              key={theme.id}
              role="radio"
              aria-checked={picked}
              onClick={() => {
                chooseTheme(theme);
                setCurrent(theme.id);
              }}
              className={`text-left rounded-xl border p-2.5 transition-colors ${
                picked ? 'border-acid/60 bg-acid/5' : 'border-white/5 bg-glass hover:border-white/20'
              }`}
            >
              <Swatch theme={theme} />
              <div className="flex items-center justify-between mt-2.5 px-0.5">
                <span className="text-sm font-display font-bold">{theme.name}</span>
                {picked && <Check size={14} className="text-acid" aria-hidden="true" />}
              </div>
              <div className="text-[10px] text-white/40 px-0.5 mt-0.5 leading-snug">{theme.blurb}</div>
            </button>
          );
        })}
      </div>
    </section>
  );
}
