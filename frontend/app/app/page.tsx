import Script from 'next/script';
import {
  ArrowLeft,
  ArrowRight,
  Download,
  FilePlus2,
  Files,
  Plus,
  RotateCcw,
  Undo2,
  Upload,
} from 'lucide-react';
import { SiteHeader } from '../../components/SiteHeader';
import { Button } from '../../components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '../../components/ui/card';
import { Input } from '../../components/ui/input';
import { Label } from '../../components/ui/label';
import { pageMetadata } from '../../lib/site';

export const metadata = pageMetadata('/app', 'Workspace | Tally', 'Review handwritten forms locally, confirm every field, and export CSV or Excel.');

const builtInLayouts = [
  ['pantry_intake', 'Pantry intake'],
  ['event_signin', 'Event sign-in'],
  ['survey_8q', '8-question survey'],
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
            <p className="lede">Upload scans, check the answers, and download a spreadsheet.</p>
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
                <p>Choose scans of the same form. If yours isn’t in the list, <button className="inline-action" id="add-layout-inline" type="button">add your form</button> first.</p>
              </CardHeader>
              <CardContent className="upload-content">
                <form id="upload-form">
                  <label className="dropzone" id="dropzone" htmlFor="file-input">
                    <Input id="file-input" name="files" type="file" accept="application/pdf,image/png,image/jpeg,image/webp,image/heic,image/heif,.heic,.heif" multiple aria-labelledby="file-input-label" aria-describedby="file-input-help upload-error" />
                    <span className="upload-mark"><Upload aria-hidden="true" /></span>
                    <span><strong id="file-input-label">Choose scans or photos</strong><span id="file-input-help">PDF, JPG, PNG, WebP or HEIC, 15 MB max</span></span>
                  </label>
                  <div id="file-list" className="file-list" aria-live="polite" />
                  <div className="upload-fields">
                    <div className="field-row">
                      <Label htmlFor="template">Form layout</Label>
                      <select id="template" name="template_id" defaultValue="pantry_intake">
                        {builtInLayouts.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                      </select>
                    </div>
                    <div className="field-row">
                      <Label htmlFor="batch-name">Batch name <span className="optional">(optional)</span></Label>
                      <Input id="batch-name" name="batch_name" type="text" maxLength={120} placeholder="e.g. November intake" autoComplete="off" />
                    </div>
                  </div>
                  <p className="field-help upload-retention">Tally deletes source scans after review.</p>
                  <Button id="start-button" type="submit" disabled><span>Read these forms</span></Button>
                  <p className="form-error" id="upload-error" role="alert" />
                </form>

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
                  <div><strong>No batches yet</strong><p>Upload scans or try the sample forms below.</p></div>
                </div>
              </div>
              <p className="storage-note">Batches stay on this computer. <a href="/privacy">See retention and deletion limits</a>.</p>
            </section>
          </div>

          <section className="layout-panel" aria-labelledby="layouts-title">
            <div className="layout-panel-head">
              <div>
                <h2 id="layouts-title" tabIndex={-1}>Your layouts</h2>
                <p>Upload a blank copy of any one-page form. Tally suggests the fields, and you check them once.</p>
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
                  <span>Use the quick check</span>
                </label>
                <p className="field-help" id="layout-quick-help">Its scores were measured on the built-in layouts. Review a few batches one field at a time first.</p>
                <p className="form-error" id="layout-error" role="alert" />
                <Button id="layout-save" type="submit"><span data-button-label>Save layout</span></Button>
              </div>
            </form>
          </div>
        </section>

        <section id="review-view" className="view" aria-labelledby="review-title" hidden>
          <div className="review-top">
            <Button id="back-button" className="back-button" variant="ghost" type="button"><ArrowLeft aria-hidden="true" /><span>Workspace</span></Button>
            <div className="review-batch-meta">
              <p id="review-batch-caption" className="context-label">Batch review</p>
              <h1 id="review-title" className="display-title" tabIndex={-1}>No active batch</h1>
            </div>
            <div className="review-progress">
              <span id="review-progress-value">0 of 0 fields reviewed</span>
              <div id="review-tally" className="marks" aria-hidden="true" />
              <progress id="review-progress-bar" aria-label="Fields reviewed" value={0} max={1} />
            </div>
          </div>
          <div id="quality-banner" className="quality-banner" role="status" hidden />
          <div id="failed-forms" aria-live="polite" />

          <div className="review-layout">
            <aside className="review-aside" aria-label="Batch controls">
              <details className="queue-details" id="queue-details" open>
                <summary className="queue-heading"><span id="queue-label">Fields to check</span><span className="queue-remaining"><span id="queue-count">0</span> left</span></summary>
                <div id="field-queue" className="field-queue" role="group" aria-label="Review fields" />
              </details>
              <p className="retention-note"><span>Your scans</span><strong id="retention-label">Delete after review</strong></p>
            </aside>
            <section className="review-main" aria-label="Field review">
              <div id="focused-card" className="focused-card"><h2 tabIndex={-1}>No active batch</h2><p>Open a batch from the workspace to begin reviewing.</p></div>
              <div className="review-footer">
                <Button id="undo-decision" aria-keyshortcuts="Alt+Shift+U" variant="outline" type="button" hidden disabled><RotateCcw aria-hidden="true" />Undo last decision</Button>
                <Button id="resume-quick" variant="outline" type="button" hidden>Back to quick check</Button>
                <Button id="next-field" aria-keyshortcuts="Alt+Shift+N" variant="ghost" type="button" hidden>Next pending field <ArrowRight aria-hidden="true" /></Button>
              </div>

              <section className="export-section" aria-labelledby="export-title">
                <div>
                  <h2 id="export-title" tabIndex={-1}>Download your spreadsheet</h2>
                  <p id="export-status" role="status">Finish reviewing fields to enable downloads.</p>
                  <label className="export-clean" id="export-people-option" hidden>
                    <input id="export-people" type="checkbox" defaultChecked />
                    <span>One line per person (skips empty lines on the sheet)</span>
                  </label>
                  <label className="export-clean" id="export-names-option" hidden>
                    <input id="export-names" type="checkbox" />
                    <span>Add First Name and Last Name columns (for volunteer or donor software)</span>
                  </label>
                  <label className="export-clean">
                    <input id="export-details" type="checkbox" />
                    <span>Add review details (form number and how each answer was checked)</span>
                  </label>
                </div>
                <div className="review-actions" role="group" aria-label="Export batch">
                  <Button variant="outline" id="export-csv" type="button" disabled aria-describedby="export-status"><Download aria-hidden="true" />Export CSV</Button>
                  <Button variant="outline" id="export-xlsx" type="button" disabled aria-describedby="export-status"><Download aria-hidden="true" />Export Excel</Button>
                </div>
              </section>
            </section>
          </div>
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
