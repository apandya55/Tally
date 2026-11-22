'use client';

import Image from 'next/image';
import { useEffect, useRef, useState, type FormEvent } from 'react';
import demo from '../../lib/demo.json';
import { TallyMarks } from '../../components/TallyMarks';

// tools/make_demo.py recorded this. These are the app's real guesses, mistakes too.
type Field = (typeof demo.quick)[number];
type Decision = { field: Field; value: string; status: 'Confirmed' | 'Corrected' | 'Blank' | 'Illegible' };

const show = (field: Field) => field.kind === 'checkbox' ? field.value.charAt(0).toUpperCase() + field.value.slice(1) : field.value;

export function DemoReview() {
  const [aside, setAside] = useState<string[]>([]);
  const [queue, setQueue] = useState<Field[] | null>(null);
  const [decisions, setDecisions] = useState<Decision[]>([]);
  const [value, setValue] = useState('');
  const [error, setError] = useState('');
  const heading = useRef<HTMLHeadingElement>(null);
  const moveFocus = useRef(false);
  const alone = decisions.filter(decision => queue?.includes(decision.field)).length;
  const field = queue?.[alone];
  const total = demo.quick.length + demo.alone.length;

  useEffect(() => {
    if (!moveFocus.current) return;
    heading.current?.focus();
    moveFocus.current = false;
  }, [decisions.length, queue]);

  function confirmQuick() {
    const kept = demo.quick.filter(item => !aside.includes(item.id));
    const next = [...demo.quick.filter(item => aside.includes(item.id)), ...demo.alone];
    moveFocus.current = true;
    setDecisions(kept.map(item => ({ field: item, value: item.value, status: 'Confirmed' as const })));
    setQueue(next);
    setValue(next[0]?.value ?? '');
  }

  function advance(next: Omit<Decision, 'field'>) {
    if (!field || !queue) return;
    moveFocus.current = true;
    setDecisions([...decisions, { field, ...next }]);
    setValue(queue[alone + 1]?.value ?? '');
    setError('');
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!value.trim()) {
      setError('Enter a value, or mark the field blank or illegible.');
      return;
    }
    advance({ value: value.trim(), status: value.trim() === field?.value ? 'Confirmed' : 'Corrected' });
  }

  function undo() {
    moveFocus.current = true;
    setError('');
    if (!alone) {
      setQueue(null);
      setDecisions([]);
      return;
    }
    const previous = decisions[decisions.length - 1];
    setDecisions(decisions.slice(0, -1));
    setValue(previous.value || previous.field.value);
  }

  function reset() {
    moveFocus.current = true;
    setAside([]);
    setQueue(null);
    setDecisions([]);
    setError('');
  }

  const title = !queue ? 'Quick check' : field?.label ?? 'Review complete';
  const changed = Boolean(field) && value !== field?.value;
  return <section className="demo-review" aria-labelledby="demo-field-title">
    <header className="demo-review-head">
      <div>
        <p>Pantry intake, 1 form</p>
        <h2 id="demo-field-title" ref={heading} tabIndex={-1}>{title}</h2>
      </div>
      <div className="demo-status">
        <span role="status">{decisions.length} of {total} fields reviewed</span>
        <TallyMarks done={decisions.length} total={total} />
        <button className="control control-ghost" type="button" disabled={!queue} onClick={undo}>Undo</button>
      </div>
    </header>

    {!queue && <>
      <p className="demo-quick-help">Compare what was written with what Tally read. Tick any value that looks wrong.</p>
      <div role="group" aria-label="High-confidence values">
        <div className="quick-head" aria-hidden="true"><span>Field</span><span>Written</span><span>Tally read</span><span>Looks wrong</span></div>
        <div className="quick-grid">
          {demo.quick.map(item => <button key={item.id} type="button" className="quick-tile" aria-pressed={aside.includes(item.id)}
            aria-label={`${item.label}: ${show(item)}. Looks wrong, set aside`}
            onClick={() => setAside(aside.includes(item.id) ? aside.filter(id => id !== item.id) : [...aside, item.id])}>
            <span className="quick-label">{item.label}</span>
            <span className="quick-image"><Image src={item.image} width={item.width} height={item.height} loading="eager" alt="" /></span>
            <span className="quick-value">{show(item)}</span>
            <span className="quick-aside" aria-hidden="true"><span>Set aside</span></span>
          </button>)}
        </div>
      </div>
      <div className="quick-actions">
        <p className="field-help" role="status">{aside.length ? `${aside.length} ${aside.length === 1 ? 'value' : 'values'} set aside to check alone.` : 'Nothing set aside.'}</p>
        <button className="control control-primary large" type="button" onClick={confirmQuick}>Confirm {demo.quick.length - aside.length} values</button>
      </div>
    </>}

    {field && <form onSubmit={submit}>
      <div className="demo-pair">
        <div className="demo-source">
          <p className="demo-field-label">Source handwriting</p>
          <Image src={field.image} width={field.width} height={field.height} loading="eager" alt={`Handwritten ${field.label.toLowerCase()} on the sample form`} />
        </div>
        <div className="demo-read">
          <label className="demo-field-label" htmlFor="demo-value">Extracted value</label>
          <input id="demo-value" className={changed ? 'changed' : undefined} type="text" value={value} autoComplete="off" aria-describedby="demo-error"
            aria-invalid={Boolean(error)} onChange={event => { setValue(event.target.value); setError(''); }} />
          <p className="form-error" id="demo-error" role="alert">{error}</p>
        </div>
      </div>
      <div className="demo-actions">
        <button className="control control-primary large" type="submit">{value === field.value ? 'Confirm value' : 'Save correction'}</button>
        <button className="control control-outline large" type="button" onClick={() => advance({ value: '', status: 'Blank' })}>Mark blank</button>
        <button className="control control-outline large" type="button" onClick={() => advance({ value: '', status: 'Illegible' })}>Mark illegible</button>
      </div>
    </form>}

    {queue && !field && <>
      <table className="demo-table">
        <thead><tr><th scope="col">Field</th><th scope="col">Reviewed value</th><th scope="col">Decision</th></tr></thead>
        <tbody>{decisions.map(decision => <tr key={decision.field.id} className={decision.status === 'Confirmed' ? undefined : 'mine'}>
          <th scope="row">{decision.field.label}</th><td>{decision.value || '—'}</td><td>{decision.status}</td>
        </tr>)}</tbody>
      </table>
      <div className="demo-actions">
        <a className="control control-primary large" href="/#install">Install locally</a>
        <button className="control control-outline large" type="button" onClick={reset}>Restart demo</button>
      </div>
    </>}
  </section>;
}
