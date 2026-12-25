import { MarketingSite } from '../../components/MarketingSite';
import { pageMetadata } from '../../lib/site';
import { DemoReview } from './DemoReview';

export const metadata = pageMetadata('/demo', 'Browser demo | Tally', 'Check recorded readings of a handwritten pantry form.');

export default function DemoPage() {
  return <MarketingSite>
    <main id="main" className="marketing-container demo-main" tabIndex={-1}>
      <h1 className="sr-only">Browser demo</h1>
      <p className="demo-intro">This pantry form is made from NIST handwriting samples. The readings are what Tally got on a Mac, and some are wrong. Refresh the page to start over.</p>
      <DemoReview />
    </main>
  </MarketingSite>;
}
