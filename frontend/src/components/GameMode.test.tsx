import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import type { GameMode as GameModeState, RemapState } from '../api';
import { json, mockApi, type Call } from '../test/api';
import recorded from '../test/backend.json';
import { GameMode } from './GameMode';

const PATH = '/remap/redragon-k587-pro';
const remap = () => structuredClone(recorded[PATH].body) as RemapState;

let calls: Call[];
const puts = () => calls.filter((c) => c.method === 'PUT').map((c) => c.body as GameModeState);

/** A backend that keeps Game mode and runs it whenever it's on, as the mock remapper does. */
function backend(start = remap()) {
  let state = start;
  ({ calls } = mockApi({
    '/remap': recorded['/remap'].body,
    [PATH]: () => state,
    [`PUT ${PATH}/game-mode`]: (body) => {
      const game = body as GameModeState;
      if (game.enabled && game.block.length === 0) return json({ detail: 'Pick at least one thing' }, 400);
      state = { ...state, game_mode: { ...game, block: [...game.block].sort() }, active: game.enabled || state.enabled };
      return state;
    },
  }));
}

const show = () => render(<GameMode remapId="redragon-k587-pro" first />);

describe('GameMode', () => {
  it('is off at first, and switching it on blocks all three', async () => {
    backend();
    show();
    const card = await screen.findByRole('region', { name: 'Game mode' });
    expect(within(card).getByRole('status')).toHaveTextContent('Off.');
    await userEvent.click(within(card).getByRole('switch', { name: 'Game mode' }));
    await waitFor(() => expect(puts()).toEqual([{ enabled: true, block: ['alt_f4', 'alt_tab', 'meta'] }]));
    expect(within(card).getByRole('status')).toHaveTextContent(
      'On: Windows key, Alt+Tab, Alt+F4 blocked. (Mock device: nothing is blocked.)',
    );
  });

  it('blocks only the keys left ticked, and turns off when none are', async () => {
    backend({ ...remap(), active: true, game_mode: { enabled: true, block: ['alt_tab', 'meta'] } });
    show();
    const card = await screen.findByRole('region', { name: 'Game mode' });
    expect(within(card).getByRole('checkbox', { name: /Alt\+F4/ })).not.toBeChecked();
    await userEvent.click(within(card).getByRole('checkbox', { name: /Windows key/ }));
    await waitFor(() => expect(puts()).toHaveLength(1));
    expect(puts()[0]).toEqual({ enabled: true, block: ['alt_tab'] });
    await userEvent.click(within(card).getByRole('checkbox', { name: /Alt\+Tab/ }));
    await waitFor(() => expect(puts()).toHaveLength(2));
    expect(puts()[1]).toEqual({ enabled: false, block: [] });
    expect(within(card).getByRole('switch', { name: 'Game mode' })).toHaveAttribute('aria-checked', 'false');
  });

  it('says why it isn’t running', async () => {
    backend({
      ...remap(),
      active: false,
      error: 'Device is not connected',
      game_mode: { enabled: true, block: ['meta'] },
    });
    show();
    expect(await screen.findByRole('status')).toHaveTextContent('Not running: Device is not connected.');
  });
});
