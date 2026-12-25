import Script from 'next/script';
import {
  ArrowLeft,
  ArrowRight,
  Download,
  FilePlus2,
  Files,
  Plus,
  Undo2,
  Upload,
} from 'lucide-react';
import { SiteHeader } from '../../components/SiteHeader';
import { Button } from '../../components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '../../components/ui/card';
import { Input } from '../../components/ui/input';
import { Label } from '../../components/ui/label';
import { pageMetadata } from '../../lib/site';

export const metadata = pageMetadata('/app', 'Workspace | Tally', 'Turn scans of handwritten forms into a spreadsheet on your own computer.');

const builtInLayouts = [
  ['pantry_intake', 'Pantry intake'],
  ['event_signin', 'Event sign-in'],
  ['survey_8q', '8-question survey'],
];

const reviewKeys: [keys: string[], does: string][] = [
  [['Enter'], 'Accept this answer and go to the next one to check'],
  [['Shift', 'Enter'], 'Accept the rest of this line'],
  [['↓'], 'Try the next suggestion. ↑ goes back'],
  [['Tab'], 'Go to the next box. Add Shift to go back'],
  [['Space'], 'Check or uncheck a checkbox'],
  [['Esc'], 'Put back what Tally read'],
  [['Alt', '1'], 'Pick a suggestion, 1 to 3'],
  [['Alt', 'Shift', 'I'], 'Can’t read it'],
  [['Alt', 'Shift', 'S'], 'Same on every sheet'],
  [['Alt', 'Shift', 'N'], 'Next answer to check'],
  [['Alt', 'Shift', 'U'], 'Undo'],
  [['Alt', 'Shift', 'P'], 'Previous sheet'],
];

export default function Page() {
  return (
    <>
      <SiteHeader />
      <main id="main" className="app-main" tabIndex={-1}>
        <p className="sr-only" id="view-announcement" role="status" aria-live="polite" />
        <section id="work-view" className="view" aria-labelledby="work-title">
          <header className="workspace-intro">
            <h1 id="work-title" className="display-title" tabIndex={-1}>Review handwritten forms</h1>
            <p className="lede">Add your scans, check what Tally read, and download a spreadsheet.</p>
          </header>
          <div className="setup-status">
            <p id="local-readiness" className="readiness" role="status">Checking local setup…</p>
            <a id="demo-link" href="/demo" hidden>Try the browser demo</a>
            <a id="setup-help" href="/help#setup" hidden>Local setup instructions</a>
            <Button id="retry-setup" type="button" variant="outline" hidden>Retry connection</Button>
          </div>
          <noscript><p className="form-error">Enable JavaScript to upload and review forms. Start Tally with ./dev.sh and open http://localhost:8000.</p></noscript>

          <div className="workspace-grid">
            <Card className="upload-panel" id="upload-panel">
              <CardHeader className="panel-head">
                <CardTitle id="upload-title" tabIndex={-1}>New batch</CardTitle>
                <p>Tally starts reading as soon as you add them, and works out which form each one is.</p>
              </CardHeader>
              <CardContent className="upload-content">
                <label className="dropzone" id="dropzone" htmlFor="file-input">
                  <Input id="file-input" name="files" type="file" accept="application/pdf,image/png,image/jpeg,image/webp,image/heic,image/heif,.heic,.heif" multiple disabled aria-labelledby="file-input-label" aria-describedby="file-input-help upload-error" />
                  <span className="upload-mark"><Upload aria-hidden="true" /></span>
                  <span><strong id="file-input-label" role="status">Choose scans or photos</strong><span id="file-input-help">or drop or paste them anywhere on this page</span></span>
                </label>
                <p className="form-error" id="upload-error" role="alert" />
                <div id="waiting-files" className="waiting-files" hidden>
                  <h3 id="waiting-message" tabIndex={-1}>Tally doesn’t know this form.</h3>
                  <p id="waiting-names" className="field-help" />
                  <div className="field-row">
                    <Label htmlFor="waiting-template">Which form is it?</Label>
                    <select id="waiting-template" />
                  </div>
                  <div className="waiting-actions">
                    <Button id="read-waiting" type="button"><span data-button-label>Read files</span></Button>
                    <Button id="waiting-add" type="button" variant="outline">Add a blank copy</Button>
                    <button id="waiting-clear" type="button" className="text-button">Clear</button>
                  </div>
                  <p className="field-help">Not in the list? Add a blank copy of the form once. Your scans stay here while you do.</p>
                </div>
                <p className="field-help upload-facts">PDF, JPG, PNG, WebP or HEIC, 15 MB max. Tally deletes the scans after review.</p>
                <details className="upload-options">
                  <summary>Choose the form or name the batch</summary>
                  <div className="upload-fields">
                    <div className="field-row">
                      <Label htmlFor="template">Form</Label>
                      <select id="template" name="template_id" defaultValue="auto">
                        <option value="auto">Work it out for me</option>
                        {builtInLayouts.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                      </select>
                    </div>
                    <div className="field-row">
                      <Label htmlFor="batch-name">Batch name</Label>
                      <Input id="batch-name" name="batch_name" type="text" maxLength={120} placeholder="e.g. November intake" autoComplete="off" />
                    </div>
                  </div>
                </details>
              </CardContent>
            </Card>

            <section className="batch-panel" aria-labelledby="batch-title">
              <div className="section-heading">
                <h2 id="batch-title" tabIndex={-1}>Batches</h2>
                <span id="batch-count" className="batch-count" />
              </div>
              <div id="batch-list" className="batch-list" aria-busy="true">
                <p className="empty-state">Loading batches…</p>
                <div className="empty-state batch-empty" id="empty-batches" hidden>
                  <span className="batch-empty-icon"><Files aria-hidden="true" /></span>
                  <div><strong>No batches yet</strong><p>Add scans, or try the sample forms below.</p></div>
                </div>
              </div>
              <p className="storage-note">Batches stay on this computer. <a href="/privacy">See retention and deletion limits</a>.</p>
            </section>
          </div>

          <section className="layout-panel" aria-labelledby="layouts-title">
            <div className="layout-panel-head">
              <div>
                <h2 id="layouts-title" tabIndex={-1}>Your layouts</h2>
                <p>Add a blank copy of any one-page form. Tally suggests the fields, and you check them once.</p>
              </div>
              <Button id="add-layout" type="button" variant="outline" disabled><FilePlus2 aria-hidden="true" /><span data-button-label>Add a layout</span></Button>
              <input id="layout-file" type="file" hidden accept="application/pdf,image/png,image/jpeg,image/webp,image/heic,image/heif,.heic,.heif,application/json,.json" />
            </div>
            <p className="form-error" id="layout-add-error" role="alert" />
            <ul id="layout-list" className="layout-list" aria-label="Your layouts" />
          </section>

          <details className="workspace-samples">
            <summary>Practice with sample forms</summary>
            <div id="sample-picker-list" className="sample-picker-list" role="radiogroup" aria-label="Sample batches">
              <p className="field-help" role="status">Loading sample forms…</p>
            </div>
            <Button id="use-sample" type="button" variant="outline" aria-describedby="sample-storage local-readiness">
              <span data-button-label>Run selected sample</span>
            </Button>
            <p className="sample-storage" id="sample-storage">Sample forms use made-up answers. Sample batches disappear when you stop Tally.</p>
          </details>
        </section>

        <section id="layout-view" className="view" aria-labelledby="layout-view-title" hidden>
          <Button id="layout-back" className="back-button" variant="ghost" type="button"><ArrowLeft aria-hidden="true" /><span>Workspace</span></Button>
          <header className="layout-intro">
            <h1 id="layout-view-title" className="display-title" tabIndex={-1}>Add a layout</h1>
            <p id="layout-view-help">Check that each box covers where people write, and add any that are missing.</p>
          </header>
          <div id="layout-warning" className="quality-banner" role="status" hidden />
          <div className="layout-editor">
            <div className="layout-sheet">
              <div className="layout-tools">
                <div className="layout-page-picker" id="layout-page-picker" hidden>
                  <Label htmlFor="layout-page">Page</Label>
                  <select id="layout-page" />
                </div>
                <div className="layout-tool-buttons">
                  <Button id="layout-undo" type="button" variant="ghost" disabled><Undo2 aria-hidden="true" />Undo</Button>
                  <Button id="layout-add-field" type="button" variant="outline"><Plus aria-hidden="true" />Add field</Button>
                </div>
              </div>
              <div id="layout-page-area" className="layout-page-area">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img id="layout-image" alt="Blank form" draggable={false} src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==" />
                <div id="layout-boxes" role="group" aria-label="Boxes on the form" aria-describedby="layout-keys" />
              </div>
              <p className="field-help" id="layout-keys">Drag on empty paper to draw a box. With a box focused, arrow keys move it, Shift and arrow keys resize it, and Delete removes it.</p>
            </div>
            <form id="layout-form" className="layout-settings" noValidate>
              <div className="field-row">
                <Label htmlFor="layout-name">Layout name</Label>
                <Input id="layout-name" type="text" maxLength={80} placeholder="e.g. Volunteer hours" autoComplete="off" aria-describedby="layout-error" />
              </div>
              <h2 id="layout-fields-title">Fields <span id="layout-field-count" className="batch-count" /></h2>
              <ol id="layout-fields" className="layout-fields" aria-labelledby="layout-fields-title" />
              <div className="layout-save">
                <label className="layout-quick">
                  <input id="layout-quick" type="checkbox" aria-describedby="layout-quick-help" />
                  <span>Only ask about answers Tally is unsure of</span>
                </label>
                <p className="field-help" id="layout-quick-help">Tally’s scores were measured on the built-in forms. Leave this off for the first few batches, so you accept every answer yourself.</p>
                <p className="form-error" id="layout-error" role="alert" />
                <Button id="layout-save" type="submit"><span data-button-label>Save layout</span></Button>
              </div>
            </form>
          </div>
        </section>

        <section id="review-view" className="view" aria-labelledby="review-title" hidden>
          <header id="review-bar" className="review-bar">
            <Button id="back-button" variant="ghost" type="button"><ArrowLeft aria-hidden="true" /><span>Workspace</span></Button>
            <h1 id="review-title" tabIndex={-1}>Review</h1>
            <div className="sheet-steps">
              <button id="previous-sheet" type="button" className="icon-button" aria-label="Previous sheet" aria-keyshortcuts="Alt+Shift+P" disabled><ArrowLeft aria-hidden="true" /></button>
              <span id="sheet-position" />
              <button id="next-sheet" type="button" className="icon-button" aria-label="Next sheet" disabled><ArrowRight aria-hidden="true" /></button>
            </div>
            <details id="sheet-menu" className="bar-menu">
              <summary><span id="review-tally" className="marks" aria-hidden="true" /><span id="sheet-count" /></summary>
              <div className="menu-panel">
                <ol id="sheet-list" className="sheet-list" aria-label="Sheets in this batch" />
                <div className="menu-foot">
                  <p>Your scans: <span id="retention-label">Delete after review</span></p>
                  <button id="delete-sheet" type="button" className="text-button batch-delete" hidden>Delete this sheet</button>
                </div>
              </div>
            </details>
          </header>
          <nav id="stack-nav" className="stack-nav" aria-label="Forms in this stack" hidden />
          <div id="review-notices" className="review-notices" role="status" />
          <div id="sheet-stage" className="sheet-stage" />

          <section id="export-section" className="export-section" aria-labelledby="export-title" hidden>
            <div className="export-actions" role="group" aria-label="Download">
              <Button id="export-xlsx" type="button" disabled aria-describedby="export-status"><Download aria-hidden="true" />Download Excel</Button>
              <Button variant="outline" id="export-csv" type="button" disabled aria-describedby="export-status">Download CSV</Button>
              <Button variant="outline" id="copy-rows" type="button" disabled aria-describedby="export-status">Copy rows</Button>
              <Button variant="outline" id="next-batch" type="button" hidden><span data-button-label>Check the next form</span></Button>
            </div>
            <p id="export-status" role="status" />
            <button id="more-scans" type="button" className="text-button">Read more scans</button>
            <div className="batch-summary">
              <p id="batch-summary" />
              <button id="copy-summary" type="button" className="text-button" aria-describedby="summary-help">Copy summary</button>
            </div>
            <p className="field-help" id="summary-help">The summary has counts and time only, never names or answers.</p>
            <fieldset className="export-options">
              <legend>What goes in the file</legend>
              <label className="export-clean" id="export-people-option" hidden>
                <input id="export-people" type="checkbox" defaultChecked />
                <span>One line per person, without the empty lines</span>
              </label>
              <label className="export-clean" id="export-names-option" hidden>
                <input id="export-names" type="checkbox" />
                <span>Separate First Name and Last Name columns, for volunteer or donor software</span>
              </label>
              <label className="export-clean">
                <input id="export-details" type="checkbox" />
                <span>Sheet number and how each answer was checked</span>
              </label>
            </fieldset>
          </section>

          <footer id="review-foot" className="review-foot" hidden>
            <p id="sheet-status" className="sheet-status" />
            <p className="foot-keys"><kbd>Enter</kbd> accept <kbd>Shift Enter</kbd> accept line <kbd>↓</kbd> next suggestion</p>
            <details id="key-help" className="bar-menu key-help">
              <summary>All keys</summary>
              <div className="menu-panel">
                <dl>
                  {reviewKeys.map(([keys, does]) => <div key={does}>
                    <dt>{keys.map(key => <kbd key={key}>{key}</kbd>)}</dt><dd>{does}</dd>
                  </div>)}
                </dl>
                <p>On a Mac, Alt is the Option key.</p>
              </div>
            </details>
            <Button id="undo-decision" aria-keyshortcuts="Alt+Shift+U" variant="ghost" type="button" disabled>Undo</Button>
            <Button id="save-sheet" type="button" disabled aria-describedby="sheet-status"><span data-button-label>Save sheet</span></Button>
          </footer>
        </section>

      </main>

      <div id="toast" className="toast" role="status" />
      <dialog id="confirm-dialog" className="confirm-dialog" aria-labelledby="confirm-title" aria-describedby="confirm-message">
        <form method="dialog">
          <h2 id="confirm-title">Delete this batch?</h2>
          <p id="confirm-message">This removes the batch’s fields, review history, and retained images from Tally. Downloaded exports must be deleted separately.</p>
          <div className="dialog-actions"><Button variant="outline" value="cancel" autoFocus>Cancel</Button><Button variant="destructive" id="confirm-delete" value="confirm">Delete batch</Button></div>
        </form>
      </dialog>
      <dialog id="access-token-dialog" className="confirm-dialog" aria-labelledby="access-token-title" aria-describedby="access-token-help">
        <form method="dialog" id="access-token-form">
          <h2 id="access-token-title">Enter the workspace access token</h2>
          <p id="access-token-help">Enter the token set for this workspace. Tally remembers it until the browser session ends.</p>
          <div className="dialog-field"><Label htmlFor="access-token-input">Access token</Label><Input id="access-token-input" type="password" autoComplete="off" spellCheck={false} /></div>
          <p className="form-error" id="access-token-error" role="alert" />
          <div className="dialog-actions"><Button variant="outline" value="cancel">Cancel</Button><Button value="save">Save token</Button></div>
        </form>
      </dialog>

      <Script src="/app.js" strategy="afterInteractive" />
    </>
  );
}
