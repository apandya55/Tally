const TOKEN_KEY = 'tally-access-token';
const pageParams = new URLSearchParams(window.location.search);
const initialBatchId = pageParams.get('batch_id');
const dateFormat = new Intl.DateTimeFormat(undefined, {dateStyle: 'medium', timeStyle: 'short'});
const numberFormat = new Intl.NumberFormat();
const pluralRules = new Intl.PluralRules();
const layoutTitles = new Map([
  ['pantry_intake', 'Pantry intake'],
  ['event_signin', 'Event sign-in'],
  ['survey_8q', '8-question survey'],
]);
const state = {
  view: 'work',
  files: [],
  batch: null,       // the batch on the review screen, without its answers
  reviewing: false,  // a sheet is on screen, so the timer runs
  uploading: false,
  batchListTimer: null,
  sampling: false,
  exportBlocked: true,
  exportMessage: '',
  accessTokenRequired: false,
  workspaceScroll: 0,
  returnToBatch: null,
  openingBatch: 0,
  samples: [],
  selectedSampleId: null,
  backendReady: false,
  layouts: [],
};

const $ = selector => document.querySelector(selector);
const $$ = selector => [...document.querySelectorAll(selector)];
let toastTimer;
const toast = message => {
  const node = $('#toast');
  if (!node) return;
  node.textContent = message;
  node.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => node.classList.remove('show'), 3600);
};

function storageGet(storage, key) {
  try { return storage.getItem(key); } catch { return null; }
}
function storageSet(storage, key, value) {
  try { storage.setItem(key, value); } catch { /* Review still works without browser persistence. */ }
}
function storageRemove(storage, key) {
  try { storage.removeItem(key); } catch { /* Nothing to remove. */ }
}

async function localFetch(path, options = {}, timeout = 120000) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);
  try {
    const response = await fetch(path, {...options, signal: controller.signal});
    // Read the body under the same timeout, including stalled downloads.
    const body = await response.blob();
    return new Response(body, {status: response.status, statusText: response.statusText, headers: response.headers});
  } catch (error) {
    throw new Error(error.name === 'AbortError'
      ? 'The local app did not respond in time. Check that ./dev.sh is running, then retry. Check Batches before uploading again.'
      : 'Tally could not reach the local app. Start ./dev.sh and open http://localhost:8000, then retry.');
  } finally {
    clearTimeout(timer);
  }
}

function getAccessToken() {
  return (storageGet(sessionStorage, TOKEN_KEY) || '').trim();
}

function withAuthHeaders(input) {
  const headers = new Headers(input || {});
  const token = getAccessToken();
  if (token) headers.set('X-Tally-Access-Token', token);
  return headers;
}

function openAccessTokenDialog() {
  const dialog = $('#access-token-dialog');
  if (!dialog || dialog.open) return;
  $('#access-token-input').value = getAccessToken();
  $('#access-token-error').textContent = '';
  dialog.showModal();
  window.requestAnimationFrame(() => $('#access-token-input')?.focus());
}

async function api(path, options = {}) {
  const response = await localFetch(path, {...options, headers: withAuthHeaders(options.headers)}, path === '/api/health' ? 8000 : 120000);
  const contentType = response.headers.get('content-type') || '';
  if (path === '/api/health' && (response.status === 404 || !contentType.includes('application/json'))) {
    const error = new Error('This hosted preview has no local Python backend. Start ./dev.sh and open http://localhost:8000/app.');
    error.isStaticPreview = true;
    throw error;
  }
  if (!response.ok) {
    let message = 'Tally could not complete the request. Try again.';
    try { message = (await response.json()).detail || message; } catch {}
    if (response.status === 401) {
      state.accessTokenRequired = true;
      $('#access-token-button')?.removeAttribute('hidden');
      openAccessTokenDialog();
      message = 'This workspace needs its access token';
    }
    const error = new Error(typeof message === 'string' ? message : 'Check the form settings and try again.');
    error.status = response.status;
    throw error;
  }
  try { return await response.json(); }
  catch { throw new Error('This preview has no local backend. Start ./dev.sh and open http://localhost:8000.'); }
}

function countLabel(count, one, many = `${one}s`) {
  return `${numberFormat.format(count)} ${pluralRules.select(count) === 'one' ? one : many}`;
}

function layoutTitle(id) {
  return layoutTitles.get(id) || state.layouts.find(layout => layout.id === id)?.title || id.replaceAll('_', ' ');
}

async function loadLayouts(selected) {
  const layouts = await api('/api/templates');
  state.layouts = layouts;
  const select = $('#template');
  const current = selected || select.value;
  const option = layout => Object.assign(document.createElement('option'), {value: layout.id, textContent: layoutTitle(layout.id)});
  const own = layouts.filter(layout => layout.custom);
  const builtIn = layouts.filter(layout => !layout.custom);
  if (own.length) {
    const group = (label, items) => {
      const node = Object.assign(document.createElement('optgroup'), {label});
      node.append(...items.map(option));
      return node;
    };
    select.replaceChildren(group('Your layouts', own), group('Built-in layouts', builtIn));
  } else {
    select.replaceChildren(...builtIn.map(option));
  }
  select.prepend(Object.assign(document.createElement('option'), {value: 'auto', textContent: 'Work it out for me'}));
  select.value = layouts.some(layout => layout.id === current) ? current : 'auto';
  document.dispatchEvent(new CustomEvent('tally:layouts'));
}

function humanRetention(value) {
  return ({
    delete_after_review: 'Delete after review',
    no_retention: 'Memory only during review',
    keep_until_deleted: 'Keep until I delete',
  }[value] || value || 'Delete after review');
}

function showView(name) {
  const changed = state.view !== name;
  state.view = name;
  $$('.view').forEach(view => { view.hidden = view.id !== `${name}-view`; });
  if (changed) {
    const heading = $(`#${name}-view h1`);
    const label = {work: 'Workspace', review: 'Review', layout: 'Layout'}[name];
    document.title = `Tally | ${label}`;
    $('#view-announcement').textContent = `View: ${label}`;
    heading?.focus({preventScroll: true});
    window.scrollTo(0, 0);
  }
  if (name === 'work') loadBatches().then(() => {
    if (state.view !== 'work') return;
    const link = state.returnToBatch && $(`[data-open-batch="${CSS.escape(state.returnToBatch)}"]`);
    if (link) link.focus({preventScroll: true});
    window.scrollTo(0, state.workspaceScroll);
  });
}

function goToWorkspaceView(name) {
  if (state.view === 'review') review.close();
  state.openingBatch += 1;
  state.returnToBatch = state.batch?.id || null;
  history.replaceState(null, '', '/app');
  showView(name);
}

function syncActionStates() {
  const busy = state.sampling || state.uploading;
  $('#use-sample').disabled = busy || !state.samples.length;
  $('#file-input').disabled = busy || !state.backendReady;
  $('#dropzone').classList.toggle('busy', busy);
  $('#dropzone').classList.toggle('off', !state.backendReady);
  $('#read-waiting').disabled = busy || !state.backendReady;
}

// Scans Tally could not place stay here until someone says which form they are.
function renderWaitingFiles(message = '', unknown = false) {
  const box = $('#waiting-files');
  box.hidden = !state.files.length;
  if (message) {
    $('#waiting-message').textContent = message;
    box.dataset.unknown = String(unknown);
  }
  if (!state.files.length) return;
  const own = $('#template').value;
  const select = $('#waiting-template');
  select.replaceChildren(...[...$('#template').children].map(child => child.cloneNode(true)));
  if (box.dataset.unknown === 'true') select.querySelector('option[value="auto"]').remove();
  select.value = [...select.options].some(option => option.value === own) ? own : select.options[0].value;
  const names = state.files.map(file => file.name);
  $('#waiting-names').textContent = names.length > 3 ? `${names.slice(0, 3).join(', ')} and ${names.length - 3} more` : names.join(', ');
  $('#read-waiting [data-button-label]').textContent = `Read ${countLabel(names.length, 'file')}`;
}

function setSampleButtonLabel(button, label) {
  const text = button?.querySelector('[data-button-label]');
  if (text) text.textContent = label;
  else if (button) button.textContent = label;
}

async function loadHealth() {
  const readiness = $('#local-readiness');
  const retry = $('#retry-setup');
  const setup = $('#setup-help');
  const demo = $('#demo-link');
  retry.hidden = true;
  setup.hidden = true;
  if (demo) demo.hidden = true;
  readiness.textContent = 'Checking local setup…';
  try {
    const health = await api('/api/health');
    state.backendReady = true;
    state.readsHeic = Boolean(health.reads_heic);
    syncActionStates();
    state.accessTokenRequired = Boolean(health.access_token_required);
    $('#access-token-button').hidden = !state.accessTokenRequired;
    const messages = [];
    if (!health.storage_writable) messages.push('Tally cannot save uploads to the data folder. Check folder permissions. You can still try the temporary sample.');
    if (Array.isArray(health.missing_dependencies) && health.missing_dependencies.length) {
      messages.push(`Missing local packages: ${health.missing_dependencies.join(', ')}. Re-run ./dev.sh to reinstall them.`);
    }
    if (!health.handwriting_model && health.ocr_available) {
      messages.push('The bundled handwriting model is missing, so Tally is using fallback OCR only.');
    }
    // Without Vision, extraction still works but suggestions are rarely right.
    if (health.ocr_available && !health.apple_vision) messages.push('Numbers are read on this computer. Expect to retype names and free text.');
    if (!health.ocr_available) messages.push('No local handwriting reader is ready. Re-run ./dev.sh or install Tesseract; you can still type values during review.');
    if (state.accessTokenRequired) messages.push('This installation requires its configured access token. Use Set access token in the header.');
    readiness.textContent = messages.join(' ') || 'Ready. Form processing stays on this computer.';
    readiness.classList.toggle('warning', !health.storage_writable || !health.ocr_available || Boolean(health.missing_dependencies?.length));
    if (state.accessTokenRequired && !getAccessToken()) openAccessTokenDialog();
    return true;
  } catch (error) {
    state.backendReady = false;
    syncActionStates();
    if (error.isStaticPreview) {
      readiness.textContent = error.message;
      readiness.classList.remove('warning');
      if (demo) demo.hidden = false;
    } else {
      readiness.textContent = `The workspace needs the local Python service. ${error.message}`;
      readiness.classList.add('warning');
    }
    setup.hidden = false;
    retry.hidden = false;
    return false;
  }
}

async function useSampleForm() {
  if (state.sampling || state.uploading) return;
  const selected = state.samples.find(sample => sample.id === state.selectedSampleId) || state.samples[0];
  if (!selected) {
    $('#local-readiness').textContent = 'No sample batches are available. Check the local app and retry.';
    $('#local-readiness').classList.add('warning');
    return;
  }
  state.sampling = true;
  syncActionStates();
  setSampleButtonLabel($('#use-sample'), 'Loading sample…');
  try {
    const files = await Promise.all(selected.pages.map(async page => {
      const response = await localFetch(page.download_url, {cache: 'no-store'}, 15000);
      if (!response.ok) throw new Error('Tally could not load the fabricated sample. Reload the workspace and try again.');
      const blob = await response.blob();
      return new File([blob], page.name, {type: blob.type || 'image/png'});
    }));
    await submitBatch({files, template: selected.template_id, name: selected.title, retention: 'no_retention', sample: true});
  } catch (error) {
    $('#local-readiness').textContent = error.message;
    $('#local-readiness').classList.add('warning');
  } finally {
    state.sampling = false;
    setSampleButtonLabel($('#use-sample'), 'Run selected sample');
    syncActionStates();
  }
}

function renderSamplePicker() {
  const list = $('#sample-picker-list');
  if (!list) return;
  list.replaceChildren();
  state.samples.forEach((sample, index) => {
    const label = document.createElement('label');
    label.className = 'sample-option';
    const input = document.createElement('input');
    input.type = 'radio';
    input.name = 'sample-batch';
    input.value = sample.id;
    input.checked = sample.id === state.selectedSampleId || (!state.selectedSampleId && index === 0);
    input.addEventListener('change', () => {
      state.selectedSampleId = input.value;
      setSampleButtonLabel($('#use-sample'), 'Run selected sample');
    });
    const copy = document.createElement('span');
    copy.className = 'sample-option-copy';
    const title = document.createElement('strong');
    title.textContent = sample.title;
    const story = document.createElement('span');
    story.textContent = `${sample.story} ${countLabel(sample.total_forms, 'form')}.`;
    copy.append(title, story);
    label.append(input, copy);
    list.append(label);
  });
  state.selectedSampleId ||= state.samples[0]?.id || null;
}

async function loadSamples() {
  const list = $('#sample-picker-list');
  if (!list) return;
  try {
    const response = await api('/api/samples');
    state.samples = Array.isArray(response) ? response : response.batches || [];
    renderSamplePicker();
  } catch (error) {
    list.replaceChildren();
    const message = document.createElement('p');
    message.className = 'field-help warning';
    message.textContent = error.message;
    list.append(message);
  } finally {
    syncActionStates();
  }
}

const emptyBatches = $('#empty-batches');

async function loadBatches() {
  clearTimeout(state.batchListTimer);
  const list = $('#batch-list');
  try {
    const batches = await api('/api/batches');
    $('#batch-count').textContent = countLabel(batches.length, 'batch', 'batches');
    if (!batches.length) {
      emptyBatches.hidden = false;
      list.replaceChildren(emptyBatches);
      const samplesDetails = $('.workspace-samples');
      if (samplesDetails && state.samples.length) samplesDetails.open = true;
      return;
    }
    list.replaceChildren(...batches.map(batch => {
      const layout = layoutTitle(batch.template_id);
      const label = batch.name || layout;
      const busy = batch.status === 'processing';
      const retention = batch.retention === 'no_retention' ? 'Memory only' : humanRetention(batch.retention);
      const article = document.createElement('article');
      article.className = 'batch-item';
      const details = document.createElement('div');
      const name = document.createElement('p');
      name.className = 'batch-name';
      const link = document.createElement('a');
      link.href = `?batch_id=${encodeURIComponent(batch.id)}`;
      link.dataset.openBatch = batch.id;
      link.textContent = label;
      name.append(link);
      const meta = document.createElement('div');
      meta.className = 'batch-meta';
      const metaText = document.createElement('span');
      metaText.textContent = `${countLabel(batch.total_forms, 'form')} · ${layout} · ${retention}`;
      const time = document.createElement('time');
      time.dateTime = String(batch.created_at || '');
      const parsed = new Date(batch.created_at);
      time.textContent = Number.isNaN(parsed.getTime()) ? 'Unknown date' : dateFormat.format(parsed);
      meta.append(metaText, time);
      details.append(name, meta);
      article.append(details);
      const checked = batch.checked_forms || 0;
      const status = document.createElement('span');
      status.className = 'batch-state';
      status.textContent = busy ? `Reading ${batch.processed_forms || 0}/${batch.total_forms}`
        : checked < batch.total_forms ? `${batch.total_forms - checked} to check` : 'All checked';
      status.classList.toggle('done', !busy && checked >= batch.total_forms);
      article.append(status);
      const deleteButton = document.createElement('button');
      deleteButton.className = 'batch-delete';
      deleteButton.dataset.delete = batch.id;
      deleteButton.type = 'button';
      deleteButton.setAttribute('aria-label', `Delete batch: ${label}`);
      deleteButton.textContent = 'Delete batch';
      article.append(deleteButton);
      return article;
    }));
    if (batches.some(batch => batch.status === 'processing') && state.view === 'work') {
      state.batchListTimer = window.setTimeout(loadBatches, 1200);
    }
  } catch (error) {
    $('#batch-count').textContent = '';
    const message = document.createElement('p');
    message.className = 'empty-state';
    message.textContent = error.message;
    list.replaceChildren(message);
  } finally {
    list.setAttribute('aria-busy', 'false');
  }
}

$('#batch-list').addEventListener('click', async event => {
  const link = event.target.closest('[data-open-batch]');
  if (link && !(event.metaKey || event.ctrlKey || event.altKey || event.shiftKey)) {
    event.preventDefault();
    openBatch(link.dataset.openBatch);
    return;
  }
  const button = event.target.closest('[data-delete]');
  if (!button) return;
  const id = button.dataset.delete;
  const label = button.closest('article').querySelector('.batch-name').textContent.trim();
  if (!await confirmDestructive(`Delete “${label}”?`, 'Tally will remove the batch’s fields, review history, and retained images. Delete any downloaded exports separately.', 'Delete batch')) return;
  try {
    await api(`/api/batches/${encodeURIComponent(id)}`, {method: 'DELETE'});
    storageRemove(localStorage, reviewTimeKey(id));
    review.forget(id);
    if (state.batch?.id === id) state.batch = null;
    await loadBatches();
    $('#batch-title').focus();
    toast('Batch deleted');
  } catch (error) {
    toast(error.message);
  }
});

function beginReview(batch, extra) {
  if (state.view === 'work') state.workspaceScroll = window.scrollY;
  history.replaceState(null, '', `?batch_id=${encodeURIComponent(batch.id)}`);
  review.open(batch, extra);
}

async function openBatch(id) {
  const request = ++state.openingBatch;
  try {
    const batch = await api(`/api/batches/${encodeURIComponent(id)}`);
    if (request !== state.openingBatch) return;
    beginReview(batch);
  } catch (error) {
    if (error.status === 404) {
      goToWorkspaceView('work');
      toast('This batch is no longer available. Run a new sample or upload a form.');
    } else {
      if (state.view === 'work') loadBatches();
      toast(error.message);
    }
  }
}

function confirmDestructive(title, message, confirmLabel) {
  const dialog = $('#confirm-dialog');
  $('#confirm-title').textContent = title;
  $('#confirm-message').textContent = message;
  $('#confirm-delete').textContent = confirmLabel;
  if (dialog.open) dialog.close('cancel');
  return new Promise(resolve => {
    const handleClose = () => {
      dialog.removeEventListener('close', handleClose);
      resolve(dialog.returnValue === 'confirm');
    };
    dialog.returnValue = 'cancel';
    dialog.addEventListener('close', handleClose);
    dialog.showModal();
  });
}

// Review time ------------------------------------------------------------------
// Counts seconds only while a review is open, visible, and used in the last minute.
// The total stays in this browser and is removed with the batch.
const reviewTimeKey = id => `tally-review-seconds-${id}`;
let lastActivity = 0;
for (const name of ['pointerdown', 'pointermove', 'keydown', 'wheel']) {
  window.addEventListener(name, () => { lastActivity = Date.now(); }, {passive: true});
}
window.setInterval(() => {
  const batch = state.batch;
  if (state.view !== 'review' || !batch || !state.reviewing) return;
  if (document.visibilityState !== 'visible' || Date.now() - lastActivity > 60000) return;
  storageSet(localStorage, reviewTimeKey(batch.id), String(reviewSeconds(batch.id) + 1));
}, 1000);

function reviewSeconds(id) {
  return Number(storageGet(localStorage, reviewTimeKey(id))) || 0;
}

function durationLabel(seconds) {
  const minutes = Math.floor(seconds / 60);
  return minutes ? `${numberFormat.format(minutes)} min ${seconds % 60} s` : `${seconds} s`;
}

// Counts and time only, so it is safe to paste into an email or a report.
function batchSummary(batch) {
  const fields = batch.forms.flatMap(form => form.fields);
  const parts = [countLabel(batch.forms.length, 'sheet')];
  if (batch.people_rows) parts.push(countLabel(batch.people_count || 0, 'person', 'people'));
  parts.push(`${countLabel(fields.length, 'field')} checked`, `${numberFormat.format(fields.filter(field => field.status === 'correct').length)} corrected`);
  const seconds = reviewSeconds(batch.id);
  const each = Math.round(seconds / batch.forms.length);
  const time = !seconds ? '' : ` Active review time: ${durationLabel(seconds)}${batch.forms.length > 1 && each ? `, ${durationLabel(each)} a sheet` : ''}.`;
  return `${parts.join(', ')}.${time}`;
}

function updateExportButtons() {
  for (const format of ['csv', 'xlsx']) {
    $(`#export-${format}`).disabled = state.exportBlocked || !state.batch;
  }
  $('#copy-rows').disabled = state.exportBlocked || !state.batch;
  $('#export-status').textContent = state.exportMessage;
}

// Sign-in sheets hold several people. Everything else is one line per form.
function exportsPeople() {
  return Boolean(state.batch?.people_rows && $('#export-people')?.checked);
}

function exportReadyMessage() {
  const gaps = state.unreadable ? ` ${countLabel(state.unreadable, 'answer')} you couldn’t read ${state.unreadable === 1 ? 'is' : 'are'} blank in it.` : '';
  return `The file has one line per ${exportsPeople() ? 'person' : 'sheet'}.${gaps} Excel keeps the zeros at the start of ZIP codes.`;
}

// The end of a batch. `batch` is the full batch, so the summary can count its answers.
function showExport(batch, blocked) {
  state.exportBlocked = blocked;
  state.unreadable = batch.forms.flatMap(form => form.fields).filter(field => field.status === 'illegible').length;
  $('#export-people-option').hidden = !batch.people_rows;
  $('#export-names-option').hidden = !batch.whole_names;
  state.exportMessage = blocked ? '' : exportReadyMessage();
  updateExportButtons();
  $('#batch-summary').textContent = blocked ? '' : batchSummary(batch);
}
$('#copy-summary').addEventListener('click', async () => {
  try {
    await navigator.clipboard.writeText(`Tally batch summary: ${$('#batch-summary').textContent}`);
    toast('Summary copied');
  } catch {
    toast('Copying is blocked in this browser. Select the summary text instead.');
  }
});

// The same choices usually apply every week, so this browser remembers them.
const EXPORT_CHOICES = ['export-people', 'export-names', 'export-details'];
for (const id of EXPORT_CHOICES) {
  const box = $(`#${id}`);
  const kept = storageGet(localStorage, `tally-${id}`);
  if (kept) box.checked = kept === 'yes';
  box.addEventListener('change', () => storageSet(localStorage, `tally-${id}`, box.checked ? 'yes' : 'no'));
}

async function fetchExport(batchId, format) {
  const details = Boolean($('#export-details')?.checked);
  const names = Boolean(state.batch.whole_names && $('#export-names')?.checked);
  const choices = `${details ? '' : '&include_meta=false'}${exportsPeople() ? '&people=true' : ''}${names ? '&split_names=true' : ''}`;
  const response = await localFetch(`/api/batches/${encodeURIComponent(batchId)}/export?format=${format}&headings=labels${choices}`, {headers: withAuthHeaders()});
  if (response.status === 401) {
    openAccessTokenDialog();
    throw new Error('Enter the workspace access token, then try again.');
  }
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error.detail || 'Tally could not export this batch. Check the review and try again.');
  }
  return response;
}

function parseCsv(text) {
  const rows = [[]];
  for (const [, quoted, plain, end] of text.replace(/^\ufeff/, '').matchAll(/(?:"((?:[^"]|"")*)"|([^",\r\n]*))(,|\r?\n|$)/g)) {
    rows.at(-1).push(quoted === undefined ? plain : quoted.replaceAll('""', '"'));
    if (end !== ',') rows.push([]);
  }
  // Ignore only the final empty regex match. A blank one-column row is still a row.
  rows.pop();
  if (text.endsWith('\n')) rows.pop();
  return rows;
}

// Rows to paste under the ones already in someone's spreadsheet. The table version marks
// every cell as text, so a spreadsheet that understands it keeps the zero in 02138.
async function rowsForClipboard(batchId) {
  const rows = parseCsv(await (await fetchExport(batchId, 'csv')).text()).slice(1).map(row => row.map(cell => cell.replace(/[\t\r\n]+/g, ' ')));
  const table = document.createElement('table');
  for (const row of rows) {
    const line = table.insertRow();
    for (const text of row) {
      const cell = line.insertCell();
      cell.textContent = text;
      cell.setAttribute('style', 'mso-number-format:"\\@"');
      cell.setAttribute('data-sheets-value', JSON.stringify({1: 2, 2: text}));
    }
  }
  return {count: rows.length, plain: rows.map(row => row.join('\t')).join('\n'), html: table.outerHTML};
}

$('#copy-rows').addEventListener('click', async () => {
  if (state.exportBlocked || !state.batch) return;
  const batchId = state.batch.id;
  const status = $('#export-status');
  try {
    if (!navigator.clipboard?.write || !window.ClipboardItem) {
      status.textContent = 'This browser cannot copy rows. Download Excel or CSV instead.';
      return;
    }
    const rows = rowsForClipboard(batchId);
    // Safari only allows this while the click is still being handled, so it gets promises.
    await navigator.clipboard.write([new ClipboardItem({
      'text/html': rows.then(found => new Blob([found.html], {type: 'text/html'})),
      'text/plain': rows.then(found => new Blob([found.plain], {type: 'text/plain'})),
    })]);
    const {count} = await rows;
    if (state.batch?.id === batchId) status.textContent = `${countLabel(count, 'row')} copied, without the headings. Paste under the last row of your spreadsheet, then check that ZIP codes kept their first zero.`;
  } catch (error) {
    if (state.batch?.id === batchId) status.textContent = error.name === 'NotAllowedError' ? 'This browser blocked copying. Download the file instead.' : error.message;
  }
});

async function downloadExport(event) {
  const button = event.currentTarget;
  if (button.disabled || state.exportBlocked || !state.batch) return;
  const batchId = state.batch.id;
  const format = button.id === 'export-csv' ? 'csv' : 'xlsx';
  button.disabled = true;
  $('#export-status').textContent = 'Preparing download…';
  try {
    const people = exportsPeople();
    const response = await fetchExport(batchId, format);
    const url = URL.createObjectURL(await response.blob());
    const download = document.createElement('a');
    download.href = url;
    download.download = response.headers.get('content-disposition')?.match(/filename="([^"]+)"/)?.[1] || `tally-export.${format}`;
    document.body.append(download);
    download.click();
    download.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    if (state.batch?.id === batchId) $('#export-status').textContent = `Download started. The file has one line per ${people ? 'person' : 'sheet'}.`;
  } catch (error) {
    if (state.batch?.id === batchId) $('#export-status').textContent = error.message;
  } finally {
    button.disabled = state.exportBlocked || !state.batch;
    if (document.activeElement === document.body && !button.disabled) button.focus({preventScroll: true});
  }
}

$('#export-people').addEventListener('change', () => {
  if (state.exportBlocked || !state.batch) return;
  state.exportMessage = exportReadyMessage();
  updateExportButtons();
});
$('#export-csv').addEventListener('click', downloadExport);
$('#export-xlsx').addEventListener('click', downloadExport);

function selectFiles(files) {
  if (state.view !== 'work') goToWorkspaceView('work'); // progress and problems are shown there
  const errors = [];
  const supported = /\.(pdf|png|jpe?g|webp)$/i;
  const types = new Set(['application/pdf', 'image/png', 'image/jpeg', 'image/webp']);
  const usable = [...files].filter(file => {
    let reason = '';
    const heic = /\.(heic|heif)$/i.test(file.name);
    if (heic && !state.readsHeic) reason = 'This computer cannot open iPhone HEIC photos. Convert it to JPG first.';
    else if (!heic && (!supported.test(file.name) || (file.type && !types.has(file.type)))) reason = 'Use a PDF or a photo (JPG, PNG, WebP, HEIC).';
    else if (!file.size) reason = 'The file is empty.';
    else if (file.size > 15 * 1024 * 1024) reason = 'The file is over 15 MB.';
    if (reason) errors.push(`${file.name}: ${reason}`);
    return !reason;
  });
  const note = errors.length ? `${countLabel(errors.length, 'file')} skipped. ${errors.join(' ')}` : '';
  $('#upload-error').textContent = note;
  $('#file-input').setAttribute('aria-invalid', String(Boolean(errors.length)));
  if (!usable.length) return;
  state.files = usable;
  submitBatch({note});
}

$('#file-input').addEventListener('change', event => {
  const files = [...event.target.files];
  event.target.value = ''; // choosing the same file twice in a row should work
  selectFiles(files);
});
$('#retry-setup').addEventListener('click', async () => {
  if (await loadHealth()) {
    await loadSamples();
    await loadLayouts().catch(error => toast(error.message));
    if (initialBatchId && new URLSearchParams(location.search).has('batch_id')) openBatch(initialBatchId);
    else loadBatches();
  }
});
$('#use-sample').addEventListener('click', useSampleForm);

// Scans can be dropped anywhere on the workspace.
let dragDepth = 0;
// The workspace takes new scans, and so does the end of a finished batch.
const takesFiles = () => state.view === 'work' || (state.view === 'review' && !$('#export-section').hidden);
const carriesFiles = event => takesFiles() && [...event.dataTransfer?.types || []].includes('Files');
const showDrag = on => $$('#work-view, #export-section').forEach(area => area.classList.toggle('dragover', on));
const endDrag = () => { dragDepth = 0; showDrag(false); };
$('#more-scans').addEventListener('click', () => $('#file-input').click());
document.addEventListener('paste', event => {
  const files = [...event.clipboardData?.files || []];
  if (!files.length || !takesFiles() || !state.backendReady || state.uploading || state.sampling) return;
  event.preventDefault();
  selectFiles(files);
});
window.addEventListener('dragenter', event => {
  if (!carriesFiles(event)) return;
  dragDepth += 1;
  showDrag(true);
});
window.addEventListener('dragleave', event => {
  if (!carriesFiles(event)) return;
  dragDepth -= 1;
  if (dragDepth <= 0) endDrag();
});
// Without this, a scan dropped beside the target would replace the page.
window.addEventListener('dragover', event => { if ([...event.dataTransfer?.types || []].includes('Files')) event.preventDefault(); });
window.addEventListener('drop', event => {
  if (![...event.dataTransfer?.types || []].includes('Files')) return;
  event.preventDefault();
  const wanted = carriesFiles(event);
  endDrag();
  if (!wanted || state.uploading || state.sampling) return;
  if (!state.backendReady) toast('Tally isn’t running on this computer yet, so it can’t read these.');
  else selectFiles(event.dataTransfer.files);
});

async function submitBatch({files = state.files, template = $('#template').value, name = $('#batch-name').value.trim(), retention = 'delete_after_review', sample = false, note = ''} = {}) {
  if (state.uploading || !files.length) return;
  state.uploading = true;
  syncActionStates();
  const label = $('#file-input-label');
  const idle = label.textContent;
  if (!sample) label.textContent = `Opening ${countLabel(files.length, 'file')}…`;
  setSampleButtonLabel($('#use-sample'), 'Reading…');
  const errorStatus = $(sample ? '#local-readiness' : '#upload-error');
  if (!note) errorStatus.textContent = '';
  const data = new FormData();
  files.forEach(file => data.append('files', file));
  data.append('template_id', template);
  data.append('batch_name', name);
  data.append('retention', retention);
  try {
    const {also_created: alsoCreated = [], ...batch} = await api('/api/batches', {method: 'POST', body: data});
    if (!sample) {
      state.files = [];
      $('#file-input').removeAttribute('aria-invalid');
      $('#batch-name').value = '';
      $('#template').value = 'auto';
      $('#upload-error').textContent = '';
      renderWaitingFiles();
    }
    beginReview(batch, {alsoCreated, uploadNote: note});
  } catch (error) {
    if (!sample && error.status === 422 && template === 'auto') {
      renderWaitingFiles(files.length === 1 ? 'Tally doesn’t know this form.' : 'Tally doesn’t know these forms.', true);
      $('#waiting-message').focus();
    } else {
      errorStatus.textContent = [note, error.message].filter(Boolean).join(' ');
      if (sample) errorStatus.classList.add('warning');
      else renderWaitingFiles('These scans haven’t been read yet.');
    }
  } finally {
    state.uploading = false;
    label.textContent = idle;
    setSampleButtonLabel($('#use-sample'), 'Run selected sample');
    syncActionStates();
  }
}

$('#read-waiting').addEventListener('click', () => submitBatch({template: $('#waiting-template').value}));
$('#waiting-add').addEventListener('click', () => $('#layout-file').click());
$('#waiting-clear').addEventListener('click', () => {
  state.files = [];
  $('#upload-error').textContent = '';
  renderWaitingFiles();
  $('#file-input').focus();
});
document.addEventListener('tally:layouts', () => renderWaitingFiles());

$('#access-token-button').addEventListener('click', openAccessTokenDialog);
$('#access-token-form').addEventListener('submit', event => {
  if (event.submitter?.value !== 'save') return;
  event.preventDefault();
  const token = $('#access-token-input').value.trim();
  if (!token) {
    $('#access-token-error').textContent = 'Enter the access token to continue.';
    $('#access-token-input').focus();
    return;
  }
  storageSet(sessionStorage, TOKEN_KEY, token);
  $('#access-token-dialog').close('save');
  document.dispatchEvent(new CustomEvent('tally:token'));
  loadHealth();
  loadLayouts().catch(error => toast(error.message));
  if (state.view === 'work' && initialBatchId && new URLSearchParams(location.search).has('batch_id')) openBatch(initialBatchId);
  else if (state.view === 'work') loadBatches();
});
$('#back-button').addEventListener('click', () => goToWorkspaceView('work'));
async function initializeWorkspace() {
  syncActionStates();
  await scripts;
  const ready = await loadHealth();
  if (ready) await loadSamples();
  if (ready) await loadLayouts().catch(error => toast(error.message));
  if (initialBatchId && ready) openBatch(initialBatchId);
  else if (ready) loadBatches();
  else {
    $('#sample-picker-list').textContent = 'Practice forms need Tally running on your computer. Try the browser demo to see a review without installing anything.';
    $('#batch-list').setAttribute('aria-busy', 'false');
    $('#batch-list').innerHTML = '<p class="empty-state">Start ./dev.sh on your computer to upload and review batches.</p>';
  }
}
const scripts = Promise.all(['/layouts.js', '/review.js'].map(src => new Promise((resolve, reject) => {
  document.head.append(Object.assign(document.createElement('script'), {src, onload: resolve, onerror: reject}));
}))).catch(() => { $('#local-readiness').textContent = 'Part of Tally did not load. Reload the page.'; });
initializeWorkspace();
