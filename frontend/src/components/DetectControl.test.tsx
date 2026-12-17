import { act, fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { DetectedControl } from '../api';
import { DetectControl } from './DetectControl';

type Props = Parameters<typeof DetectControl>[0];

const setup = (props: Partial<Props> = {}) => {
  const all: Props = {
    controlId: 'side-btn-2',
    controlName: 'Side Btn 2',
    deviceName: 'Basilisk V3 Pro',
    usual: 'BTN_SIDE',
    twins: [],
    onDetect: vi.fn(),
    onSent: vi.fn(async () => {}),
    ...props,
  };
  const view = render(<DetectControl {...all} />);
  return { ...all, rerender: (next: Partial<Props>) => view.rerender(<DetectControl {...all} {...next} />) };
};

const detected = (code: string | null, presses: string[] = code ? [code] : []): DetectedControl => ({ code, presses });

afterEach(() => {
  vi.useRealTimers();
});

describe('DetectControl', () => {
  it('shows the code a control sends out of the box', () => {
    setup();
    expect(screen.getByText(/Mouse button 4/)).toBeInTheDocument();
    expect(screen.getByText('(its usual code)')).toBeInTheDocument();
  });

  it('saves what a control sends when it isn’t its usual code', async () => {
    const { onSent } = setup({ onDetect: vi.fn(async () => detected('KEY_V')) });
    await userEvent.click(screen.getByRole('button', { name: /Detect what it sends/ }));
    expect(await screen.findByText(/Sends V, not Mouse button 4: set on the device itself\./)).toBeInTheDocument();
    expect(onSent).toHaveBeenCalledWith('KEY_V');
  });

  it('puts the usual code back when that is what it sends', async () => {
    const { onSent } = setup({ onDetect: vi.fn(async () => detected('BTN_SIDE')) });
    await userEvent.click(screen.getByRole('button', { name: /Detect what it sends/ }));
    expect(await screen.findByText('It sends its usual code.')).toBeInTheDocument();
    expect(onSent).toHaveBeenCalledWith(null);
  });

  it('says when nothing was pressed in time', async () => {
    const { onSent } = setup({ onDetect: vi.fn(async () => detected(null)) });
    await userEvent.click(screen.getByRole('button', { name: /Detect what it sends/ }));
    expect(await screen.findByText(/Nothing came from the Basilisk V3 Pro in 5 s/)).toBeInTheDocument();
    expect(onSent).not.toHaveBeenCalled();
  });

  it('says a mock device has nothing to press', async () => {
    const { onSent } = setup({ onDetect: vi.fn(async () => detected(null)), mock: true });
    await userEvent.click(screen.getByRole('button', { name: /Detect what it sends/ }));
    expect(
      await screen.findByText('Nothing came: the Basilisk V3 Pro is a mock device, with no controls to press.'),
    ).toBeInTheDocument();
    expect(onSent).not.toHaveBeenCalled();
  });

  it('explains a macro stored on the device', async () => {
    const { onSent } = setup({ onDetect: vi.fn(async () => detected('KEY_H', ['KEY_H', 'KEY_I', 'KEY_I'])) });
    await userEvent.click(screen.getByRole('button', { name: /Detect what it sends/ }));
    expect(await screen.findByText(/Sends H, I, I, not Mouse button 4/)).toHaveTextContent(
      'probably a macro stored on the device. Its binding uses the first, H',
    );
    expect(onSent).toHaveBeenCalledWith('KEY_H');
  });

  it('explains a combo', async () => {
    setup({ onDetect: vi.fn(async () => detected('KEY_V', ['KEY_LEFTCTRL', 'KEY_V'])) });
    await userEvent.click(screen.getByRole('button', { name: /Detect what it sends/ }));
    expect(await screen.findByText(/Sends Ctrl \+ V/)).toHaveTextContent('Its binding uses V; the rest is still held with it.');
  });

  it('counts down while it listens', async () => {
    vi.useFakeTimers();
    setup({ onDetect: () => new Promise<DetectedControl>(() => {}) });
    fireEvent.click(screen.getByRole('button', { name: /Detect what it sends/ }));
    const button = screen.getByRole('button', { name: /Press Side Btn 2 now… 5s/ });
    expect(button).toBeDisabled();
    act(() => vi.advanceTimersByTime(2000));
    expect(button).toHaveTextContent('Press Side Btn 2 now… 3s');
  });

  it('ignores a result that comes after another control was selected', async () => {
    let finish!: (found: DetectedControl) => void;
    const { onSent, rerender } = setup({ onDetect: () => new Promise((resolve) => (finish = resolve)) });
    fireEvent.click(screen.getByRole('button', { name: /Detect what it sends/ }));
    rerender({ controlId: 'side-btn-1', controlName: 'Side Btn 1', usual: 'BTN_EXTRA' });
    await act(async () => finish(detected('KEY_V')));
    expect(onSent).not.toHaveBeenCalled();
    expect(screen.queryByText(/Sends V/)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Detect what it sends/ })).toBeEnabled();
  });

  it('shows what a control was found to send, and resets it', async () => {
    const { onSent } = setup({ sent: 'KEY_V' });
    expect(screen.getByText('(set on the device itself)')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /Reset/ }));
    expect(onSent).toHaveBeenCalledWith(null);
  });

  it('says which other controls share the binding', () => {
    setup({ twins: ['Side Btn 1'] });
    expect(screen.getByText('Side Btn 1 sends Mouse button 4 too, so it shares this binding.')).toBeInTheDocument();
  });

  it('shows why detecting failed', async () => {
    setup({ onDetect: vi.fn(async () => Promise.reject(new Error('The device is not connected'))) });
    await userEvent.click(screen.getByRole('button', { name: /Detect what it sends/ }));
    expect(await screen.findByText('The device is not connected')).toBeInTheDocument();
  });
});
