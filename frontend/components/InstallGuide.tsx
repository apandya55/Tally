'use client';

import { useState } from 'react';
import { APP_VERSION, DOWNLOAD_URL, LOCAL_SETUP_COMMANDS, LOCAL_WORKSPACE_URL, PILOT_CONTACT_URL, PILOT_EMAIL } from '../lib/site';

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
  const download = Boolean(DOWNLOAD_URL) && computer !== 'linux';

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
        {download && runs ? <div className="install-facts">
          <div>
            <p className="mono-label">You need:</p>
            {['Apple chip (M1 or newer)', 'macOS 13 or newer', 'Internet, first time only'].map(item => <p key={item} className="ruled">{item}</p>)}
          </div>
        </div> : runs ? <div className="install-facts">
          <div>
            <p className="mono-label">Install first:</p>
            {['Python 3.12+', 'Node.js 20.9+', 'Git'].map(item => <p key={item} className="ruled">{item}</p>)}
          </div>
          <div>
            <p className="mono-label">Names and free text read by:</p>
            <p className="ruled">{computer === 'mac' ? 'Apple Vision' : 'Tally’s own model'}</p>
            <p className="install-note">{computer === 'mac' ? 'Needs the Xcode command line tools.' : 'Check these closely: Tally misreads more of them without Apple Vision. Tesseract is an optional fallback.'}</p>
          </div>
        </div> : <div className="install-facts">
          <p>{DOWNLOAD_URL ? 'The Windows download has not been tested on a real PC yet. If it doesn’t start, email me and I’ll help.' : <>Native Windows support is unavailable in <code>v{APP_VERSION}</code>.</>} You can {DOWNLOAD_URL ? 'also ' : ''}run Tally through Docker Desktop or WSL2, or try the demo in your browser.</p>
          <a className="control control-outline" href="/demo">Use the browser demo</a>
          <a href="/help#setup">Docker setup notes</a>
        </div>}
      </div>

      <div className="install-main">
        {download && <div className="install-download">
          <h3>Download and double-click</h3>
          <p>Unzip the download and double-click <strong>Start Tally</strong>. {computer === 'windows' && 'You need 64-bit Windows 10 or 11. '}Your computer will warn you that it doesn’t recognize the app. READ ME FIRST, inside the download, shows how to allow it.</p>
          <a className="control control-primary small" href={DOWNLOAD_URL}>Download Tally</a>
        </div>}
        {runs && <details className="install-source" key={computer} open={!download}>
        <summary>{download ? 'Install from source instead (for developers)' : 'Install from source'}</summary>
        <div className="install-head">
          <h3>First time</h3>
          <button type="button" className="control control-outline small" onClick={copyCommands}>
            <span aria-live="polite">{copyStatus || 'Copy commands'}</span>
          </button>
        </div>
        <p className="install-commands-note">{download && 'You need Python 3.12+, Node.js 20.9+, Git and the Xcode command line tools. '}Open Terminal and paste these lines once. Everything stays on your computer.</p>
        <pre className="steps" aria-label="Setup commands">
          {steps.map(([label, lines]) => <span className="step" key={label}>
            <span className="mono-label step-label">{label}</span>
            <span className="step-lines">{lines.map(line => <span className="ruled cmd-line" key={line}>{line}</span>)}</span>
          </span>)}
        </pre>
        <div className="step">
          <p className="mono-label step-label">Open:</p>
          <p className="ruled"><a href={LOCAL_WORKSPACE_URL}>{LOCAL_WORKSPACE_URL}</a></p>
        </div>
        <h3 className="install-again">Every time after</h3>
        <div className="step">
          <p className="mono-label step-label">Start Tally:</p>
          <p className="ruled">./dev.sh</p>
        </div>
        <p className="install-more"><a href="/help#setup">Read the full setup notes</a></p>
        </details>}
        <div className="install-pilot">
          <h3>No IT team? Free 15-minute setup</h3>
          <p>Tally runs offline on your laptop with no account. For local nonprofits and community groups, I can install it with you on a short call and run one real stack of forms together.</p>
          <a className="control control-outline small" href={PILOT_CONTACT_URL}>Request a free 15-min setup</a>
          <p>Or write to <a href={`mailto:${PILOT_EMAIL}`}>{PILOT_EMAIL}</a>.</p>
        </div>
      </div>
    </div>
  </section>;
}
