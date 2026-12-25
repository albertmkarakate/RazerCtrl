import type { Glyph as GlyphData } from '../data/bindings';

/** Draws a binding glyph: keycap text, or an icon sized to the surrounding font. */
export function Glyph({ glyph, className = '' }: { glyph: GlyphData; className?: string }) {
  if ('icon' in glyph) {
    const Icon = glyph.icon;
    return <Icon className={`inline-block w-[1.1em] h-[1.1em] shrink-0 ${className}`} strokeWidth={2.4} aria-hidden />;
  }
  return <span className={className}>{glyph.text}</span>;
}
