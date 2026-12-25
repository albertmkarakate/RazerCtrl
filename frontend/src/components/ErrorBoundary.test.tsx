import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ErrorBoundary } from './ErrorBoundary';

let broken = true;
function Page() {
  if (broken) throw new Error('lights is undefined');
  return <p>The page</p>;
}

const setClipboard = (writeText: () => Promise<void>) =>
  Object.defineProperty(navigator, 'clipboard', { value: { writeText: vi.fn(writeText) }, configurable: true });

beforeEach(() => {
  broken = true;
  // React reports the error it caught; the boundary logs it too.
  vi.spyOn(console, 'error').mockImplementation(() => {});
});

describe('ErrorBoundary', () => {
  it('shows a page that renders', () => {
    broken = false;
    render(
      <ErrorBoundary what="The Studio page">
        <Page />
      </ErrorBoundary>,
    );
    expect(screen.getByText('The page')).toBeInTheDocument();
  });

  it('shows what went wrong instead of a blank page, and tries again', () => {
    render(
      <ErrorBoundary what="The Studio page">
        <Page />
      </ErrorBoundary>,
    );
    expect(screen.getByRole('alert')).toHaveTextContent('The Studio page ran into a problem');
    expect(screen.getByText('lights is undefined')).toBeInTheDocument();
    broken = false;
    fireEvent.click(screen.getByRole('button', { name: /Try again/ }));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.getByText('The page')).toBeInTheDocument();
  });

  it('offers only a reload when the whole app failed', () => {
    render(
      <ErrorBoundary app>
        <Page />
      </ErrorBoundary>,
    );
    expect(screen.getByRole('alert')).toHaveTextContent('The Ctrl app ran into a problem');
    expect(screen.queryByRole('button', { name: /Try again/ })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Reload app/ })).toBeInTheDocument();
  });

  it('copies the details for a bug report', async () => {
    setClipboard(async () => {});
    render(
      <ErrorBoundary what="The Studio page">
        <Page />
      </ErrorBoundary>,
    );
    fireEvent.click(screen.getByRole('button', { name: /Copy details/ }));
    expect(await screen.findByRole('button', { name: /Copied/ })).toBeInTheDocument();
    const report = vi.mocked(navigator.clipboard.writeText).mock.calls[0][0];
    expect(report).toMatch(/^Ctrl app: The Studio page failed\n/);
    expect(report).toContain('Error: lights is undefined');
  });

  it('shows the details to copy by hand when copying fails', async () => {
    setClipboard(() => Promise.reject(new Error('Document is not focused')));
    render(
      <ErrorBoundary what="The Studio page">
        <Page />
      </ErrorBoundary>,
    );
    fireEvent.click(screen.getByRole('button', { name: /Copy details/ }));
    const box = await screen.findByRole('textbox', { name: 'Error details' });
    expect((box as HTMLTextAreaElement).value).toContain('Error: lights is undefined');
    expect(screen.getByRole('button', { name: /Copy them from the box/ })).toBeInTheDocument();
  });
});
