'use client';

import Image from 'next/image';
import { useState } from 'react';
import { FIELD_TYPES, OWN_FORMS } from '../lib/own-forms';

type Stage = 'blank' | 'found' | 'filled';

const stages: [Stage, string][] = [['blank', 'Blank form'], ['found', 'Fields Tally found'], ['filled', 'Filled copy, read']];

/** Column letters start at C, because A and B hold the form number and its source. */
const letter = (index: number) => {
  const n = index + 2;
  return (n < 26 ? '' : String.fromCharCode(64 + Math.floor(n / 26))) + String.fromCharCode(65 + (n % 26));
};
const percent = (value: number) => `${(value * 100).toFixed(2)}%`;

export function OwnForms() {
  const [order, setOrder] = useState([0, 1, 2, 3]);
  const [wanted, setStage] = useState<Stage>('found');
  const [hot, setHot] = useState(-1);
  const front = OWN_FORMS[order[0]];
  const stage = wanted === 'filled' && !front.read ? 'found' : wanted;
  const visible = front.fields.slice(0, 15);

  const bring = (index: number) => { setOrder([index, ...order.filter(item => item !== index)]); setHot(-1); };

  return <section className="landing-section" id="templates" aria-labelledby="own-title">
    <div className="own-head">
      <div>
        <h2 id="own-title">Use your own form</h2>
        <p>Upload a blank copy of any one-page form. Tally suggests the fields, and you correct them once.</p>
      </div>
      <fieldset className="stages">
        <legend className="sr-only">Show</legend>
        {stages.filter(([id]) => id !== 'filled' || front.read).map(([id, label]) => <label key={id} className="pick">
          <input type="radio" name="stage" value={id} checked={stage === id} onChange={() => setStage(id)} />
          <span className={`cb${stage === id ? ' on' : ''}`} aria-hidden="true" />
          <span>{label}</span>
        </label>)}
      </fieldset>
    </div>

    <div className="own">
      <div className="pile">
        {OWN_FORMS.map((form, index) => {
          const place = order.indexOf(index);
          const top = place === 0;
          return <div key={form.name} className={`psheet p${place}`}>
            <button type="button" className="ptitle" aria-pressed={top} onClick={() => bring(index)}>{form.title}</button>
            <div className="pbody" aria-hidden={top ? undefined : true}>
              <div className="pimg" style={{ marginTop: `-${(form.cut * form.height / form.width * 100).toFixed(2)}%` }}>
                <Image src={form.image} width={form.width} height={form.height} alt={top ? `Blank ${form.title}` : ''} loading="eager" />
                {top && stage === 'filled' && <Image className="filled" src="/examples/soccer-form.webp" width={1360} height={1760} alt="The soccer form filled in by hand" loading="eager" />}
                {top && stage !== 'blank' && form.fields.map(([label, , left, topEdge, width, height], n) =>
                  <span key={`${label}-${n}`} className={`found${hot === n ? ' hot' : ''}`} onMouseEnter={() => setHot(n)} onMouseLeave={() => setHot(-1)}
                    style={{ left: percent(left), top: percent(topEdge), width: percent(width), height: percent(height) }} />)}
              </div>
            </div>
          </div>;
        })}
      </div>

      <div className="columns">
        <div className="columns-head">
          <h3>{stage === 'blank' ? 'No fields yet' : stage === 'found' ? 'Suggested columns' : 'What Tally read'}</h3>
          <span>{stage === 'blank' ? '' : `${front.fields.length} fields`}</span>
        </div>
        <ol>
          {visible.map(([label, type], n) => <li key={`${label}-${n}`} className={hot === n && stage !== 'blank' ? 'hot' : undefined}
            onMouseEnter={() => setHot(n)} onMouseLeave={() => setHot(-1)}>
            <span className="mono-label" aria-hidden="true">{letter(n)}</span>
            <span>{stage === 'blank' ? '' : label}</span>
            <span className={stage === 'filled' ? 'read' : 'kind'}>{stage === 'blank' ? '' : stage === 'found' ? FIELD_TYPES[type] : front.read?.[n]}</span>
          </li>)}
        </ol>
        <p className="columns-note">
          {stage === 'blank' ? 'Fields become spreadsheet columns, in the order shown on the page.'
            : stage === 'filled' ? 'Handwriting from NIST SD19. Tally misread the allergy note and put a capital T in the signature. On a form you add, you accept every answer yourself until you tell Tally to trust its sure ones.'
              : `${front.fields.length > 15 ? `And ${front.fields.length - 15} more. ` : ''}These four forms were drawn to test field finding. It has not been measured on a collection of real forms.`}
        </p>
      </div>
    </div>

    <div className="own-foot">
      <p>No form yet? Print <a href="/forms/pantry_intake.pdf">pantry intake</a>, <a href="/forms/event_signin.pdf">event sign-in</a>, or the <a href="/forms/survey_8q.pdf">8-question survey</a>.</p>
      <p><a href="/help#layouts">How to add a form</a></p>
    </div>
  </section>;
}
