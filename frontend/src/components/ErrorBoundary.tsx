import { Component, type ErrorInfo, type ReactNode } from 'react';
import { Check, Copy, RefreshCw, TriangleAlert } from 'lucide-react';

interface Props {
  children: ReactNode;
  /** What broke, for the message: "the Studio page". */
  what?: string;
  /** The whole app: fills the window and offers only a reload. */
  app?: boolean;
}

interface State {
  error: Error | null;
  details: string;
  copied: boolean;
  /** The full details are shown: copying failed (an unfocused window, say), so they can be copied by hand. */
  shown: boolean;
}

/**
 * Shows what went wrong when its children fail to render, instead of a blank window. A page's
 * boundary leaves the rest of the app working; "Try again" renders the page afresh.
 */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null, details: '', copied: false, shown: false };

  static getDerivedStateFromError(error: unknown): Partial<State> {
    return { error: error instanceof Error ? error : new Error(String(error)), copied: false, shown: false };
  }

  componentDidCatch(error: unknown, info: ErrorInfo) {
    // Chrome's stack starts with "Name: message"; Firefox's doesn't.
    const title = error instanceof Error ? `${error.name}: ${error.message}` : String(error);
    const stack = error instanceof Error ? (error.stack ?? '') : '';
    const message = stack.startsWith(title) ? stack : `${title}\n${stack}`.trim();
    this.setState({ details: `${message}\n\nIn:${info.componentStack ?? ''}`.trim() });
    console.error(`Ctrl app: ${this.props.what ?? 'the app'} failed to render`, error);
  }

  private retry = () => this.setState({ error: null, details: '', copied: false, shown: false });

  private report = () =>
    `Ctrl app: ${this.props.what ?? 'the app'} failed\n${location.href}\n${navigator.userAgent}\n\n${this.state.details}`;

  private copy = () => {
    const shown = () => this.setState({ shown: true });
    if (!navigator.clipboard) return shown();
    navigator.clipboard.writeText(this.report()).then(() => this.setState({ copied: true }), shown);
  };

  render() {
    const { error, copied, shown } = this.state;
    if (!error) return this.props.children;
    const { what = 'This page', app = false } = this.props;
    const button =
      'flex items-center gap-2 px-4 py-2 rounded-lg border text-[10px] font-bold uppercase tracking-widest transition-all';
    return (
      <div
        role="alert"
        className={`flex items-center justify-center p-8 ${app ? 'min-h-screen bg-charcoal text-white' : 'h-full min-h-[320px]'}`}
      >
        <div className="max-w-lg w-full glass-card p-6 space-y-4">
          <div className="flex items-center gap-3 text-amber-300">
            <TriangleAlert className="w-5 h-5 shrink-0" />
            <div className="text-sm font-bold uppercase tracking-widest">
              {app ? 'The Ctrl app ran into a problem' : `${what} ran into a problem`}
            </div>
          </div>
          <p className="text-xs text-white/60 leading-relaxed">
            {app
              ? "Something in the app failed, so it can't show this screen. Your devices keep their settings. Reloading usually fixes it."
              : "Something on this page failed, so it can't be shown. The rest of the app still works, and your devices keep their settings."}
          </p>
          {shown ? (
            <textarea
              readOnly
              aria-label="Error details"
              value={this.report()}
              onFocus={(e) => e.currentTarget.select()}
              autoFocus
              className="w-full h-40 text-[11px] font-mono text-white/60 bg-black/30 border border-border rounded-lg p-3 resize-y"
            />
          ) : (
            <pre className="text-[11px] font-mono text-white/50 bg-black/30 border border-border rounded-lg p-3 whitespace-pre-wrap break-words max-h-32 overflow-auto">
              {error.message || error.name}
            </pre>
          )}
          <div className="flex flex-wrap gap-2">
            {!app && (
              <button onClick={this.retry} className={`${button} border-acid/40 text-acid hover:bg-acid/10`}>
                <RefreshCw className="w-3 h-3" /> Try again
              </button>
            )}
            <button
              onClick={() => location.reload()}
              className={`${button} ${app ? 'border-acid/40 text-acid hover:bg-acid/10' : 'border-white/10 text-white/60 hover:text-white'}`}
            >
              <RefreshCw className="w-3 h-3" /> Reload app
            </button>
            <button onClick={this.copy} className={`${button} border-white/10 text-white/60 hover:text-white`}>
              {copied ? <Check className="w-3 h-3" /> : <Copy className="w-3 h-3" />}
              {copied ? 'Copied' : shown ? 'Copy them from the box' : 'Copy details'}
            </button>
          </div>
        </div>
      </div>
    );
  }
}
