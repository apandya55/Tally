'use client';

import { useState } from 'react';
import { APP_VERSION, LOCAL_SETUP_COMMANDS, LOCAL_WORKSPACE_URL } from '../lib/site';

const computers = [
  { id: 'mac', label: 'Mac' },
  { id: 'linux', label: 'Linux' },
  { id: 'windows', label: 'Windows' },
] as const;

type Computer = (typeof computers)[number]['id'];

const steps: [label: string, lines: string[]][] = [
  ['Download:', LOCAL_SETUP_COMMANDS.split('\n').slice(0, 2)],
  ['Build:', LOCAL_SETUP_COMMANDS.split('\n').slice(2, 5)],
  ['Start Tally:', LOCAL_SETUP_COMMANDS.split('\n').slice(5)],
];

/** Pick your computer and the setup lines below show up. */
export function InstallGuide() {
  const [computer, setComputer] = useState<Computer>('mac');
  const [copyStatus, setCopyStatus] = useState('');
  const runs = computer !== 'windows';

  async function copyCommands() {
    try {
      await navigator.clipboard.writeText(LOCAL_SETUP_COMMANDS);
      setCopyStatus('Copied');
    } catch {
      setCopyStatus('Select the lines to copy');
    }
  }

  return <section id="install" className="landing-section" aria-labelledby="install-title">
    <div className="install">
      <div className="install-aside">
        <h2 id="install-title">Install Tally</h2>
        <p className="phone-only install-phone-note">You’ll need a computer for this part. The <a href="/demo">browser demo</a> works on your phone.</p>
        <fieldset className="computers">
          <legend className="mono-label">Which computer?</legend>
          {computers.map(({ id, label }) => <label key={id} className="pick">
            <input type="radio" name="computer" value={id} checked={computer === id} onChange={() => { setComputer(id); setCopyStatus(''); }} />
            <span className={`cb${computer === id ? ' on' : ''}`} aria-hidden="true" />
            <span>{label}</span>
          </label>)}
        </fieldset>
        {runs ? <div className="install-facts">
          <div>
            <p className="mono-label">Install first:</p>
            {['Python 3.12+', 'Node.js 20.9+', 'Git'].map(item => <p key={item} className="ruled">{item}</p>)}
          </div>
          <div>
            <p className="mono-label">Names and free text read by:</p>
            <p className="ruled">{computer === 'mac' ? 'Apple Vision' : 'Tally’s own model'}</p>
            <p className="install-note">{computer === 'mac' ? 'Needs the Xcode command line tools.' : 'Expect to correct about half the word fields. Tesseract is an optional fallback.'}</p>
          </div>
        </div> : <div className="install-facts">
          <p>Native Windows support is unavailable in <code>v{APP_VERSION}</code>. The demo works in your browser.</p>
          <a className="control control-outline" href="/demo">Use the browser demo</a>
        </div>}
      </div>

      <div className="install-main">
        <div className="install-head">
          <h3>First time</h3>
          <button type="button" className="control control-outline small" onClick={copyCommands} disabled={!runs}>
            <span aria-live="polite">{copyStatus || 'Copy commands'}</span>
          </button>
        </div>
        <pre className="steps" aria-label="Setup commands">
          {steps.map(([label, lines]) => <span className="step" key={label}>
            <span className="mono-label step-label">{label}</span>
            <span className="step-lines">{lines.map(line => <span className="ruled cmd-line" key={line}>{runs ? line : ' '}</span>)}</span>
          </span>)}
        </pre>
        <div className="step">
          <p className="mono-label step-label">Open:</p>
          <p className="ruled">{runs ? <a href={LOCAL_WORKSPACE_URL}>{LOCAL_WORKSPACE_URL}</a> : ' '}</p>
        </div>
        <h3 className="install-again">Every time after</h3>
        <div className="step">
          <p className="mono-label step-label">Start Tally:</p>
          <p className="ruled">{runs ? './dev.sh' : ' '}</p>
        </div>
        <p className="install-more"><a href="/help#setup">Read the full setup notes</a></p>
      </div>
    </div>
  </section>;
}
