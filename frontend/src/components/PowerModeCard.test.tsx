import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import type { PowerModeState } from '../api';
import { json, mockApi } from '../test/api';
import recorded from '../test/backend.json';
import { PowerModeCard } from './PowerModeCard';

const start = () => structuredClone(recorded['/power-mode'].body) as PowerModeState;

describe('PowerModeCard', () => {
  it('shows the mode and the CPU, and switches the mode', async () => {
    let state = start();
    const { calls } = mockApi({
      '/power-mode': () => state,
      'PUT /power-mode': (body) => {
        state = { ...state, profile: (body as { profile: PowerModeState['profile'] }).profile, holds: [] };
        return state;
      },
    });
    render(<PowerModeCard />);
    const card = await screen.findByRole('region', { name: 'Power mode' });
    expect(await within(card).findByRole('button', { name: 'Balanced', pressed: true })).toBeInTheDocument();
    expect(within(card).getByText('balance_performance')).toBeInTheDocument();
    expect(within(card).getByText('amd-pstate-epp (active)')).toBeInTheDocument();
    expect(within(card).getByText('4,900 MHz')).toBeInTheDocument();

    await userEvent.click(within(card).getByRole('button', { name: 'Performance' }));
    await waitFor(() => expect(calls.filter((c) => c.method === 'PUT')).toHaveLength(1));
    expect(calls.find((c) => c.method === 'PUT')?.body).toEqual({ profile: 'performance' });
    expect(await within(card).findByRole('button', { name: 'Performance', pressed: true })).toBeInTheDocument();
  });

  it('says what holds a mode, and why it can’t be read', async () => {
    const held = {
      ...start(),
      profile: 'performance',
      holds: [{ profile: 'performance', reason: 'THE FINALS (Ctrl app rule)', app: 'Ctrl' }],
    };
    mockApi({ '/power-mode': held });
    const { unmount } = render(<PowerModeCard />);
    expect(await screen.findByText('Held at Performance by THE FINALS (Ctrl app rule).')).toBeInTheDocument();
    expect(screen.getByText('Choosing a mode here ends these holds.')).toBeInTheDocument();
    unmount();

    mockApi({
      '/power-mode': { ...start(), available: false, error: 'power-profiles-daemon isn’t running', choices: [] },
    });
    render(<PowerModeCard />);
    expect(await screen.findByText(/power-profiles-daemon isn’t running/)).toBeInTheDocument();
    expect(screen.queryByRole('group', { name: 'Power mode' })).not.toBeInTheDocument();
  });

  it('shows a refusal', async () => {
    mockApi({
      '/power-mode': start(),
      'PUT /power-mode': () => json({ detail: 'Not allowed' }, 503),
    });
    render(<PowerModeCard />);
    await userEvent.click(await screen.findByRole('button', { name: 'Power saver' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Not allowed');
  });
});
