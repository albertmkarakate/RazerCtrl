/**
 * The app's colour themes. Each sets four colours on the page root: the accent (`acid` in class
 * names: buttons, active items, glows), the background, the panels and the lines between them.
 * Every other colour is the accent or white mixed with transparency, so it follows the theme.
 * The accents are bright, so text on them stays dark in every theme.
 */
export interface Theme {
  id: string;
  name: string;
  /** One line for the picker. */
  blurb: string;
  accent: string;
  background: string;
  surface: string;
  border: string;
}

export const THEMES: Theme[] = [
  { id: 'acid', name: 'Acid', blurb: 'Neon green on black, the original', accent: '#00FF41', background: '#0D0D0D', surface: '#1A1A1A', border: '#2A2A2A' },
  { id: 'glacier', name: 'Glacier', blurb: 'Ice blue on cold slate', accent: '#3DDCFF', background: '#0A0D11', surface: '#141A21', border: '#24303C' },
  { id: 'ultraviolet', name: 'Ultraviolet', blurb: 'Violet on deep plum', accent: '#B26BFF', background: '#0D0B12', surface: '#18141F', border: '#2C2438' },
  { id: 'crimson', name: 'Crimson', blurb: 'Signal red on near-black', accent: '#FF3B5C', background: '#110B0C', surface: '#1D1415', border: '#362226' },
  { id: 'ember', name: 'Ember', blurb: 'Molten orange on warm charcoal', accent: '#FF7A1A', background: '#100C0A', surface: '#1C1613', border: '#33271F' },
  { id: 'solar', name: 'Solar', blurb: 'Gold on dark bronze', accent: '#FFC93C', background: '#0F0E0A', surface: '#1B1913', border: '#322D20' },
  { id: 'graphite', name: 'Graphite', blurb: 'White on graphite, no colour', accent: '#E8E8E8', background: '#0E0E0F', surface: '#19191B', border: '#2D2D30' },
];

export const DEFAULT_THEME = THEMES[0];

/** Where the theme is remembered, in this browser. */
export const THEME_KEY = 'razerctrl.theme';

export function themeById(id: string | null | undefined): Theme {
  return THEMES.find((t) => t.id === id) ?? DEFAULT_THEME;
}

/** The theme picked last in this browser, or Acid. */
export function savedTheme(): Theme {
  try {
    return themeById(localStorage.getItem(THEME_KEY));
  } catch {
    return DEFAULT_THEME;
  }
}

/** Shows a theme: sets its colours on the page root, where every class reads them. */
export function applyTheme(theme: Theme, root: HTMLElement = document.documentElement) {
  root.dataset.theme = theme.id;
  root.style.setProperty('--color-acid', theme.accent);
  root.style.setProperty('--color-charcoal', theme.background);
  root.style.setProperty('--color-surface', theme.surface);
  root.style.setProperty('--color-border', theme.border);
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', theme.background);
}

/** Shows a theme and remembers it. */
export function chooseTheme(theme: Theme) {
  applyTheme(theme);
  try {
    if (theme.id === DEFAULT_THEME.id) localStorage.removeItem(THEME_KEY);
    else localStorage.setItem(THEME_KEY, theme.id);
  } catch {
    // Storage can be off; the theme still shows until the page reloads.
  }
}
