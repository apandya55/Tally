'use client';

import Image from 'next/image';
import { useState } from 'react';

/** Where each reading sits on the 850 x 1100 pantry form, with the ones Tally was not sure of marked. */
const readings: [x: number, y: number, value: string, alone?: boolean][] = [
  [467, 102, '10/9'], [44, 182, 'Imara', true], [427, 182, 'Colva', true], [44, 264, '6852 Main De', true],
  [44, 347, 'Cedar Falls', true], [512, 347, '62903'], [44, 429, '138-9332'], [469, 429, '2', true],
  [44, 512, '2', true], [257, 512, '0'], [469, 512, '0'], [64, 593, 'Checked'], [277, 593, 'Unchecked'], [489, 593, 'Unchecked'],
];

const pairs: [label: string, image: string, width: number, height: number, read: string][] = [
  ['Date', '/examples/ink-date.webp', 161, 89, '10/9'],
  ['Last Name', '/examples/ink-lastname.webp', 169, 74, 'Colva'],
  ['Street Address', '/examples/ink-address.webp', 468, 79, '6852 Main De'],
  ['ZIP', '/examples/ink-zip.webp', 263, 76, '62903'],
  ['Phone', '/examples/ink-phone.webp', 365, 65, '138-9332'],
];

const SHEET_TOP = 60;
const SHEET_HEIGHT = 590;

export function CompareSheet() {
  const [split, setSplit] = useState(49);
  const place = (x: number, y: number) => ({ left: `${(x / 850 * 100).toFixed(2)}%`, top: `${((y - SHEET_TOP) / SHEET_HEIGHT * 100).toFixed(2)}%` });

  return <>
    <figure className="compare wide">
      <div className="compare-sheet">
        <Image className="compare-page" src="/examples/form-ink.webp" width={1360} height={1760} alt="A pantry intake form filled in by hand" loading="eager" />
        <div className="compare-read" style={{ clipPath: `inset(0 0 0 ${split}%)` }}>
          <Image className="compare-page compare-blank" src="/examples/blank-pantry.webp" width={680} height={880} alt="" loading="eager" />
          {readings.map(([x, y, value, alone]) => <span key={`${x}-${y}`} className={`reading${alone ? ' alone' : ''}`} style={place(x, y)}>{value}</span>)}
        </div>
        <div className="seam" style={{ left: `${split}%` }} aria-hidden="true">
          <span className="grip">
            <svg width="24" height="20" viewBox="0 0 24 20" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M8 4 2 10l6 6M16 4l6 6-6 6" /></svg>
          </span>
        </div>
        <input className="compare-range" type="range" min={4} max={96} value={split} onChange={event => setSplit(Number(event.target.value))}
          aria-label="Drag to compare the handwriting with Tally’s reading" />
      </div>
      <figcaption>Drag to compare the handwriting with Tally’s reading. Tally wasn’t sure of the values in dashed boxes, so it asks you. Handwriting from NIST SD19, read by Tally on a laptop.</figcaption>
    </figure>

    <div className="phone-pairs">
      <p className="pairs-head" aria-hidden="true"><span>Written</span><span>Tally read</span></p>
      <ul>
        {pairs.map(([label, image, width, height, read]) => <li key={label}>
          <span className="mono-label">{label}</span>
          <Image src={image} width={width} height={height} alt={`Handwritten ${label.toLowerCase()}`} loading="eager" />
          <strong>{read}</strong>
        </li>)}
      </ul>
      <p className="pairs-note">The street is misread: it says Dr. You fix that before you export. Handwriting from NIST SD19, read by Tally on a laptop.</p>
    </div>
  </>;
}
