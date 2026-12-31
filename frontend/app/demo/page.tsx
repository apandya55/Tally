import { MarketingSite } from '../../components/MarketingSite';
import { pageMetadata } from '../../lib/site';
import { DemoReview } from './DemoReview';

export const metadata = pageMetadata('/demo', 'Browser demo | Tally', 'Check recorded readings of a handwritten pantry form.');

export default function DemoPage() {
  return <MarketingSite>
    <main id="main" className="marketing-container demo-main" tabIndex={-1}>
      <DemoReview />
      <p className="demo-source">The handwriting comes from NIST samples, and the readings are what Tally got on a Mac.</p>
    </main>
  </MarketingSite>;
}
