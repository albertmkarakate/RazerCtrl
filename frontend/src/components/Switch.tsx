/** An on/off switch (role="switch"), as used across the app. */
export function Switch({
  on,
  label,
  disabled,
  onChange,
}: {
  on: boolean;
  label: string;
  disabled?: boolean;
  onChange: (on: boolean) => void;
}) {
  return (
    <button
      role="switch"
      aria-checked={on}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!on)}
      className={`relative w-10 h-5 shrink-0 rounded-full border transition-colors disabled:opacity-40 ${
        on ? 'bg-acid/30 border-acid' : 'bg-surface border-border'
      }`}
    >
      <span className={`absolute top-0.5 w-3.5 h-3.5 rounded-full transition-all ${on ? 'left-5 bg-acid' : 'left-0.5 bg-white/40'}`} />
    </button>
  );
}
