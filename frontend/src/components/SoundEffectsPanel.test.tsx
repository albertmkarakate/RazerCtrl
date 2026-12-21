import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { AudioState, QualityState, SoundEffectsState } from '../api';
import { mockApi, json, type Call } from '../test/api';
import recorded from '../test/backend.json';
import { AUDIO_TAB_KEY, AudioPage } from './AudioPage';
import { OutputQualityPanel, describeSpec } from './OutputQualityPanel';
import { SoundEffectsPanel } from './SoundEffectsPanel';

/** The mock backend's effects, as recorded (all off). */
const effects = () => structuredClone(recorded['/audio/effects'].body) as SoundEffectsState;
const quality = () => structuredClone(recorded['/audio/quality'].body) as QualityState;
const audio = () => recorded['/audio'].body as Extract<AudioState, { available: true }>;

let calls: Call[];
const changes = () => calls.filter((c) => c.method !== 'GET');

/** A backend that keeps the effects' state and answers changes as the real one does. */
function backend(start = effects()) {
  let state = start;
  const merge = (body: Record<string, Record<string, unknown> | string | null>) => {
    const next = structuredClone(state);
    if ('output' in body) next.output = body.output as string | null;
    for (const part of ['surround', 'eq', 'crossfeed'] as const) {
      if (body[part]) Object.assign(next[part], body[part]);
    }
    const preset = next.presets.find((p) => p.id === (body.eq as { preset?: string } | undefined)?.preset);
    if (preset) next.eq.gains = [...preset.gains];
    else if ((body.eq as { gains?: number[] } | undefined)?.gains) next.eq.preset = null;
    next.running = next.surround.enabled || next.eq.enabled || next.crossfeed.enabled;
    next.headroom = next.eq.enabled ? -Math.max(0, ...next.eq.gains) : 0;
    state = next;
    return state;
  };
  ({ calls } = mockApi({
    '/audio': audio(),
    '/audio/effects': () => state,
    '/audio/quality': quality(),
    'PUT /audio/effects': (body) => merge(body as never),
    'POST /audio/effects/presets': (body) => {
      const name = (body as { name: string }).name;
      state = { ...state, presets: [...state.presets, { id: name, name, gains: [...state.eq.gains], builtin: false }] };
      state.eq = { ...state.eq, preset: name };
      return state;
    },
    'PUT /audio/effects/correction': (body) => {
      const { name, text } = body as { name: string; text: string };
      if (text.startsWith('GraphicEQ')) return json({ detail: 'GraphicEQ files aren’t supported' }, 400);
      state = { ...state, correction: { name, preamp: -6.4, filters: [{ type: 'peaking', freq: 100, gain: 3, q: 1 }] } };
      return state;
    },
  }));
}

beforeEach(() => {
  localStorage.removeItem(AUDIO_TAB_KEY);
});
afterEach(() => {
  vi.useRealTimers();
});

describe('the Audio page', () => {
  it('splits into Mixer, Effects and Quality, and remembers the tab', async () => {
    backend();
    const { unmount } = render(<AudioPage />);
    const tabs = within(screen.getByRole('tablist', { name: 'Audio' })).getAllByRole('tab');
    expect(tabs.map((t) => t.textContent)).toEqual(['Mixer', 'Effects', 'Quality']);
    expect((await screen.findAllByText('Razer Kraken V3 Pro')).length).toBeGreaterThan(0);

    await userEvent.click(screen.getByRole('tab', { name: 'Effects' }));
    expect(await screen.findByRole('switch', { name: 'Equalizer' })).toBeInTheDocument();
    expect(screen.getByText(/Surround, equalizer and crossfeed/)).toBeInTheDocument();
    expect(localStorage.getItem(AUDIO_TAB_KEY)).toBe('effects');
    unmount();

    render(<AudioPage />);
    expect(screen.getByRole('tab', { name: 'Effects' })).toHaveAttribute('aria-selected', 'true');
    await userEvent.click(screen.getByRole('tab', { name: 'Effects' }));
    await userEvent.keyboard('{ArrowRight}');
    expect(screen.getByRole('tab', { name: 'Quality' })).toHaveFocus();
    expect(await screen.findByText(/What software can and can't change/)).toBeInTheDocument();
    expect(changes()).toEqual([]);
  });
});

describe('the Effects tab', () => {
  it('turns effects on and picks presets', async () => {
    backend();
    render(<SoundEffectsPanel outputs={audio().outputs} />);
    const eq = await screen.findByRole('switch', { name: 'Equalizer' });
    expect(screen.getByRole('status')).toHaveTextContent('Effects off');
    expect(screen.getByText('Demo mode: nothing here changes your sound.')).toBeInTheDocument();

    await userEvent.click(eq);
    await waitFor(() => expect(eq).toHaveAttribute('aria-checked', 'true'));
    expect(screen.getByRole('status')).toHaveTextContent('Effects on');
    expect(screen.getByText(/is your default output/)).toBeInTheDocument();

    const presets = within(screen.getByRole('group', { name: 'Presets' }));
    await userEvent.click(presets.getByRole('button', { name: 'Bass boost' }));
    await waitFor(() => expect(presets.getByRole('button', { name: /Bass boost/ })).toHaveAttribute('aria-pressed', 'true'));
    const bass = screen.getByRole('slider', { name: '31Hz' });
    expect(bass).toHaveValue('6');
    expect(bass).toHaveAttribute('aria-valuetext', '+6 dB');
    expect(screen.getByText(/turned down −6 dB first/)).toBeInTheDocument();

    expect(changes().map((c) => c.body)).toEqual([{ eq: { enabled: true } }, { eq: { preset: 'bass' } }]);
  });

  it('sends band moves once the slider stops', async () => {
    backend();
    render(<SoundEffectsPanel outputs={audio().outputs} />);
    const band = await screen.findByRole('slider', { name: '1kHz' });
    vi.useFakeTimers();
    fireEvent.change(band, { target: { value: '2' } });
    fireEvent.change(band, { target: { value: '3.5' } });
    expect(band).toHaveValue('3.5');
    expect(changes()).toEqual([]);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(200);
    });
    vi.useRealTimers();
    await waitFor(() => expect(changes()).toHaveLength(1));
    expect(changes()[0].body).toEqual({ eq: { gains: [0, 0, 0, 0, 0, 3.5, 0, 0, 0, 0] } });
  });

  it('saves the bands as a preset of your own', async () => {
    backend();
    render(<SoundEffectsPanel outputs={audio().outputs} />);
    await userEvent.type(await screen.findByRole('textbox', { name: 'Preset name' }), 'Late night{Enter}');
    const presets = within(screen.getByRole('group', { name: 'Presets' }));
    expect(await presets.findByRole('button', { name: /^Late night$/ })).toHaveAttribute('aria-pressed', 'true');
    expect(presets.getByRole('button', { name: 'Delete the preset Late night' })).toBeInTheDocument();
    expect(screen.getByRole('textbox', { name: 'Preset name' })).toHaveValue('');
  });

  it('turns on surround and picks where the effects play', async () => {
    backend();
    render(<SoundEffectsPanel outputs={audio().outputs} />);
    const surround = await screen.findByRole('switch', { name: 'Surround 7.1' });
    const files = screen.getByRole('combobox', { name: 'Surround sound' });
    expect(within(files).getAllByRole('option').map((o) => o.textContent)).toEqual(['Demo 7.1 headphones', 'Demo symmetric']);
    await userEvent.click(surround);
    expect(await screen.findByText(/Ctrl Surround 7.1/)).toBeInTheDocument();

    const output = screen.getByRole('combobox', { name: 'Play through' });
    // Only hardware: not effects or other virtual outputs.
    expect(within(output).getAllByRole('option').map((o) => o.textContent)).toEqual([
      'The default output (Razer Kraken V3 Pro)',
      'Razer Kraken V3 Pro',
      'HD Audio Speakers',
    ]);
    await userEvent.selectOptions(output, 'mock.speakers');
    await waitFor(() => expect(output).toHaveValue('mock.speakers'));
    expect(changes().map((c) => c.body)).toEqual([{ surround: { enabled: true } }, { output: 'mock.speakers' }]);
  });

  it('loads an AutoEQ file for your headphones, saying when it can’t', async () => {
    backend();
    render(<SoundEffectsPanel outputs={audio().outputs} />);
    const input = await screen.findByLabelText('Load a headphone correction file');
    await userEvent.upload(input, new File(['Preamp: -6.4 dB\nFilter 1: ON PK Fc 100 Hz Gain 3 dB Q 1'], 'HD 600 ParametricEQ.txt'));
    expect(await screen.findByText(/HD 600: 1 filters, −6.4 dB preamp/)).toBeInTheDocument();
    expect(changes()[0].body).toEqual({ name: 'HD 600', text: 'Preamp: -6.4 dB\nFilter 1: ON PK Fc 100 Hz Gain 3 dB Q 1' });

    await userEvent.upload(input, new File(['GraphicEQ: 20 -1'], 'eq.txt'));
    expect(await screen.findByRole('alert')).toHaveTextContent('GraphicEQ files aren’t supported');
  });

  it('offers to turn off another surround effect, saying why it doesn’t work', async () => {
    const start = effects();
    start.others = [
      {
        id: 'virtual-surround-sound.service',
        name: 'Decky’s Virtual Surround Sound',
        problem: 'Its sound file, /home/deck/.config/pipewire/hrir.wav, doesn’t exist on this computer.',
      },
    ];
    backend(start);
    ({ calls } = mockApi({
      '/audio/effects': start,
      'POST /audio/effects/others/virtual-surround-sound.service/off': { ...start, others: [] },
    }));
    render(<SoundEffectsPanel outputs={audio().outputs} />);
    expect(await screen.findByText(/is running too/)).toHaveTextContent('Decky’s Virtual Surround Sound is running too');
    expect(screen.getByText(/doesn’t exist on this computer/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Turn it off' }));
    await waitFor(() => expect(screen.queryByText(/is running too/)).not.toBeInTheDocument());
    expect(changes().map((c) => c.path)).toEqual(['/audio/effects/others/virtual-surround-sound.service/off']);
  });

  it('says why the effects didn’t start', async () => {
    const start = effects();
    start.eq.enabled = true;
    start.running = false;
    start.error = "The sound effects didn't start: module load failed";
    ({ calls } = mockApi({ '/audio/effects': start }));
    render(<SoundEffectsPanel outputs={audio().outputs} />);
    expect(await screen.findByRole('status')).toHaveTextContent("didn't start: module load failed");
  });

  it('says when the effects can’t run here', async () => {
    ({ calls } = mockApi({ '/audio/effects': { ...effects(), available: false, problem: "pw-cli isn't installed" } }));
    render(<SoundEffectsPanel outputs={null} />);
    expect(await screen.findByText("pw-cli isn't installed")).toBeInTheDocument();
    expect(screen.queryByRole('switch')).not.toBeInTheDocument();
  });
});

describe('the Quality tab', () => {
  it('shows what each output plays, and switches to the music’s rate', async () => {
    let state = quality();
    ({ calls } = mockApi({
      '/audio/quality': () => state,
      'PUT /audio/quality': (body) => {
        const { match, rates } = body as { match: boolean; rates?: number[] };
        state = { ...state, match, clock: { rate: 48000, allowed: match ? rates! : [48000] } };
        return state;
      },
    }));
    render(<OutputQualityPanel />);
    const headset = within(await screen.findByRole('region', { name: 'Razer Kraken V3 Pro' }));
    expect(headset.getByText('UP TO 24-BIT / 96 KHZ')).toBeInTheDocument();
    expect(headset.getByText('24-bit · 48 kHz · stereo')).toBeInTheDocument();
    expect(headset.getByText('24-bit at 44.1 kHz, 48 kHz, 96 kHz')).toBeInTheDocument();
    const speakers = within(screen.getByRole('region', { name: 'HD Audio Speakers' }));
    expect(speakers.getByText(/doesn't list its formats/)).toBeInTheDocument();
    expect(speakers.getByRole('switch')).toBeDisabled();

    const match = headset.getByRole('switch', { name: /Play music at its own rate/ });
    expect(match).toHaveAttribute('aria-checked', 'false');
    await userEvent.click(match);
    await waitFor(() => expect(match).toHaveAttribute('aria-checked', 'true'));
    expect(screen.getByText(/switches between 44.1 kHz, 48 kHz, 96 kHz/)).toBeInTheDocument();
    await userEvent.click(match);
    await waitFor(() => expect(match).toHaveAttribute('aria-checked', 'false'));
    expect(changes().map((c) => c.body)).toEqual([{ match: true, rates: [44100, 48000, 96000] }, { match: false }]);
  });

  it('describes formats plainly', () => {
    expect(describeSpec({ bits: 32, float: true, channels: 8, rate: 48000 })).toBe('32-bit float · 48 kHz · 7.1');
    expect(describeSpec({ bits: 16, float: false, channels: 2, rate: 44100 })).toBe('16-bit · 44.1 kHz · stereo');
  });
});
