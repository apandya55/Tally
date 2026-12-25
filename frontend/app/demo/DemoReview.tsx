'use client';

import Image from 'next/image';
import { useEffect, useRef, useState, type KeyboardEvent } from 'react';
import demo from '../../lib/demo.json';
import { TallyMarks } from '../../components/TallyMarks';

// tools/make_demo.py recorded this. These are the app's real guesses, mistakes too.
type Field = (typeof demo.fields)[number];
type Answer = { value: string; done: boolean };

const recorded = (): Record<string, Answer> =>
  Object.fromEntries(demo.fields.map(field => [field.id, { value: field.value, done: field.sure }]));
const words = (field: Field, value: string) =>
  field.kind === 'checkbox' ? (value === 'checked' ? 'Checked' : 'Not checked') : value;

export function DemoReview() {
  const [answers, setAnswers] = useState(recorded);
  const [history, setHistory] = useState<{ id: string; before: Answer }[]>([]);
  const [open, setOpen] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const boxes = useRef(new Map<string, HTMLInputElement | HTMLButtonElement>());
  const save = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const restoreFocus = useRef(false);

  const left = demo.fields.filter(field => !answers[field.id].done);
  const changed = demo.fields.filter(field => answers[field.id].value !== field.value).length;

  useEffect(() => {
    if (!restoreFocus.current) return;
    restoreFocus.current = false;
    heading.current?.focus();
  }, [saved]);

  function change(field: Field, next: Answer) {
    setHistory([...history, { id: field.id, before: answers[field.id] }]);
    setAnswers({ ...answers, [field.id]: next });
  }

  function goToUnsure(from?: Field) {
    const start = from ? demo.fields.indexOf(from) + 1 : 0;
    const order = [...demo.fields.slice(start), ...demo.fields.slice(0, start)];
    const next = order.find(field => field !== from && !answers[field.id].done);
    if (next) boxes.current.get(next.id)?.focus();
    else window.requestAnimationFrame(() => save.current?.focus());
  }

  function accept(field: Field, value = answers[field.id].value) {
    if (!answers[field.id].done || value !== answers[field.id].value) change(field, { value, done: true });
    goToUnsure(field);
  }

  function onKey(event: KeyboardEvent, field: Field) {
    const digit = event.altKey && !event.shiftKey ? event.code.match(/^Digit([1-3])$/)?.[1] : null;
    if (event.key === 'Enter') {
      event.preventDefault();
      if (!event.repeat) accept(field);
    } else if (event.key === 'Escape') {
      event.preventDefault();
      change(field, { value: field.value, done: field.sure });
    } else if (digit && field.options[Number(digit) - 1]) {
      event.preventDefault();
      accept(field, field.options[Number(digit) - 1]);
    }
  }

  function undo() {
    const last = history[history.length - 1];
    if (!last) return;
    setHistory(history.slice(0, -1));
    setAnswers({ ...answers, [last.id]: last.before });
    boxes.current.get(last.id)?.focus();
  }

  function finish() {
    if (left.length) { boxes.current.get(left[0].id)?.focus(); return; }
    restoreFocus.current = true;
    setSaved(true);
  }

  function restart() {
    restoreFocus.current = true;
    setAnswers(recorded());
    setHistory([]);
    setSaved(false);
  }

  const total = demo.fields.length;
  const progress = saved ? `${total} answers saved, ${changed} corrected` : left.length ? `${left.length} to check` : 'Ready to save';
  return <section className="demo-review" aria-labelledby="demo-title">
    <header className="demo-review-head">
      <div>
        <p>Pantry intake, sheet 1 of 1</p>
        <h2 id="demo-title" ref={heading} tabIndex={-1}>{saved ? 'Sheet saved' : 'Check this sheet'}</h2>
      </div>
      <div className="demo-status">
        <span role="status">{progress}</span>
        <TallyMarks done={total - left.length} total={total} />
      </div>
    </header>

    {!saved && <>
      <p className="demo-help">What Tally read is under the handwriting. A <span className="demo-mark">?</span> means it isn’t sure. Press <kbd>Enter</kbd> to accept an answer, or type over it.</p>
      <div className="demo-sheet">
        {demo.fields.map(field => {
          const answer = answers[field.id];
          const unsure = !answer.done;
          const state = `${unsure ? ' unsure' : ''}${answer.value !== field.value ? ' changed' : ''}`;
          return <div key={field.id} className={`demo-cell${state}`} onFocus={() => setOpen(field.id)}
            onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) setOpen(null); }}>
            <label htmlFor={`demo-${field.id}`}>{field.label}</label>
            <span className="demo-ink"><Image src={field.image} width={field.width} height={field.height} loading="eager" alt="" /></span>
            {field.kind === 'checkbox'
              ? <button id={`demo-${field.id}`} type="button" role="checkbox" className="demo-box" aria-checked={answer.value === 'checked'}
                  ref={node => { if (node) boxes.current.set(field.id, node); }} onKeyDown={event => onKey(event, field)}
                  onClick={() => change(field, { value: answer.value === 'checked' ? 'unchecked' : 'checked', done: true })}>
                  <span className={`cb${answer.value === 'checked' ? ' on' : ''}`} />{words(field, answer.value)}
                </button>
              : <input id={`demo-${field.id}`} type="text" className="demo-box" value={answer.value} autoComplete="off" spellCheck={false}
                  aria-describedby={unsure ? `demo-${field.id}-note` : undefined} ref={node => { if (node) boxes.current.set(field.id, node); }}
                  onFocus={event => event.currentTarget.select()} onKeyDown={event => onKey(event, field)}
                  onChange={event => change(field, { value: event.target.value, done: event.target.value !== field.value })} />}
            {unsure && <span className="sr-only" id={`demo-${field.id}-note`}>Not sure.</span>}
            {open === field.id && unsure && <div className="demo-choices" role="group" aria-label={`Choices for ${field.label}`}>
              <button type="button" tabIndex={-1} onClick={() => accept(field)}>That’s right</button>
              {field.options.map(option => <button type="button" tabIndex={-1} className="demo-reading" key={option} onClick={() => accept(field, option)}>{option}</button>)}
            </div>}
          </div>;
        })}
      </div>
      <div className="demo-foot">
        <button className="control control-ghost" type="button" disabled={!history.length} onClick={undo}>Undo</button>
        <button className={`control large ${left.length ? 'control-outline' : 'control-primary'}`} type="button" ref={save} onClick={finish}>
          {left.length ? `Check ${left.length} more` : 'Save sheet'}
        </button>
      </div>
    </>}

    {saved && <>
      <table className="demo-table">
        <thead><tr><th scope="col">Field</th><th scope="col">Answer</th><th scope="col">Result</th></tr></thead>
        <tbody>{demo.fields.map(field => {
          const { value } = answers[field.id];
          const mine = value !== field.value;
          return <tr key={field.id} className={mine ? 'mine' : undefined}>
            <th scope="row">{field.label}</th><td>{words(field, value) || '—'}</td><td>{mine ? 'Corrected' : field.sure ? 'Approved with the sheet' : 'Accepted'}</td>
          </tr>;
        })}</tbody>
      </table>
      <div className="demo-actions">
        <a className="control control-primary large" href="/#install">Install locally</a>
        <button className="control control-outline large" type="button" onClick={restart}>Restart demo</button>
      </div>
    </>}
  </section>;
}
