import { MarketingSite } from '../../components/MarketingSite';
import { pageMetadata } from '../../lib/site';
import { DemoReview } from './DemoReview';

export const metadata = pageMetadata('/demo', 'Browser demo | Tally', 'Check recorded readings of a handwritten pantry form.');

export default function DemoPage() {
  return <MarketingSite>
    <main id="main" className="marketing-container demo-main" tabIndex={-1}>
      <h1 className="sr-only">Browser demo</h1>
      <p className="demo-intro">Try reviewing a pantry intake form made from NIST handwriting samples. Tally recorded these readings on a Mac. Some need correcting. Refreshing the page resets your review.</p>
      <DemoReview />
    </main>
  </MarketingSite>;
}
