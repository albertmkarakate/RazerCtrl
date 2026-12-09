import { HotspotOverlay } from './HotspotOverlay';
import { svgFor, type CatalogDevice } from '../data/catalog';

interface Props {
  /** Catalog entry with artwork and hotspots; undefined when the connected device has no artwork. */
  device: CatalogDevice | undefined;
  /** Name to show when there is no artwork. */
  fallbackName: string;
  activeTab: string;
  selectedHotspot: string | null;
  onSelectHotspot: (id: string | null) => void;
}

export function DeviceViewport({ device, fallbackName, activeTab, selectedHotspot, onSelectHotspot }: Props) {
  const svgContent = svgFor(device?.asset);
  const name = (device?.name ?? fallbackName).replace(/^Razer /, '');

  return (
    <div className="flex-1 flex items-center justify-center p-12 relative">
      <div className="relative w-full max-w-3xl aspect-video flex items-center justify-center">
        {svgContent ? (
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

        {activeTab === 'Customize' && device && (
          <HotspotOverlay
            hotspots={device.hotspots}
            selectedButton={selectedHotspot}
            onSelect={(id) => onSelectHotspot(selectedHotspot === id ? null : id)}
          />
        )}
      </div>
    </div>
  );
}
