'use client';

import type { ReactNode } from 'react';
import { usePathname } from 'next/navigation';
import { Brand } from './Brand';
import { Button } from './ui/button';
import { REPOSITORY_URL } from '../lib/site';

const links: [href: string, name: string][] = [
  ['/demo', 'Demo'],
  ['/help', 'Help'],
  [REPOSITORY_URL, 'GitHub'],
];

function TopBar({ children, className = '' }: { children: ReactNode; className?: string }) {
  return (
    <>
      <a className="skip" href="#main">Skip to content</a>
      <header className={`topbar ${className}`}>
        <div className="topbar-inner">
          <a className="brand" href="/" aria-label="Tally home"><Brand /></a>
          {children}
        </div>
      </header>
    </>
  );
}

/** The header on every page outside the workspace. Only the current-page mark changes. */
export function SiteHeader() {
  const pathname = usePathname();
  return <TopBar>
    <nav className="main-nav" aria-label="Primary">
      {links.map(([href, name]) => <a className="nav-link" key={href} href={href} aria-current={pathname === href ? 'page' : undefined}>{name}</a>)}
    </nav>
    <div className="header-status">
      <a className="control control-outline small" href="/app">Open workspace</a>
    </div>
  </TopBar>;
}

/** The workspace keeps only what someone needs while working. */
export function WorkspaceHeader() {
  return <TopBar className="workspace-topbar">
    <div className="header-status">
      {/* The workspace script shows this when the server asks for a token. */}
      <Button variant="outline" id="access-token-button" type="button" hidden>Set access token</Button>
      <a className="nav-link" href="/help">Help</a>
    </div>
  </TopBar>;
}
