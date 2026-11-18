import { Component, Suspense, type CSSProperties, type ReactNode } from 'react';
import i18n from '../../i18n';
import { logError } from '../../state/logging';
import { bootDone } from '../../state/bootLoader';
import { isChunkLoadError } from '../../utils/chunkLoad';
import { Dialog } from '../ui/Dialog';

interface Props {
  children: ReactNode;
  fallback?: ReactNode;
  // Optional label that becomes the logging scope ('panel.<name>') and is
  // shown in the default fallback so the user knows which surface failed.
  // Top-level boundaries should always pass a name; the fallback is much
  // more useful when it identifies the surface.
  name?: string;
  // How the default fallback is laid out:
  // - 'inline': one compact line that fits inside a panel slot.
  // - 'panel': a card that takes the place of a larger surface (the canvas).
  // - 'overlay': the same card centred over the page, for surfaces that are
  //   overlays themselves (dialogs) and have no slot of their own.
  // - 'page': the whole window, for the boundary around the app root.
  variant?: 'inline' | 'panel' | 'overlay' | 'page';
  // For 'overlay': closes the surface. The failure is then a dialog on the
  // dialog stack that Escape and its Close button dismiss, so a surface that
  // failed never holds the window.
  onClose?: () => void;
  // Resets the boundary when one of these values changes — handy when the
  // user navigates away from the broken surface; without this, "Try again"
  // is the only escape hatch.
  resetKeys?: ReadonlyArray<unknown>;
}

interface State {
  hasError: boolean;
  error?: Error;
  componentStack?: string;
  copied?: boolean;
}

const cardStyle: CSSProperties = {
  maxWidth: 520,
  padding: '16px 18px',
  fontSize: 13,
  color: 'var(--text)',
  background: 'var(--surface)',
  border: '1px solid color-mix(in srgb, var(--danger) 45%, var(--border))',
  borderRadius: 'var(--radius)',
  boxShadow: 'var(--shadow-lg)',
};

const messageStyle: CSSProperties = {
  margin: '8px 0 0',
  maxHeight: 160,
  overflow: 'auto',
  whiteSpace: 'pre-wrap',
  wordBreak: 'break-word',
  fontFamily: 'var(--mono, ui-monospace, monospace)',
  fontSize: 12,
  color: 'var(--danger)',
};

function reloadPage() {
  window.location.reload();
}

export default class ErrorBoundary extends Component<Props, State> {
  constructor(props: Props) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError(error: Error): Partial<State> {
    return { hasError: true, error, copied: false };
  }

  override componentDidUpdate(prev: Props) {
    if (!this.state.hasError) return;
    const prevKeys = prev.resetKeys ?? [];
    const nextKeys = this.props.resetKeys ?? [];
    if (prevKeys.length !== nextKeys.length) {
      this.setState({ hasError: false });
      return;
    }
    for (let i = 0; i < nextKeys.length; i += 1) {
      if (!Object.is(prevKeys[i], nextKeys[i])) {
        this.setState({ hasError: false });
        return;
      }
    }
  }

  override componentDidCatch(error: Error, errorInfo: React.ErrorInfo) {
    const scope = this.props.name ? `panel.${this.props.name}` : 'panel.unknown';
    logError(scope, error);
    // componentStack lives on errorInfo, not error — keep it visible in
    // DevTools without folding it into the structured log payload.
    console.error(`[${scope}] componentStack`, errorInfo.componentStack);
    this.setState({ componentStack: errorInfo.componentStack ?? undefined });
    // A crash before the app signalled readiness would stay hidden behind the
    // boot loader.
    if (this.props.variant === 'page') bootDone();
  }

  private copyDetails = () => {
    const { error, componentStack } = this.state;
    const details = [
      `BioNodulo ${__APP_VERSION__}`,
      `Surface: ${this.props.name ?? 'unknown'}`,
      error?.stack || error?.message || String(error),
      componentStack ? `Component stack:${componentStack}` : '',
    ].filter(Boolean).join('\n\n');
    const done = () => this.setState({ copied: true });
    void navigator.clipboard?.writeText(details).then(done).catch(error => logError('errorBoundary.copy', error));
  };

  override render() {
    if (!this.state.hasError) return this.props.children;
    if (this.props.fallback !== undefined) return this.props.fallback;

    const variant = this.props.variant ?? 'panel';
    const tryAgain = () => this.setState({ hasError: false });
    const message = this.state.error?.message || i18n.t('errorBoundary.unknownError');
    // Code that did not arrive stays missing until the page reloads, so trying
    // again would only show the same error.
    const loadFailed = isChunkLoadError(this.state.error);

    if (variant === 'overlay' && this.props.onClose) {
      const { onClose } = this.props;
      return (
        <Dialog
          title={loadFailed ? i18n.t('errorBoundary.loadFailedTitle')
            : i18n.t('errorBoundary.inlineCrashed', { name: this.props.name ?? i18n.t('errorBoundary.dialogName') })}
          size="sm"
          className="error-boundary-dialog"
          onClose={onClose}
          footer={(
            <>
              <button type="button" className="btn" onClick={onClose}>{i18n.t('common.close')}</button>
              <button type="button" className="btn btn-primary" onClick={reloadPage}>{i18n.t('errorBoundary.reload')}</button>
            </>
          )}
        >
          <div role="alert">
            {loadFailed && <p style={{ margin: 0 }}>{i18n.t('errorBoundary.loadFailedHint')}</p>}
            <pre style={messageStyle}>{message}</pre>
          </div>
        </Dialog>
      );
    }

    if (variant === 'inline') {
      return (
        <div
          role="alert"
          style={{
            padding: '6px 10px', fontSize: 12, color: 'var(--danger)',
            background: 'color-mix(in srgb, var(--danger) 10%, var(--surface))',
            border: '1px solid color-mix(in srgb, var(--danger) 35%, var(--border))', borderRadius: 4,
          }}
        >
          <span style={{ fontWeight: 600 }}>
            {i18n.t('errorBoundary.inlineCrashed', {
              name: this.props.name ?? i18n.t('errorBoundary.panelFallbackName'),
            })}
          </span>
          : <span>{message}</span>{' '}
          <button className="btn btn-sm" onClick={loadFailed ? reloadPage : tryAgain} style={{ marginLeft: 6 }}>
            {loadFailed ? i18n.t('errorBoundary.reload') : i18n.t('errorBoundary.retryInline')}
          </button>
        </div>
      );
    }

    if (variant === 'page') {
      return (
        <div
          role="alert"
          style={{
            position: 'fixed', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center',
            padding: 24, background: 'var(--canvas)', color: 'var(--text)',
          }}
        >
          <div style={cardStyle}>
            <div style={{ fontSize: 16, fontWeight: 650 }}>{i18n.t('errorBoundary.pageTitle')}</div>
            <p style={{ margin: '6px 0 0', color: 'var(--text-2)' }}>{i18n.t('errorBoundary.pageHint')}</p>
            <pre style={messageStyle}>{message}</pre>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 14 }}>
              <button className="btn btn-primary" onClick={reloadPage}>{i18n.t('errorBoundary.reload')}</button>
              <button className="btn" onClick={this.copyDetails}>
                {this.state.copied ? i18n.t('errorBoundary.detailsCopied') : i18n.t('errorBoundary.copyDetails')}
              </button>
              <span style={{ marginLeft: 'auto', fontSize: 11, color: 'var(--muted)' }}>
                {i18n.t('errorBoundary.version', { version: __APP_VERSION__ })}
              </span>
            </div>
          </div>
        </div>
      );
    }

    const card = (
      <div role="alert" style={cardStyle}>
        <div style={{ fontWeight: 600 }}>
          {!this.props.name ? i18n.t('errorBoundary.generic')
            : variant === 'overlay' ? i18n.t('errorBoundary.inlineCrashed', { name: this.props.name })
              : i18n.t('errorBoundary.panelCrashed', { name: this.props.name })}
        </div>
        <pre style={messageStyle}>{message}</pre>
        <div style={{ display: 'flex', gap: 8, marginTop: 12 }}>
          {!loadFailed && <button className="btn btn-primary" onClick={tryAgain}>{i18n.t('errorBoundary.tryAgain')}</button>}
          <button className={loadFailed ? 'btn btn-primary' : 'btn'} onClick={reloadPage}>{i18n.t('errorBoundary.reload')}</button>
        </div>
      </div>
    );

    if (variant === 'overlay') {
      return <div className="modal-overlay">{card}</div>;
    }
    return (
      <div style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 24 }}>
        {card}
      </div>
    );
  }
}

/**
 * A surface whose code is loaded on first use (a dialog, a preview, a drawer):
 * nothing while the code arrives, then the surface. A failure, whether the code
 * did not arrive or the surface threw, is shown in a dialog that `onClose`
 * dismisses, with Reload; the rest of the editor is never covered or replaced.
 */
export function LazySurface({ name, onClose, fallback = null, children }: {
  name: string;
  onClose: () => void;
  fallback?: ReactNode;
  children: ReactNode;
}) {
  return (
    <ErrorBoundary name={name} variant="overlay" onClose={onClose}>
      <Suspense fallback={fallback}>{children}</Suspense>
    </ErrorBoundary>
  );
}
