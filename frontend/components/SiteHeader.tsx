import { Brand } from './Brand';
import { Button } from './ui/button';
import { REPOSITORY_URL } from '../lib/site';

type Guide = 'help' | 'privacy';

export function SiteHeader({ guide, mode = 'app' }: { guide?: Guide; mode?: 'app' | 'marketing' }) {
  const marketing = mode === 'marketing';
  return (
    <>
      <a className="skip" href="#main">Skip to content</a>
      <header className={`topbar${marketing ? ' marketing-topbar' : ''}`}>
        <div className="topbar-inner">
          <div className="header-brand">
            <a className="brand" href="/" aria-label="Tally home"><Brand /></a>
          </div>
          <nav className="main-nav" aria-label="Primary">
            {marketing ? (
              <>
                <a className="nav-link" href="/">Home</a>
                <a className="nav-link" href="/demo">Demo</a>
                <a className="nav-link" href="/help">Help</a>
                <a className="nav-link" href={REPOSITORY_URL}>GitHub</a>
              </>
            ) : (
              <>
                <a className="nav-link" href="/app" aria-current={!guide ? 'page' : undefined}>Workspace</a>
                <a className="nav-link" href="/help" aria-current={guide === 'help' ? 'page' : undefined}>Help</a>
                <a className="nav-link" href="/privacy" aria-current={guide === 'privacy' ? 'page' : undefined}>Privacy</a>
              </>
            )}
          </nav>
          <div className="header-status">
            {marketing ? (
              <a className="control control-outline small header-workspace" href="/app">Open workspace</a>
            ) : (
              <Button variant="outline" id="access-token-button" type="button" hidden>Set access token</Button>
            )}
          </div>
        </div>
      </header>
    </>
  );
}
