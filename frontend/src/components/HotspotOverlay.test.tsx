import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { HotspotOverlay } from './HotspotOverlay';

const HOTSPOTS = [
  { id: 'key-01', x: 20, y: 30, size: 'lg' as const, code: 'KEY_1' },
  { id: 'key-02', x: 40, y: 30, size: 'lg' as const, code: 'KEY_2' },
  { id: 'dpi-cycle', x: 60, y: 50, fixed: true },
  { id: 'top-btn-1', x: 80, y: 50 },
];

describe('HotspotOverlay', () => {
  it('marks bound, fixed and selected controls', () => {
    render(
      <HotspotOverlay
        hotspots={HOTSPOTS}
        selectedButton="key-02"
        onSelect={() => {}}
        bindings={{ 'key-01': 'key:KEY_W' }}
      />,
    );
    const bound = screen.getByTitle('Key 01 → W');
    expect(bound).toHaveClass('hotspot', 'hotspot-lg', 'is-bound');
    expect(bound).toHaveTextContent('01W');
    expect(screen.getByTitle('Key 02 → Default')).toHaveClass('is-selected');
    expect(screen.getByTitle('DPI Cycle (handled by the device)')).toHaveClass('is-fixed');
    // A control whose code isn't known yet can still be detected and bound.
    expect(screen.getByTitle('Top Btn 1 → Default')).not.toHaveClass('is-fixed');
  });

  it('places markers on the zoomed part of the artwork', () => {
    render(<HotspotOverlay hotspots={HOTSPOTS} selectedButton={null} onSelect={() => {}} view={{ x: 10, y: 20, size: 50 }} />);
    const marker = screen.getByTitle('Key 01 → Default');
    expect(marker.style.left).toBe('20%');
    expect(marker.style.top).toBe('20%');
    expect(marker.style.getPropertyValue('--s')).toBe('2');
  });

  it('selects a control when its marker is clicked', () => {
    const onSelect = vi.fn();
    render(<HotspotOverlay hotspots={HOTSPOTS} selectedButton={null} onSelect={onSelect} />);
    fireEvent.click(screen.getByTitle('Key 02 → Default'));
    expect(onSelect).toHaveBeenCalledWith('key-02');
  });
});
