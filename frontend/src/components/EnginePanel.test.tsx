import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { EnginePart } from '../api';
import { json, mockApi } from '../test/api';
import recorded from '../test/backend.json';
import { EnginePanel } from './EnginePanel';

const part = (change: Partial<EnginePart>): EnginePart => ({
  id: 'x',
  name: 'X',
  service: null,
  state: 'ok',
  detail: '',
  devices: [],
  ...change,
});
/** The list under a heading. */
const group = async (title: string) =>
  within((await screen.findByRole('heading', { name: title })).closest('section')!).getAllByRole('listitem');

describe('EnginePanel', () => {
  it('tells what runs inside the app from what other programs do', async () => {
    mockApi({
      '/engine': {
        parts: [
          part({ id: 'razer', name: 'Razer devices', service: 'OpenRazer', devices: ['Razer Basilisk V3 Pro', 'Razer Tartarus V2'] }),
          part({ id: 'keyboards', name: 'Redragon keyboards', state: 'idle', detail: 'Plug the cable in.' }),
          part({ id: 'gamesir', name: 'GameSir controllers', state: 'problem', detail: 'No access yet.' }),
          part({ id: 'gpu', name: 'Graphics card', service: 'LACT', state: 'off' }),
        ],
      },
    });
    render(<EnginePanel />);
    const [keyboards, gamesir, ...more] = await group('Inside the Ctrl app');
    expect(more).toEqual([]);
    expect(keyboards).toHaveTextContent(/Redragon keyboards.*Not connected.*Plug the cable in\./);
    expect(gamesir).toHaveTextContent(/GameSir controllers.*Needs attention.*No access yet\./);
    const [razer, gpu] = await group('Through other programs');
    expect(razer).toHaveTextContent(/Razer devices · OpenRazer.*Working.*Razer Basilisk V3 Pro, Razer Tartarus V2/);
    expect(gpu).toHaveTextContent(/Graphics card · LACT.*Off/);
  });

  it('shows the mock backend’s parts', async () => {
    mockApi({ '/engine': recorded['/engine'].body });
    render(<EnginePanel />);
    const inside = await group('Inside the Ctrl app');
    expect(inside[0]).toHaveTextContent(/Razer devices.*Mock.*Razer Viper Ultimate/);
    expect(await group('Through other programs')).toHaveLength(4);
  });

  it('says when the engine can’t be read', async () => {
    mockApi({ '/engine': () => json({ detail: 'Backend is starting' }, 503) });
    render(<EnginePanel />);
    expect(await screen.findByText(/Backend is starting/)).toBeInTheDocument();
  });
});
