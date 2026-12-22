import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import type { ThermalModeState, ThermalProfile } from '../api';
import { json, mockApi } from '../test/api';
import recorded from '../test/backend.json';
import { ThermalModeCard } from './ThermalModeCard';

const start = () => structuredClone(recorded['/thermal-mode'].body) as ThermalModeState;

describe('ThermalModeCard', () => {
  it('shows the firmware’s modes and switches them', async () => {
    let state = start();
    const { calls } = mockApi({
      '/thermal-mode': () => state,
      'PUT /thermal-mode': (body) => {
        const profile = (body as { profile: ThermalProfile }).profile;
        state = { ...state, profile, remembered: profile };
        return state;
      },
    });
    const choices: unknown[] = [];
    render(<ThermalModeCard onChoices={(c) => choices.push(c)} />);
    const card = await screen.findByRole('region', { name: 'Thermal mode' });
    expect(within(card).getByRole('button', { name: 'Balanced performance', pressed: true })).toBeInTheDocument();
    expect(within(card).queryByRole('button', { name: 'Custom' })).not.toBeInTheDocument();
    expect(choices.at(-1)).toEqual(['quiet', 'balanced', 'balanced-performance']);
    expect(within(card).getByText(/The mode you pick here is kept/)).toBeInTheDocument();

    await userEvent.click(within(card).getByRole('button', { name: 'Quiet' }));
    await waitFor(() => expect(calls.filter((c) => c.method === 'PUT')).toHaveLength(1));
    expect(calls.find((c) => c.method === 'PUT')?.body).toEqual({ profile: 'quiet' });
    expect(await within(card).findByRole('button', { name: 'Quiet', pressed: true })).toBeInTheDocument();
    expect(within(card).getByText(/Fans kept low/)).toBeInTheDocument();
    expect(within(card).getByText(/Kept: Quiet\. If the firmware goes back to Custom/)).toBeInTheDocument();
  });

  it('gives the rule when only root may change it, and says when Custom is on', async () => {
    mockApi({ '/thermal-mode': { ...start(), writable: false, profile: 'custom' } });
    render(<ThermalModeCard />);
    const card = await screen.findByRole('region', { name: 'Thermal mode' });
    expect(within(card).getByRole('button', { name: 'Quiet' })).toBeDisabled();
    expect(within(card).getByText(/99-razerctrl-thermal\.rules/)).toBeInTheDocument();
    expect(within(card).getByText(/Now Custom\. No mode is picked/)).toBeInTheDocument();
    expect(within(card).queryByText(/is kept/)).not.toBeInTheDocument();
  });

  it('shows nothing where the firmware has no modes, and a refusal', async () => {
    const choices: unknown[] = [];
    mockApi({ '/thermal-mode': { available: false } });
    const { container, unmount } = render(<ThermalModeCard onChoices={(c) => choices.push(c)} />);
    await waitFor(() => expect(choices).toEqual([null]));
    expect(container).toBeEmptyDOMElement();
    unmount();

    mockApi({ '/thermal-mode': start(), 'PUT /thermal-mode': () => json({ detail: 'Only root can change it' }, 409) });
    render(<ThermalModeCard />);
    await userEvent.click(await screen.findByRole('button', { name: 'Quiet' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Only root can change it');
  });
});
