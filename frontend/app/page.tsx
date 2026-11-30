import { CompareSheet } from '../components/CompareSheet';
import { InstallGuide } from '../components/InstallGuide';
import { MarketingSite } from '../components/MarketingSite';
import { OwnForms } from '../components/OwnForms';
import { BENCHMARK_URL, PILOT_CONTACT_URL } from '../lib/site';

const exported: [label: string, value: string, was?: string][] = [
  ['Date', '10/9'], ['First Name', 'Imara'], ['Last Name', 'Colva', 'Cola'], ['Street Address', '6852 Main Dr', '6852 Main De'],
  ['City', 'Cedar Falls', 'Cedar Fallśą'], ['ZIP', '62903'], ['Phone', '138-9332'], ['# in Household', '55'], ['# Adults', '47'],
];

/** Tally vs two other engines on 2,000 number crops. The intervals resample writers. */
const bars: [name: string, value: number, low: number, high: number, lead?: boolean][] = [
  ['Tally', 91.3, 89.5, 92.9, true], ['Apple Vision', 69.8, 66.9, 72.5], ['Tesseract', 11.3, 9.7, 13.0],
];

const faqs = [
  ['Where is my data processed?', 'Built-in OCR runs on your computer. If you configure a separate OCR command, check where it sends data.'],
  ['How accurate is it?', 'Tally read 91.3% of cropped number fields exactly. On simulated scans and photos of whole forms, it read about 87% of number fields and 71% of names and words exactly.'],
  ['Can I use my own form?', 'Yes. Add a blank PDF or scan of it in the workspace, check the suggested fields, and save. Forms with several pages need one layout per page.'],
  ['What if the handwriting is hard to read?', 'Correct the value, mark it blank or illegible, or undo your last decision. A person sees every value beside its handwriting before export.'],
  ['What files and computers are supported?', 'Install Tally on macOS or Linux. It accepts PDF, PNG, JPG, and WebP files up to 15 MB each.'],
  ['Is Tally free?', 'Yes. Tally’s source code is MIT-licensed with no subscription or per-form fee. Local PDF support uses PyMuPDF (AGPL-3.0 unless commercially licensed), and the bundled fonts have their own license notices.'],
  ['What happens to my scans after review?', 'Tally removes uploaded scans when review is complete. Reviewed values stay in the local workspace until you delete the batch.'],
] as const;

const wrongSquares = Array.from({ length: 12 }, (_, index) => 120 + index * 6);

export default function HomePage() {
  return <MarketingSite>
    <main id="main" className="marketing-container marketing-main" tabIndex={-1}>
      <section className="hero-layout" aria-labelledby="hero-title">
        <div className="hero-copy">
          <h1 id="hero-title">From paper to spreadsheet</h1>
          <p className="hero-lede">Tally reads handwritten forms on your computer. Bring any one-page form you already use, or print one of ours. Check what it read against the handwriting, then download a CSV or Excel file.</p>
          <div className="hero-actions">
            <a className="control control-primary large" href="/demo">Try the demo</a>
            <a className="control control-outline large" href="#install">Install locally</a>
          </div>
        </div>
        <CompareSheet />
      </section>

      <section className="exported" aria-labelledby="exported-title">
        <p id="exported-title"><strong>What you export.</strong> <span>Struck-out readings were corrected by the reviewer.</span></p>
        <dl className="xrow">
          {exported.map(([label, value, was]) => <div key={label}><dt>{label}</dt><dd>{value}{was && <s>{was}</s>}</dd></div>)}
        </dl>
      </section>

      <section className="landing-section" aria-labelledby="results-title">
        <div className="results-split">
          <div className="results-main">
            <h2 id="results-title">91% of cropped number fields read exactly</h2>
            <p className="muted">2,000 cropped number fields from 226 held-out NIST writers and held-out printed prompt slots.</p>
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
            <p className="results-note">Brackets show the 95% interval when resampling writers. On simulated scans and photos of whole forms, Tally read about 87% of number fields and 71% of names and words exactly. Review time has yet to be measured. <a href={BENCHMARK_URL}>Read the benchmark</a></p>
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

      <OwnForms />
      <InstallGuide />

      <section id="faq" className="landing-section" aria-labelledby="faq-title">
        <div className="faq-head">
          <h2 id="faq-title">Questions</h2>
          <a href={PILOT_CONTACT_URL}>Ask about a pilot</a>
        </div>
        <dl className="qa">
          {faqs.map(([question, answer]) => <div key={question}><dt>{question}</dt><dd>{answer}</dd></div>)}
        </dl>
      </section>
    </main>
  </MarketingSite>;
}
