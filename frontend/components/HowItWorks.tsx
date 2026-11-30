import Image from 'next/image';

const checks: { label: string; image: string; width: number; height: number; read: string; fixed?: string }[] = [
  { label: 'ZIP', image: '/examples/ink-zip.webp', width: 263, height: 76, read: '62903' },
  { label: 'Last name', image: '/examples/ink-lastname.webp', width: 169, height: 74, read: 'Cola', fixed: 'Colva' },
  { label: 'Phone', image: '/examples/ink-phone.webp', width: 365, height: 65, read: '138-9332' },
];

const columns = ['First name', 'Last name', 'ZIP', 'Phone'];
const row = ['Imara', 'Colva', '62903', '138-9332'];

/** The whole idea in one look: paper, a quick check, a spreadsheet. */
export function HowItWorks() {
  return <ol className="flow" aria-label="How Tally works">
    <li>
      <div className="flow-head">
        <h2><span>1</span> Scan your paper forms</h2>
        <p>A scanner or a phone photo both work.</p>
      </div>
      <div className="flow-card flow-paper">
        <Image src="/examples/form-ink.webp" width={1360} height={1760} alt="A food pantry registration form filled in by hand" loading="eager" />
      </div>
    </li>
    <li>
      <div className="flow-head">
        <h2><span>2</span> Check what Tally read</h2>
        <p>It makes mistakes. You fix them.</p>
      </div>
      <ul className="flow-card flow-checks">
        {checks.map(({ label, image, width, height, read, fixed }) => <li key={label} className={fixed ? 'wrong' : undefined}>
          <span className="flow-label">{label}</span>
          <Image src={image} width={width} height={height} alt={`Handwritten ${label}`} loading="eager" />
          {fixed
            ? <span className="flow-read"><s><span className="sr-only">Tally read </span>{read}</s><strong><span className="sr-only">corrected to </span>{fixed}</strong></span>
            : <span className="flow-read"><strong><span className="sr-only">Tally read </span>{read}</strong></span>}
        </li>)}
      </ul>
    </li>
    <li>
      <div className="flow-head">
        <h2><span>3</span> Download a spreadsheet</h2>
        <p>Excel or CSV, one row per form.</p>
      </div>
      <div className="flow-card flow-sheet">
        <table>
          <thead>
            <tr aria-hidden="true"><td />{['C', 'D', 'E', 'F'].map(letter => <td key={letter}>{letter}</td>)}</tr>
            <tr><th aria-hidden="true">1</th>{columns.map(name => <th key={name} scope="col">{name}</th>)}</tr>
          </thead>
          <tbody>
            <tr className="filled"><th aria-hidden="true">2</th>{row.map(value => <td key={value}>{value}</td>)}</tr>
            {[3, 4, 5, 6].map(number => <tr key={number} aria-hidden="true"><th>{number}</th>{number === 3 ? <td className="next" colSpan={4}>Your next form</td> : columns.map(name => <td key={name} />)}</tr>)}
          </tbody>
        </table>
      </div>
    </li>
  </ol>;
}
