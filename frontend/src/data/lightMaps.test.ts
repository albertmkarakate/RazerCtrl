import { describe, expect, it } from 'vitest';
import { catalog } from './catalog';
import { LIGHT_MAPS } from './lightMaps';

describe.each(Object.entries(LIGHT_MAPS))('light map %s', (id, map) => {
  const device = catalog.find((d) => d.id === id);
  const hotspots = new Set(device?.hotspots.map((h) => h.id));

  it('belongs to a catalog device', () => {
    expect(device).toBeDefined();
  });

  it('lights only controls the device has', () => {
    for (const key of map.keys ?? []) expect(hotspots, key).toContain(key);
    for (const led of map.leds ?? []) if (led.key) expect(hotspots, led.label).toContain(led.key);
  });

  it('has each LED once', () => {
    const cells = (map.leds ?? []).map((l) => `${l.row},${l.col}`);
    expect(new Set(cells).size).toBe(cells.length);
    const keys = (map.leds ?? []).flatMap((l) => (l.key ? [l.key] : []));
    expect(new Set(keys).size).toBe(keys.length);
  });
});

describe('the Redragon K587 PRO', () => {
  const map = LIGHT_MAPS['redragon-k587-pro'];
  const leds = map.leds ?? [];

  it('lights its 87 main keys and G1, G4 and G5', () => {
    expect(leds).toHaveLength(90);
    expect(map.keys).toEqual(leds.map((l) => l.key));
    expect(map.keys).toEqual(expect.arrayContaining(['esc', 'space', 'arrow-right', 'g1', 'g4', 'g5']));
  });

  it('leaves out the lights the keyboard sets itself: M1, G2 and G3', () => {
    for (const key of ['m1', 'g2', 'g3']) expect(map.keys).not.toContain(key);
  });

  it('fits the 6 x 21 frame the keyboard takes', () => {
    for (const led of leds) {
      expect(led.row).toBeGreaterThanOrEqual(0);
      expect(led.row).toBeLessThan(6);
      expect(led.col).toBeGreaterThanOrEqual(0);
      expect(led.col).toBeLessThan(21);
    }
  });

  it('puts each key at its slot: column * 6 + row', () => {
    const at = (key: string) => leds.find((l) => l.key === key)!;
    expect(at('esc')).toMatchObject({ row: 0, col: 0, label: 'ESC' });
    expect(at('backtick')).toMatchObject({ row: 1, col: 0, label: '`' });
    expect(at('arrow-right')).toMatchObject({ row: 5, col: 16, label: '→' }); // slot 101
    expect(at('g1')).toMatchObject({ row: 1, col: 17 }); // slot 103
  });
});
