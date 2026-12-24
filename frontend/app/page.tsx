import { CompareSheet } from '../components/CompareSheet';
import { HowItWorks } from '../components/HowItWorks';
import { InstallGuide } from '../components/InstallGuide';
import { MarketingSite } from '../components/MarketingSite';
import { OwnForms } from '../components/OwnForms';
import { BENCHMARK_URL, PILOT_CONTACT_URL } from '../lib/site';

/** Tally vs two other engines on 2,000 number crops. The intervals resample writers. */
const bars: [name: string, value: number, low: number, high: number, lead?: boolean][] = [
  ['Tally', 91.3, 89.5, 92.9, true], ['Apple Vision', 69.8, 66.9, 72.5], ['Tesseract', 11.3, 9.7, 13.0],
];

const faqs = [
  ['Where is my data processed?', 'Your forms never leave your computer. Built-in handwriting recognition runs offline with no account, cloud upload, or analytics. If you configure a separate OCR command, check where it sends data.'],
  ['Can we use it with client information?', 'Check your own privacy rules first, especially for health records. Start with a blank form and made-up names. When you use real forms, run Tally on a computer your organization already trusts with them.'],
  ['Do we still need to keep the paper?', 'Yes. Keep originals for as long as your funder or food bank requires. Tally replaces the retyping, and the paper stays your record.'],
  ['How accurate is it?', 'Tally read 91.3% of cropped number fields exactly. On simulated scans and photos of whole forms, it read about 87% of number fields and 71% of names and words exactly.'],
  ['Can I use my own form?', 'Yes. Add a blank PDF or scan of it in the workspace, check the suggested fields, and save. Forms with several pages need one layout per page.'],
  ['What if the handwriting is hard to read?', 'Correct the value, mark it blank or illegible, or undo your last decision. A person sees every value beside its handwriting before export.'],
  ['What files and computers are supported?', 'Download Tally for a Mac with an Apple chip, or install it from source on Mac or Linux. There is a Windows download too, but it has not been tested on a real PC yet. It accepts PDF, PNG, JPG, and WebP files up to 15 MB each. On a Mac it also opens iPhone HEIC photos.'],
  ['Is Tally free?', 'Yes. Tally’s source code is MIT-licensed with no subscription or per-form fee. Local PDF support uses PyMuPDF (AGPL-3.0 unless commercially licensed), and the bundled fonts have their own license notices.'],
  ['What happens to my scans after review?', 'Tally removes uploaded scans when review is complete. Reviewed values stay in the local workspace until you delete the batch.'],
] as const;

const wrongSquares = Array.from({ length: 12 }, (_, index) => 120 + index * 6);

export default function HomePage() {
  return <MarketingSite>
    <main id="main" className="marketing-container marketing-main" tabIndex={-1}>
      <section className="hero" aria-labelledby="hero-title">
        <div className="hero-top">
          <h1 id="hero-title">Turn handwritten forms into a spreadsheet</h1>
          <div className="hero-copy">
            <p className="hero-lede">Stop retyping sign-up sheets and intake forms. Tally is a free app that reads the handwriting on your own computer, so your forms stay with you.</p>
            <div className="hero-actions">
              <a className="control control-primary large" href="/demo">Try it in your browser</a>
              <a className="control control-outline large" href="#install">Download Tally</a>
            </div>
          </div>
        </div>
        <HowItWorks />
      </section>

      <section className="landing-section" aria-labelledby="reading-title">
        <div className="reading-layout">
          <div className="reading-copy">
            <h2 id="reading-title">See a whole form being read</h2>
            <p className="muted">Compare what a person wrote with what Tally made of it. Answers it is unsure about are shown to you one at a time.</p>
          </div>
          <CompareSheet />
        </div>
      </section>

      <OwnForms />

      <section className="landing-section" aria-labelledby="results-title">
        <div className="results-split">
          <div className="results-main">
            <h2 id="results-title">How accurate is it?</h2>
            <p className="results-lede">Not perfect, which is why you check its work. On simulated scans and photos of whole forms, Tally read about 87% of number answers and 71% of names and words exactly.</p>
            <h3>Single numbers: 91% read exactly</h3>
            <p className="muted">A test on 2,000 handwritten numbers, cut out one by one, from 226 people whose writing Tally was not trained on.</p>
            <div className="bars" role="img" aria-label="Number fields read exactly: Tally 91.3%, Apple Vision 69.8%, Tesseract 11.3%">
              {bars.map(([name, value, low, high, lead]) => <div className="bar-row" key={name} aria-hidden="true">
                <span className="bar-name">{name}</span>
                <span className="track">
                  <span className={`bar${lead ? ' lead' : ''}`} style={{ width: `${value}%` }} />
                  <span className="bar-value" style={value > 50 ? { right: `calc(${100 - value}% + 44px)`, color: lead ? '#fff' : undefined } : { left: `calc(${value + 1.7}% + 14px)` }}>{value.toFixed(1)}%</span>
                  <span className="ci" style={{ left: `${low}%`, width: `${high - low}%` }} />
                </span>
              </div>)}
            </div>
            <p className="results-note">Handwriting comes from NIST. Brackets show the 95% interval when resampling writers. On 50 event sign-in sheets, Tally took ~30% less time than typing. <a href={BENCHMARK_URL}>Read the benchmark</a></p>
            <dl className="results-facts">
              <dt>95%</dt><dd>of number errors were in the least-trusted third</dd>
              <dt>7.8</dt><dd>review actions per form, down from 15</dd>
            </dl>
          </div>
          <div className="results-dots">
            <svg viewBox="0 0 425 347" role="img" aria-label="4,079 squares, 12 of them red, for the values in quick check that were wrong">
              <defs><pattern id="dots" width="6" height="6" patternUnits="userSpaceOnUse"><rect width="4" height="4" fill="#c3cbd3" /></pattern></defs>
              <rect width="426" height="342" fill="url(#dots)" />
              <rect y="342" width="120" height="5" fill="url(#dots)" />
              {wrongSquares.map(x => <rect key={x} x={x} y="342" width="4" height="4" fill="#a3261d" />)}
            </svg>
            <h3>12 of 4,079 quick-check values were wrong</h3>
            <p className="muted">The red squares at the end. That count includes checkboxes and blanks. For numbers alone, 99.4% were correct.</p>
          </div>
        </div>
      </section>

      <InstallGuide />

      <section id="faq" className="landing-section" aria-labelledby="faq-title">
        <div className="faq-head">
          <h2 id="faq-title">Questions</h2>
          <a href={PILOT_CONTACT_URL}>Request a free 15-min setup</a>
        </div>
        <dl className="qa">
          {faqs.map(([question, answer]) => <div key={question}><dt>{question}</dt><dd>{answer}</dd></div>)}
        </dl>
      </section>
    </main>
  </MarketingSite>;
}
