import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it } from 'vitest';
import { ThemePicker } from './ThemePicker';
import { THEMES, THEME_KEY, applyTheme, savedTheme, themeById } from '../data/themes';

const root = document.documentElement;
const accent = () => root.style.getPropertyValue('--color-acid');

afterEach(() => {
  localStorage.removeItem(THEME_KEY);
  applyTheme(THEMES[0]);
});

describe('the theme picker', () => {
  it('shows a theme as soon as it is picked, and remembers it', async () => {
    render(<ThemePicker />);
    expect(screen.getByRole('radio', { name: /^Acid/ })).toHaveAttribute('aria-checked', 'true');

    await userEvent.click(screen.getByRole('radio', { name: /^Glacier/ }));
    expect(screen.getByRole('radio', { name: /^Glacier/ })).toHaveAttribute('aria-checked', 'true');
    expect(screen.getByRole('radio', { name: /^Acid/ })).toHaveAttribute('aria-checked', 'false');
    expect(root.dataset.theme).toBe('glacier');
    expect(accent()).toBe('#3DDCFF');
    expect(root.style.getPropertyValue('--color-surface')).toBe('#141A21');
    expect(localStorage.getItem(THEME_KEY)).toBe('glacier');

    // The default isn't stored: a browser that never picked one gets Acid.
    await userEvent.click(screen.getByRole('radio', { name: /^Acid/ }));
    expect(accent()).toBe('#00FF41');
    expect(localStorage.getItem(THEME_KEY)).toBeNull();
  });

  it('opens on the theme picked last', () => {
    localStorage.setItem(THEME_KEY, 'ember');
    render(<ThemePicker />);
    expect(screen.getByRole('radio', { name: /^Ember/ })).toHaveAttribute('aria-checked', 'true');
  });

  it('falls back to Acid for a theme it doesn’t have', () => {
    localStorage.setItem(THEME_KEY, 'no-such-theme');
    expect(savedTheme().id).toBe('acid');
    expect(themeById(undefined).id).toBe('acid');
  });

  it('keeps every accent bright enough for dark text on it', () => {
    // Buttons in the accent use the background colour for their text.
    const luminance = (hex: string) => {
      const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
      const lin = (c: number) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
      return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
    };
    for (const theme of THEMES) {
      const contrast = (luminance(theme.accent) + 0.05) / (luminance(theme.background) + 0.05);
      expect(contrast, theme.name).toBeGreaterThanOrEqual(4.5);
    }
    expect(new Set(THEMES.map((t) => t.id)).size).toBe(THEMES.length);
  });
});
