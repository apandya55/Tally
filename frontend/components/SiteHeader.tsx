'use client';

import { usePathname } from 'next/navigation';
import { Brand } from './Brand';
import { Button } from './ui/button';
import { REPOSITORY_URL } from '../lib/site';

const links: [href: string, name: string][] = [
  ['/', 'Home'],
  ['/demo', 'Demo'],
  ['/help', 'Help'],
  ['/privacy', 'Privacy'],
  [REPOSITORY_URL, 'GitHub'],
];

/** One header for every page. Only the current-page mark changes. */
export function SiteHeader() {
  const pathname = usePathname();
  const current = (href: string) => (pathname === href ? 'page' : undefined);
  return (
    <>
      <a className="skip" href="#main">Skip to content</a>
      <header className="topbar">
        <div className="topbar-inner">
          <div className="header-brand">
            <a className="brand" href="/" aria-label="Tally home"><Brand /></a>
          </div>
          <nav className="main-nav" aria-label="Primary">
            {links.map(([href, name]) => <a className="nav-link" key={href} href={href} aria-current={current(href)}>{name}</a>)}
          </nav>
          <div className="header-status">
            {/* Only the workspace script uses this, and shows it when the server asks for a token. */}
            {pathname === '/app' && <Button variant="outline" id="access-token-button" type="button" hidden>Set access token</Button>}
            <a className="control control-outline small header-workspace" href="/app" aria-current={current('/app')}>Open workspace</a>
          </div>
        </div>
      </header>
    </>
  );
}
