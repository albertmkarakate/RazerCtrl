import { useState } from 'react';
import { AppRulesCard } from './AppRulesCard';
import { GpuCard } from './GpuCard';
import { PowerModeCard } from './PowerModeCard';
import { SystemStatsCard } from './SystemStatsCard';
import { ThermalModeCard } from './ThermalModeCard';
import type { ThermalProfile } from '../api';

/** The PC page's Performance tab: the detailed monitor, the power mode, the firmware's thermal
 *  mode (where it has one), the graphics card through LACT, and app rules that switch them while
 *  a game runs. */
export function PcPerformance() {
  // The GPU's profiles, for app rules (null while LACT isn't reachable).
  const [gpuProfiles, setGpuProfiles] = useState<string[] | null>(null);
  // The firmware's thermal modes, for app rules (null where it has none).
  const [thermalModes, setThermalModes] = useState<ThermalProfile[] | null>(null);
  return (
    <div className="flex-1 overflow-y-auto custom-scrollbar p-8 space-y-6 @container">
      <SystemStatsCard level="detailed" />
      <div className="grid grid-cols-1 @5xl:grid-cols-2 gap-6 items-start">
        <div className="space-y-6">
          <PowerModeCard />
          <ThermalModeCard onChoices={setThermalModes} />
          <AppRulesCard gpuProfiles={gpuProfiles} thermalModes={thermalModes} />
        </div>
        <GpuCard onProfiles={setGpuProfiles} />
      </div>
    </div>
  );
}
