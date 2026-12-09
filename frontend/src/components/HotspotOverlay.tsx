import type { CSSProperties } from 'react';
import { Hotspot, ViewBox } from './types';
import { Glyph } from './Glyph';
import { bindingGlyph, bindingLabel, hotspotLabel } from '../data/bindings';
import { formatButtonId } from '../data/catalog';

const FULL_VIEW: ViewBox = { x: 0, y: 0, size: 100 };

interface Props {
  hotspots: Hotspot[];
  selectedButton: string | null;
  onSelect: (buttonId: string) => void;
  /** Current binding per hotspot id. */
  bindings?: Record<string, string>;
  /** Region of the artwork the layer shows (zoom); markers are placed and sized relative to it. */
  view?: ViewBox;
}

export function HotspotOverlay({ hotspots, selectedButton, onSelect, bindings = {}, view = FULL_VIEW }: Props) {
  const scale = 100 / view.size;
  return (
    <div className="hotspot-layer">
      {hotspots.map((spot) => {
        const label = hotspotLabel(spot.id);
        const glyph = bindingGlyph(bindings[spot.id]);
        const lg = spot.size === 'lg';
        const style = {
          left: `${(spot.x - view.x) * scale}%`,
          top: `${(spot.y - view.y) * scale}%`,
          '--s': scale,
        } as CSSProperties;
        const classes = [
          'hotspot',
          lg ? 'hotspot-lg' : '',
          glyph ? 'is-bound' : '',
          selectedButton === spot.id ? 'is-selected' : '',
        ].join(' ');
        return (
          <button
            key={spot.id}
            className={classes}
            style={style}
            onClick={() => onSelect(spot.id)}
            title={`${formatButtonId(spot.id)} → ${bindingLabel(bindings[spot.id])}`}
          >
            {glyph ? (
              <>
                {lg && <span className="hotspot-num">{label}</span>}
                <Glyph glyph={glyph} className={lg ? 'hotspot-glyph' : ''} />
              </>
            ) : (
              <span>{label}</span>
            )}
          </button>
        );
      })}
    </div>
  );
}
