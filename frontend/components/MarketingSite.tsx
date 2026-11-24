import type { ReactNode } from 'react';
import { Brand } from './Brand';
import { SiteHeader } from './SiteHeader';
import { APP_VERSION, CONTACT_URL, REPOSITORY_URL } from '../lib/site';

export function SiteFooter() {
  return <footer className="site-footer">
    <div className="footer-inner">
      <a className="brand" href="/" aria-label="Tally home"><Brand /></a>
      <p className="footer-version">Version {APP_VERSION}, MIT source · <a href={`${REPOSITORY_URL}/blob/main/THIRD_PARTY_NOTICES.md`}>Third-party notices</a></p>
      <nav aria-label="Footer">
        <a href={CONTACT_URL}>Contact</a>
        <a href="/privacy">Privacy</a>
        <a href={REPOSITORY_URL}>GitHub</a>
      </nav>
    </div>
  </footer>;
}

export function MarketingSite({ children }: { children: ReactNode }) {
  return <div className="marketing-site">
    <SiteHeader mode="marketing" />
    {children}
    <SiteFooter />
  </div>;
}
