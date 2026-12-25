/**
 * The app's logo. The mark is a C ring around a keycap with a slider in it, and a knob in the C's
 * opening: the controls the app sets. It's drawn in the current colour, so it takes the theme's
 * accent; public/razerctrl.svg is the same mark for the desktop icon, in the default green.
 */
export function CtrlMark({ size = 32, className = '', label }: { size?: number; className?: string; label?: string }) {
  return (
    <svg
      viewBox="0 0 48 48"
      width={size}
      height={size}
      className={className}
      role={label ? 'img' : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
    >
      <path d="M40.89 33.75A19.5 19.5 0 1 1 40.89 14.25" fill="none" stroke="currentColor" strokeWidth="8" />
      <rect x="15.5" y="17" width="14" height="14" rx="3" fill="none" stroke="currentColor" strokeWidth="2.4" />
      <path d="M22.5 19.6v8.8" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" />
      <circle cx="22.5" cy="24" r="3" fill="currentColor" />
      <circle cx="35" cy="24" r="3.2" fill="currentColor" />
    </svg>
  );
}

/** The mark and the name, as the sidebar and the dashboard show them. */
export function CtrlLogo({ size = 28, className = '' }: { size?: number; className?: string }) {
  return (
    <span className={`inline-flex items-center gap-2.5 whitespace-nowrap ${className}`}>
      <CtrlMark size={size} className="text-acid icon-glow shrink-0" />
      <span className="font-display font-black italic tracking-tighter text-white" style={{ fontSize: size * 0.75 }}>
        CTRL
      </span>
    </span>
  );
}
