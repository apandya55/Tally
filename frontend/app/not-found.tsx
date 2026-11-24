import Image from 'next/image';
import { MarketingSite } from '../components/MarketingSite';

const pages: [href: string, name: string, note: string][] = [
  ['/', 'Home', 'How Tally reads a form'],
  ['/demo', 'Browser demo', 'Review a real filled form'],
  ['/app', 'Workspace', 'Your batches on this computer'],
  ['/help', 'Help', 'Setup and first batch'],
  ['/privacy', 'Privacy', 'What Tally keeps and deletes'],
];

export default function NotFound() {
  return <MarketingSite>
    <main id="main" className="marketing-container not-found-main" tabIndex={-1}>
      <div className="lost">
        <div className="lost-copy">
          <div>
            <h1>Page not found</h1>
            <p className="lead">Nothing is filed at this address. One of these may be what you wanted.</p>
          </div>
          <nav className="lost-links" aria-label="Pages">
            {pages.map(([href, name, note]) => <a key={href} href={href}><span>{name}</span><small>{note}</small></a>)}
          </nav>
        </div>
        <div className="lost-sheet" aria-hidden="true">
          <p>Community Food Pantry — Household Registration</p>
          <Image src="/examples/blank-pantry.webp" width={680} height={880} alt="" loading="eager" />
        </div>
      </div>
    </main>
  </MarketingSite>;
}
