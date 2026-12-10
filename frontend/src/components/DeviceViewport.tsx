import { useState } from 'react';
import { Maximize, ZoomIn } from 'lucide-react';
import { HotspotOverlay } from './HotspotOverlay';
import { featherStyle } from './DevicePhoto';
import type { ViewBox } from './types';
import { photoFor, svgFor, type CatalogDevice } from '../data/catalog';

const FULL_VIEW: ViewBox = { x: 0, y: 0, size: 100 };
// Same curve and duration as the markers' transition in index.css, so photo and markers move together.
const EASE = 'cubic-bezier(0.22, 1, 0.36, 1)';
const ZOOM_TRANSITION = `left .5s ${EASE}, top .5s ${EASE}, width .5s ${EASE}, opacity .3s`;

interface Props {
  /** Catalog entry with artwork and hotspots; undefined when the connected device has no artwork. */
  device: CatalogDevice | undefined;
  /** Name to show when there is no artwork. */
  fallbackName: string;
  activeTab: string;
  selectedHotspot: string | null;
  onSelectHotspot: (id: string | null) => void;
  /** Current binding per hotspot id, drawn on the markers. */
  bindings?: Record<string, string>;
}

export function DeviceViewport({ device, fallbackName, activeTab, selectedHotspot, onSelectHotspot, bindings }: Props) {
  const [zoomed, setZoomed] = useState(true);
  const photo = photoFor(device?.id);
  const svgContent = svgFor(device?.asset);
  const name = (device?.name ?? fallbackName).replace(/^Razer /, '');
  const customizing = activeTab === 'Customize';
  const focus = customizing && photo ? device?.focus : undefined;
  const view = focus && zoomed ? focus : FULL_VIEW;
  const scale = 100 / view.size;
  const aspect = device?.photoAspect ?? 1;
  const wide = !!photo && aspect > 1.5;

  const hotspots = customizing && device && (
    <HotspotOverlay
      hotspots={device.hotspots}
      selectedButton={selectedHotspot}
      onSelect={(id) => onSelectHotspot(selectedHotspot === id ? null : id)}
      bindings={bindings}
      view={view}
      markFixed={device.hotspots.some((h) => h.code)}
      markerScale={device.markerScale}
    />
  );

  return (
    <div className={`flex-1 flex items-center justify-center relative ${wide ? 'p-6' : 'p-12'}`}>
      {focus && (
        <button
          onClick={() => setZoomed((z) => !z)}
          className="absolute top-4 right-4 z-10 flex items-center gap-1.5 px-3 py-1.5 rounded-full border border-border bg-surface/80 backdrop-blur-sm text-[10px] font-bold uppercase tracking-widest text-white/50 hover:text-acid hover:border-acid/30 transition-colors"
          title={zoomed ? 'Show the whole device' : 'Zoom in on the controls'}
        >
          {zoomed ? <Maximize className="w-3 h-3" /> : <ZoomIn className="w-3 h-3" />}
          {zoomed ? 'Fit' : 'Zoom'}
        </button>
      )}
      <div
        className={`relative w-full flex items-center justify-center ${wide ? '' : 'max-w-3xl'} ${photo ? 'h-full' : 'aspect-video'}`}
      >
        {photo ? (
          // Size container: the render takes the largest square that fits. The square shows `view`
          // (the whole photo, or the zoomed region), and the hotspots are placed in the same square.
          <div className="absolute inset-0 flex items-center justify-center [container-type:size]">
            <div className="relative" style={{ width: `min(100cqw, ${100 * aspect}cqh)`, aspectRatio: `${aspect} / 1` }}>
              <div className="absolute inset-0 overflow-hidden" style={device?.photoCutout ? undefined : featherStyle}>
                <img
                  src={photo}
                  alt={name}
                  draggable={false}
                  className={`absolute max-w-none select-none pointer-events-none ${customizing ? 'opacity-50' : ''}`}
                  style={{
                    width: `${100 * scale}%`,
                    left: `${-view.x * scale}%`,
                    top: `${-view.y * scale}%`,
                    transition: ZOOM_TRANSITION,
                  }}
                />
              </div>
              {hotspots}
            </div>
          </div>
        ) : svgContent ? (
          <div
            className="w-full h-full absolute inset-0 flex items-center justify-center pointer-events-none [&>svg]:w-full [&>svg]:h-full"
            style={{ color: activeTab === 'Lighting' ? '#333' : 'rgba(0, 255, 65, 0.2)' }}
            dangerouslySetInnerHTML={{ __html: svgContent }}
          />
        ) : (
          <div className="w-full h-full absolute inset-0 flex flex-col items-center justify-center pointer-events-none gap-3">
            <div className="w-28 h-28 rounded-2xl border-2 border-dashed border-white/20 flex items-center justify-center bg-white/[0.02]">
              <div className="text-white/30 text-5xl font-display font-black select-none">{name[0]}</div>
            </div>
            <div className="text-[11px] font-bold uppercase tracking-widest text-white/40">{name}</div>
            <div className="text-[9px] text-white/20 uppercase tracking-widest">No artwork for this device yet</div>
          </div>
        )}

        {!photo && hotspots}
      </div>
    </div>
  );
}
