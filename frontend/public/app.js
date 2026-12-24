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
const fieldStatuses = {
  pending: 'Review needed',
  confirm: 'Confirmed',
  correct: 'Corrected',
  blank: 'Blank',
  illegible: 'Illegible',
};
const state = {
  view: 'work',
  files: [],
  batch: null,
  items: [],
  index: 0,
  pollTimer: null,
  lockToken: null,
  lockField: null,
  lockPromise: null,
  lockExpires: 0,
  resumeBatchId: null,
  lastDecision: null,
  saving: false,
  uploading: false,
  batchListTimer: null,
  sampling: false,
  exportBlocked: true,
  exportMessage: '',
  accessTokenRequired: false,
  imageUrls: new Set(),
  workspaceScroll: 0,
  returnToBatch: null,
  openingBatch: 0,
  samples: [],
  selectedSampleId: null,
  backendReady: false,
  setAside: new Set(),
  quickSkippedForms: new Set(),
  inspectingField: false,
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

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>\'"]/g, character => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;',
  }[character]));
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
  select.value = layouts.some(layout => layout.id === current) ? current : layouts[0].id;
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
  clearTimeout(state.pollTimer);
  if (state.view === 'review') {
    releaseLock();
    revokeImageUrls();
    $('#focused-card').replaceChildren();
  }
  state.openingBatch += 1;
  state.returnToBatch = state.batch?.id || null;
  history.replaceState(null, '', '/app');
  showView(name);
}

function syncActionStates() {
  const busy = state.sampling || state.uploading;
  $('#use-sample').disabled = busy || !state.samples.length;
  $('#start-button').disabled = busy || !state.backendReady || !state.files.length;
}

function renderFiles() {
  $('#file-list').innerHTML = state.files.map(file => `<div class="file-item"><span>${escapeHtml(file.name)}</span><span>${Math.ceil(file.size / 1024)} KB</span></div>`).join('');
  syncActionStates();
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
    await submitBatch({files, template: selected.template_id, name: selected.title, retention: 'no_retention'});
  } catch (error) {
    $('#local-readiness').textContent = error.message;
    $('#local-readiness').classList.add('warning');
  } finally {
    state.sampling = false;
    renderFiles();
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
      if (busy) {
        const status = document.createElement('span');
        status.className = 'batch-state';
        status.textContent = `Reading ${batch.processed_forms || 0}/${batch.total_forms}`;
        article.append(status);
      }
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
    if (state.batch?.id === id) {
      await releaseLock();
      state.batch = null;
      state.items = [];
      state.lastDecision = null;
    }
    await loadBatches();
    $('#batch-title').focus();
    toast('Batch deleted');
  } catch (error) {
    toast(error.message);
  }
});

function beginReview(batch) {
  if (state.view === 'work') state.workspaceScroll = window.scrollY;
  state.batch = batch;
  state.index = 0;
  state.resumeBatchId = null;
  state.lastDecision = null;
  state.setAside = new Set();
  state.quickSkippedForms = new Set();
  state.inspectingField = false;
  $('#queue-details').open = !window.matchMedia('(max-width: 680px)').matches;
  history.replaceState(null, '', `?batch_id=${encodeURIComponent(batch.id)}`);
  renderReview();
  showView('review');
  pollBatch(batch.id);
}

async function openBatch(id) {
  const request = ++state.openingBatch;
  try {
    await releaseLock();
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

// Every page failing to line up almost always means the wrong form was picked.
// Say so before anyone starts typing answers into the wrong fields.
function isWrongLayout(batch) {
  return batch.retention !== 'no_retention'
    && state.typeByHand !== batch.id
    && batch.forms.length > 0
    && batch.forms.every(form => form.fields.length
      && form.quality?.alignment?.ok === false
      && form.fields.every(field => field.status === 'pending'));
}

function renderWrongLayout(batch) {
  const found = state.layoutMatch?.batchId === batch.id ? state.layoutMatch : null;
  if (!found) findLayoutMatch(batch.id);
  const match = found?.templateId;
  const others = state.layouts.filter(layout => layout.id !== batch.template_id);
  const pages = batch.forms.length === 1 ? 'This page doesn’t' : 'These pages don’t';
  const advice = !found?.done
    ? 'Looking for the form it matches…'
    : match
      ? `It looks like ${layoutTitle(match)}. Tally can read it again without another upload.`
      : 'Pick the right form below. If it isn’t listed, add a blank copy of it first. If the form is right, try a flatter, sharper scan.';
  $('#focused-card').innerHTML = `<div class="review-card-head"><h2 tabindex="-1">${pages} match ${escapeHtml(layoutTitle(batch.template_id))}</h2></div>
    <p class="completion-copy" role="status">${escapeHtml(advice)}</p>
    <div class="wrong-layout">
      <div class="field-row"><label for="right-layout">Which form is it?</label>
      <select id="right-layout">${others.map(layout => `<option value="${escapeHtml(layout.id)}"${layout.id === match ? ' selected' : ''}>${escapeHtml(layoutTitle(layout.id))}</option>`).join('')}</select></div>
      <button class="control control-primary" id="read-again" type="button"${found?.done && others.length ? '' : ' disabled'}>Read again</button>
    </div>
    <p class="form-error" id="read-again-error" role="alert"></p>
    <p class="wrong-layout-more"><button class="inline-action" id="wrong-layout-add" type="button">Add my form</button><button class="inline-action" id="wrong-layout-type" type="button">Type the answers myself</button></p>`;
  $('#wrong-layout-type').addEventListener('click', () => { state.typeByHand = batch.id; renderReview(); });
  $('#wrong-layout-add').addEventListener('click', () => { goToWorkspaceView('work'); $('#add-layout').focus(); });
  $('#read-again').addEventListener('click', async event => {
    event.currentTarget.disabled = true;
    try {
      await releaseLock();
      const next = await api(`/api/batches/${encodeURIComponent(batch.id)}/layout`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({template_id: $('#right-layout').value})});
      state.layoutMatch = null;
      beginReview(next);
    } catch (error) {
      if ($('#read-again-error')) $('#read-again-error').textContent = error.message;
      if ($('#read-again')) $('#read-again').disabled = false;
    }
  });
}

async function findLayoutMatch(batchId) {
  state.layoutMatch = {batchId, done: false, templateId: null};
  let templateId = null;
  try {
    templateId = (await api(`/api/batches/${encodeURIComponent(batchId)}/layout-match`)).template_id;
  } catch { /* the person can still choose the form */ }
  if (state.layoutMatch?.batchId !== batchId) return;
  state.layoutMatch = {batchId, done: true, templateId};
  if (state.view === 'review' && state.batch?.id === batchId) renderReview();
}

function pollBatch(id, delay = 700) {
  clearTimeout(state.pollTimer);
  if (!state.batch || state.batch.id !== id || state.batch.status !== 'processing') return;
  state.pollTimer = window.setTimeout(async () => {
    try {
      const batch = await api(`/api/batches/${encodeURIComponent(id)}`);
      if (state.view !== 'review' || state.batch?.id !== id) return;
      state.batch = batch;
      renderReview();
      pollBatch(id);
    } catch (error) {
      toast(error.message);
      // A missed poll must not strand the page on "Extraction in progress".
      if (error.status !== 404 && state.view === 'review' && state.batch?.id === id) pollBatch(id, 3000);
    }
  }, delay);
}

function allReviewItems() {
  return state.batch.forms.flatMap(form => form.fields.filter(field => field.flagged).map(field => ({
    ...field,
    formName: form.filename,
    formId: form.id,
    quality: form.quality,
  })));
}

let previousLock;
try { previousLock = JSON.parse(storageGet(sessionStorage, 'tally-lock') || 'null'); } catch { previousLock = null; }
if (previousLock) {
  state.lockField = previousLock.field;
  state.lockToken = previousLock.token;
  state.lockExpires = previousLock.expires;
}

async function releaseActiveLock() {
  if (state.lockField && state.lockToken) {
    try {
      await api(`/api/fields/${encodeURIComponent(state.lockField)}/lock`, {method: 'DELETE', headers: {'X-Tally-Lock-Token': state.lockToken}});
    } catch {}
  }
  state.lockField = null;
  state.lockToken = null;
  storageRemove(sessionStorage, 'tally-lock');
}

async function releaseLock() {
  if (state.lockPromise) {
    try { await state.lockPromise; } catch {}
  }
  await releaseActiveLock();
}

async function ensureLock(field) {
  if (!field) return false;
  while (state.lockPromise) {
    try { await state.lockPromise; } catch {}
  }
  if (state.lockField === field.id && state.lockToken && state.lockExpires > Date.now() / 1000 + 10) return true;
  const target = field.id;
  const pending = (async () => {
    await releaseActiveLock();
    const locked = await api(`/api/fields/${encodeURIComponent(target)}/lock`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({reviewer: 'local-user'})});
    state.lockField = target;
    state.lockToken = locked.token;
    state.lockExpires = locked.expires_at;
    storageSet(sessionStorage, 'tally-lock', JSON.stringify({field: target, token: locked.token, expires: locked.expires_at}));
    return true;
  })();
  state.lockPromise = pending;
  try {
    return await pending;
  } catch (error) {
    toast(error.message);
    return false;
  } finally {
    if (state.lockPromise === pending) state.lockPromise = null;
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

async function deleteForm(formId) {
  const name = state.batch.forms.find(form => form.id === formId)?.filename || 'this form';
  if (!await confirmDestructive(`Delete ${name}?`, 'Tally will remove the answers and scans. Delete any previously downloaded copies separately.', 'Delete form')) return;
  try {
    await api(`/api/forms/${encodeURIComponent(formId)}`, {method: 'DELETE'});
    state.batch = await api(`/api/batches/${encodeURIComponent(state.batch.id)}`);
    state.index = 0;
    await releaseLock();
    state.lastDecision = null;
    renderReview();
    focusCurrentReview();
    toast('Form deleted');
  } catch (error) {
    toast(error.message);
  }
}

async function persistCursor(fieldId) {
  if (!state.batch) return;
  try {
    await api(`/api/batches/${encodeURIComponent(state.batch.id)}/cursor`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({field_id: fieldId || null})});
  } catch (error) {
    toast(`Could not save position: ${error.message}`);
  }
}

function firstPendingIndex(items, start = 0) {
  const after = items.findIndex((item, index) => index >= start && item.status === 'pending');
  return after >= 0 ? after : items.findIndex(item => item.status === 'pending');
}

async function moveToNextPending(start) {
  if (state.saving) return;
  const next = firstPendingIndex(state.items, start);
  if (next < 0) return;
  state.index = next;
  renderReview();
  focusCurrentReview();
  await persistCursor(state.items[next]?.id);
}

function revokeImageUrls() {
  state.imageUrls.forEach(url => URL.revokeObjectURL(url));
  state.imageUrls.clear();
}

const transparentPixel = 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==';
function imageTag(url, alt) {
  if (!url) return '<div class="image-unavailable">Tally no longer has the source image.</div>';
  return `<img data-image-src="${escapeHtml(url)}" src="${transparentPixel}" alt="${escapeHtml(alt)}" loading="lazy">`;
}

async function hydrateProtectedImages(container) {
  if (!container) return;
  const images = [...container.querySelectorAll('img[data-image-src]')];
  const token = getAccessToken();
  await Promise.all(images.map(async image => {
    const source = image.dataset.imageSrc;
    const showUnavailable = () => {
      image.replaceWith(Object.assign(document.createElement('p'), {
        className: 'image-unavailable',
        textContent: 'Tally could not open this image. Check the retention setting and workspace access.',
      }));
    };
    image.addEventListener('error', showUnavailable, {once: true});
    if (!token) {
      image.src = source;
      return;
    }
    try {
      const response = await localFetch(source, {headers: withAuthHeaders()}, 15000);
      if (!response.ok) throw new Error('image request failed');
      const blob = await response.blob();
      if (!image.isConnected) return;
      const url = URL.createObjectURL(blob);
      state.imageUrls.add(url);
      image.src = url;
    } catch {
      showUnavailable();
    }
  }));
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
  if (state.view !== 'review' || !batch || batch.status === 'processing' || !batch.pending_review) return;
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
  const parts = [countLabel(batch.forms.length, batch.people_rows ? 'page' : 'form')];
  if (batch.people_rows) parts.push(countLabel(batch.people_count || 0, 'person', 'people'));
  parts.push(`${countLabel(fields.length, 'field')} checked`, `${numberFormat.format(fields.filter(field => field.status === 'correct').length)} corrected`);
  const seconds = reviewSeconds(batch.id);
  return `${parts.join(', ')}.${seconds ? ` Active review time: ${durationLabel(seconds)}.` : ''}`;
}

function updateExportButtons() {
  for (const format of ['csv', 'xlsx']) {
    $(`#export-${format}`).disabled = state.exportBlocked || !state.batch;
  }
  $('#export-status').textContent = state.exportMessage;
}

// Sign-in sheets hold several people. Everything else is one line per form.
function exportsPeople() {
  return Boolean(state.batch?.people_rows && $('#export-people')?.checked);
}

function exportReadyMessage() {
  const illegible = state.items.filter(field => field.status === 'illegible').length;
  const gaps = illegible ? ` ${countLabel(illegible, 'answer', 'answers')} you marked illegible ${illegible === 1 ? 'is' : 'are'} blank in the file.` : '';
  return `The downloads contain one line per ${exportsPeople() ? 'person' : 'form'}.${gaps} Use Excel to keep leading zeros in ZIP codes.`;
}

async function downloadExport(event) {
  const button = event.currentTarget;
  if (button.disabled || state.exportBlocked || !state.batch) return;
  const batchId = state.batch.id;
  const format = button.id === 'export-csv' ? 'csv' : 'xlsx';
  button.disabled = true;
  $('#export-status').textContent = 'Preparing download…';
  try {
    const details = Boolean($('#export-details')?.checked);
    const names = Boolean(state.batch.whole_names && $('#export-names')?.checked);
    const people = exportsPeople();
    const metaParam = `${details ? '' : '&include_meta=false'}${people ? '&people=true' : ''}${names ? '&split_names=true' : ''}`;
    const response = await localFetch(`/api/batches/${encodeURIComponent(batchId)}/export?format=${format}&headings=labels${metaParam}`, {headers: withAuthHeaders()});
    if (response.status === 401) {
      openAccessTokenDialog();
      throw new Error('Enter the workspace access token, then try the download again.');
    }
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new Error(error.detail || 'Tally could not export this batch. Check the review and try again.');
    }
    const url = URL.createObjectURL(await response.blob());
    const download = document.createElement('a');
    download.href = url;
    download.download = response.headers.get('content-disposition')?.match(/filename="([^"]+)"/)?.[1] || `tally-export.${format}`;
    document.body.append(download);
    download.click();
    download.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    if (state.batch?.id === batchId) $('#export-status').textContent = `Download started. The file has one line per ${people ? 'person' : 'form'}.`;
  } catch (error) {
    if (state.batch?.id === batchId) $('#export-status').textContent = error.message;
  } finally {
    button.disabled = state.exportBlocked || !state.batch;
  }
}

$('#export-people').addEventListener('change', () => {
  if (state.exportBlocked || !state.batch) return;
  state.exportMessage = exportReadyMessage();
  updateExportButtons();
});
$('#export-csv').addEventListener('click', downloadExport);
$('#export-xlsx').addEventListener('click', downloadExport);

// High-confidence readings are checked together, one form at a time, each beside
// its own handwriting. Anything set aside, and everything else, is checked alone.
// A missing or extra digit is easy to miss by eye. This never blocks an answer:
// people do write short numbers, and the file should say what the paper says.
function digitNote(type, value) {
  const digits = String(value || '').replace(/\D/g, '').length;
  if (!digits) return '';
  if (type === 'zip' && digits !== 5 && digits !== 9) return `A ZIP code has 5 digits, and this has ${digits}. Check it against the handwriting.`;
  if (type === 'phone' && ![7, 10, 11].includes(digits)) return `A phone number has 7 or 10 digits, and this has ${digits}. Check it against the handwriting.`;
  return '';
}

function isQuick(field) {
  return field.tier === 'glance' && !digitNote(field.type, field.value);
}

function quickCheckForm(ignoreSkip = false) {
  if (!state.batch || state.batch.status === 'processing') return null;
  if (!ignoreSkip && state.inspectingField) return null;
  for (const form of state.batch.forms) {
    if (!ignoreSkip && state.quickSkippedForms.has(form.id)) continue;
    const fields = form.fields.filter(field => isQuick(field) && field.status === 'pending' && field.context_url && !state.setAside.has(field.id));
    if (fields.length > 1) return {form, fields: form.fields.filter(field => isQuick(field) && field.status === 'pending' && field.context_url)};
  }
  return null;
}

function quickValue(field) {
  if (!field.value) return '<span class="quick-empty">Blank</span>';
  return escapeHtml(field.type === 'checkbox' ? field.value.charAt(0).toUpperCase() + field.value.slice(1) : field.value);
}

function quickTally(panel) {
  const tiles = [...panel.querySelectorAll('[data-quick]')];
  const kept = tiles.filter(tile => tile.getAttribute('aria-pressed') !== 'true');
  const aside = tiles.length - kept.length;
  const button = panel.querySelector('#quick-confirm');
  button.textContent = kept.length ? `Confirm ${countLabel(kept.length, 'value')}` : 'Continue';
  panel.querySelector('#quick-status').textContent = aside
    ? `${countLabel(aside, 'value')} set aside to check alone.`
    : 'Nothing set aside.';
}

function renderQuickCheck(quick) {
  const focused = $('#focused-card');
  const position = state.batch.forms.findIndex(form => form.id === quick.form.id) + 1;
  focused.innerHTML = `
    <div class="review-card-head">
      <div>
        <p class="context-label">${escapeHtml(quick.form.filename)}${state.batch.forms.length > 1 ? ` of ${state.batch.forms.length}` : ''}</p>
        <h2 id="review-field-title" tabindex="-1">Quick check</h2>
      </div>
      <button class="review-button control control-ghost" id="quick-skip" type="button">Check one at a time</button>
    </div>
    <p class="quick-help">Compare what was written with what Tally read. Tick any value that looks wrong.</p>
    <div class="quick-grid" role="group" aria-label="Values on form ${position}">
      <div class="quick-head" aria-hidden="true"><span>Field</span><span>Written</span><span>Tally read</span><span>Looks wrong</span></div>
      ${quick.fields.map(field => `<button type="button" class="quick-tile" data-quick="${escapeHtml(field.id)}" aria-pressed="${state.setAside.has(field.id)}" aria-label="${escapeHtml(`${field.label}: ${field.value || 'blank'}. Set aside`)}">
        <span class="quick-image">${imageTag(`${field.context_url}?tight=1`, '')}</span>
        <span class="quick-label">${escapeHtml(field.label)}</span>
        <span class="quick-value">${quickValue(field)}</span>
        <span class="quick-aside" aria-hidden="true"><span>Set aside</span></span>
      </button>`).join('')}
    </div>
    <div class="quick-actions">
      <p id="quick-status" class="field-help" role="status"></p>
      <button class="review-button control control-primary" id="quick-confirm" type="button" disabled>Confirm</button>
    </div>
    <p class="form-error" id="quick-error" role="alert"></p>`;
  quickTally(focused);
  focused.querySelectorAll('[data-quick]').forEach(tile => tile.addEventListener('click', () => {
    const on = tile.getAttribute('aria-pressed') !== 'true';
    tile.setAttribute('aria-pressed', String(on));
    if (on) state.setAside.add(tile.dataset.quick);
    else state.setAside.delete(tile.dataset.quick);
    quickTally(focused);
  }));
  $('#quick-skip').addEventListener('click', () => {
    state.quickSkippedForms.add(quick.form.id);
    state.inspectingField = false;
    renderReview();
    focusCurrentReview();
  });
  const confirm = $('#quick-confirm');
  confirm.addEventListener('click', () => confirmQuick(quick));
  // Nobody can approve a value before its handwriting is on screen.
  const images = [...focused.querySelectorAll('.quick-image img')];
  hydrateProtectedImages(focused).then(() => Promise.all(images.map(image => image.decode().catch(() => null)))).then(() => {
    if (!confirm.isConnected) return;
    const missing = images.some(image => !image.isConnected || !image.naturalWidth || image.src === transparentPixel);
    confirm.disabled = missing;
    if (missing) $('#quick-error').textContent = 'Some handwriting could not be shown. Check these values one at a time.';
  });
}

async function confirmQuick(quick) {
  if (state.saving) return;
  const ids = quick.fields.filter(field => !state.setAside.has(field.id)).map(field => field.id);
  state.saving = true;
  $('#quick-confirm').disabled = true;
  try {
    if (ids.length) {
      const result = await api(`/api/batches/${encodeURIComponent(state.batch.id)}/confirm`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({field_ids: ids})});
      toast(`${countLabel(result.confirmed.length, 'value')} confirmed`);
      state.lastDecision = null;
    }
    state.batch = await api(`/api/batches/${encodeURIComponent(state.batch.id)}`);
    state.items = allReviewItems();
    state.index = firstPendingIndex(state.items);
    renderReview();
    focusCurrentReview();
  } catch (error) {
    $('#quick-error').textContent = error.message;
    $('#quick-confirm').disabled = false;
  } finally {
    state.saving = false;
  }
}

// Progress as tally marks: four strokes and a cross, in groups of five.
function renderTally(done, total) {
  const box = $('#review-tally');
  if (!box) return;
  const groups = [];
  for (let start = 0; start < total; start += 5) {
    const marks = [];
    for (let i = start; i < Math.min(start + 5, total); i += 1) {
      marks.push(`<span class="tally-mark${i < done ? ' on' : ''}${i === start + 4 ? ' cross' : ''}"></span>`);
    }
    groups.push(`<span class="tally-group">${marks.join('')}</span>`);
  }
  box.innerHTML = groups.join('');
}

function renderReview() {
  const batch = state.batch;
  if (!batch) {
    state.exportBlocked = true;
    state.exportMessage = 'Open a batch to review and export.';
    updateExportButtons();
    $('#review-title').textContent = 'No active batch';
    $('#queue-details').hidden = true;
    return;
  }
  const busy = batch.status === 'processing';
  const failed = batch.forms.filter(form => form.status === 'error' || (!busy && !form.fields.length));
  $('#review-batch-caption').textContent = `${layoutTitle(batch.template_id)} · ${countLabel(batch.total_forms, 'form')}`;
  $('#review-title').textContent = batch.name || layoutTitle(batch.template_id);
  $('#retention-label').textContent = humanRetention(batch.retention);
  $('#failed-forms').innerHTML = failed.map(form => `<div class="failed-form"><p>${escapeHtml(form.filename)} could not be read. Delete it from this batch and try a clearer scan.</p><button type="button" class="review-button control control-outline" data-failed-form="${escapeHtml(form.id)}">Delete ${escapeHtml(form.filename)}</button></div>`).join('');
  $$('[data-failed-form]').forEach(button => button.addEventListener('click', () => deleteForm(button.dataset.failedForm)));

  const warnings = [...new Set(batch.forms.flatMap(form => form.quality.issues || []))];
  const qualityParts = warnings.slice(0, 2).map(issue => issue.charAt(0).toUpperCase() + issue.slice(1).replace(/[.!?]$/, '') + '.');
  if (!busy && batch.cleanup_warning) qualityParts.unshift(batch.cleanup_warning);
  const qualityMessage = busy
    ? `Tally has read ${batch.processed_forms || 0} of ${batch.total_forms} forms.${batch.processed_forms ? '' : ' The first form after opening Tally can take up to a minute.'}`
    : qualityParts.join(' ');
  const quality = $('#quality-banner');
  quality.hidden = !qualityMessage;
  quality.textContent = qualityMessage;

  state.items = allReviewItems();
  if (state.resumeBatchId !== batch.id) {
    const saved = state.items.findIndex(item => item.id === batch.last_field_id && item.status === 'pending');
    state.index = saved >= 0 ? saved : firstPendingIndex(state.items);
    if (!busy) state.resumeBatchId = batch.id;
  }

  const pending = state.items.filter(item => item.status === 'pending').length;
  const reviewed = state.items.length - pending;
  $('#queue-count').textContent = numberFormat.format(pending);
  $('#queue-label').textContent = 'Review queue';
  $('#queue-details').hidden = !state.items.length;
  $('#review-progress-value').textContent = busy ? 'Reading…' : `${numberFormat.format(reviewed)} of ${countLabel(state.items.length, 'field')} reviewed`;
  renderTally(reviewed, state.items.length);
  const progress = $('#review-progress-bar');
  progress.max = state.items.length || 1;
  progress.value = reviewed;
  $('#undo-decision').disabled = !findLastDecision();
  $('#undo-decision').hidden = !findLastDecision();
  const nextField = $('#next-field');
  nextField.hidden = !pending;
  nextField.disabled = firstPendingIndex(state.items, state.index + 1) === state.index;
  $('#field-queue').innerHTML = state.items.map((field, index) => {
    const isPending = field.status === 'pending';
    const unaligned = field.quality?.alignment?.ok === false;
    const needsCheck = isPending && (!isQuick(field) || unaligned || state.setAside.has(field.id));
    const statusText = !isPending
      ? (fieldStatuses[field.status] || field.status)
      : unaligned
        ? 'Not aligned'
        : needsCheck
          ? 'Check closely'
          : 'Quick check';
    const classes = ['queue-item'];
    if (index === state.index) classes.push('active');
    else if (needsCheck) classes.push('needs-check');
    else if (!isPending) classes.push('done');
    return `<button class="${classes.join(' ')}" data-index="${index}" type="button"${index === state.index ? ' aria-current="step"' : ''}><strong>${escapeHtml(field.label)}</strong><span>${escapeHtml(statusText)}${batch.total_forms > 1 ? ` · ${escapeHtml(field.formName)}` : ''}</span></button>`;
  }).join('');

  state.exportBlocked = busy || pending > 0 || !batch.forms.length || failed.length > 0;
  if (busy) state.exportMessage = 'You can download once every answer is checked.';
  else if (!batch.forms.length) state.exportMessage = 'Add a new batch to export reviewed fields.';
  else if (failed.length) state.exportMessage = 'Delete failed forms before exporting.';
  else if (pending) state.exportMessage = `Review ${countLabel(pending, 'more field', 'more fields')} to enable downloads.`;
  else state.exportMessage = exportReadyMessage();
  $('#export-people-option').hidden = !batch.people_rows;
  $('#export-names-option').hidden = !batch.whole_names;
  updateExportButtons();

  const field = state.items[state.index];
  const focused = $('#focused-card');
  revokeImageUrls();
  if (busy) {
    focused.innerHTML = '<div class="empty-state"><strong>Reading the handwriting…</strong><p>You can leave this page and come back to it from the workspace.</p></div>';
    return;
  }
  const wrongLayout = !busy && isWrongLayout(batch);
  $('#queue-details').hidden = wrongLayout || !state.items.length;
  $('.export-section').hidden = wrongLayout;
  if (wrongLayout) {
    quality.hidden = true;
    nextField.hidden = true;
    $('#resume-quick').hidden = true;
    renderWrongLayout(batch);
    return;
  }
  const quick = quickCheckForm();
  const quickAvailable = quickCheckForm(true);
  const resumeQuick = $('#resume-quick');
  if (resumeQuick) resumeQuick.hidden = Boolean(quick) || !quickAvailable;
  $('#next-field').hidden = !pending || Boolean(quick);
  if (quick) {
    renderQuickCheck(quick);
    return;
  }
  if (!field) {
    const complete = !state.exportBlocked;
    focused.innerHTML = complete
      ? '<div class="review-card-head"><h2 tabindex="-1">Review complete</h2></div><p class="completion-copy">All required decisions are saved. <a href="#export-title">Go to export options</a>.</p>'
        + `<div class="batch-summary"><p id="batch-summary">${escapeHtml(batchSummary(batch))}</p><button class="review-button control control-outline" id="copy-summary" type="button">Copy summary</button></div><p class="field-help">The summary has counts and time only. It contains no names or answers, and Tally does not send it anywhere.</p>`
      : '<div class="review-card-head"><h2 tabindex="-1">No fields to review</h2></div><p class="completion-copy">Return to the workspace to start another batch.</p>';
    $('#copy-summary')?.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(`Tally batch summary: ${batchSummary(batch)}`);
        toast('Summary copied');
      } catch {
        toast('Copying is blocked in this browser. Select the summary text instead.');
      }
    });
    return;
  }
  const unaligned = field.quality?.alignment?.ok === false;
  const setAside = state.setAside.has(field.id);
  const uncertain = field.status === 'pending' && (unaligned || setAside || !isQuick(field) || !field.value);
  let flagReason = '';
  if (field.status === 'pending') {
    if (unaligned) flagReason = 'This page did not line up automatically. Read the answer from the full scan below.';
    else if (setAside) flagReason = 'Set aside during quick check. Compare carefully against the handwriting.';
    else if (!field.value) flagReason = 'Nothing was read here. Type the answer, or mark blank or illegible.';
    else if (digitNote(field.type, field.value)) flagReason = digitNote(field.type, field.value);
    else if (field.tier !== 'glance' && Number(field.confidence) < 0.6) flagReason = 'Low confidence reading. Check closely against the handwriting.';
    else if (field.tier !== 'glance') flagReason = 'Needs a closer look. Compare the handwriting before confirming.';
  }
  const sourceNote = flagReason || (field.status === 'pending' ? 'Compare the handwriting with what Tally read.' : `Decision saved: ${fieldStatuses[field.status].toLowerCase()}.`);
  const imageMarkup = field.context_url ? imageTag(field.context_url, `Handwritten entry and nearby rows for ${field.label}`) : imageTag(field.image_url, `Original form for ${field.label}`);
  const inputAttributes = `class="value-input${uncertain ? ' uncertain' : ''}" id="value-input" aria-keyshortcuts="Enter" aria-labelledby="value-label review-field-title" aria-describedby="value-help value-error"`;
  // A printed box has two answers. A list keeps the exported values consistent.
  const valueControl = field.type === 'checkbox'
    ? `<select ${inputAttributes}>${['', 'checked', 'unchecked'].map(option => `<option value="${option}"${option === field.value ? ' selected' : ''}>${{'': 'Choose', checked: 'Checked', unchecked: 'Unchecked'}[option]}</option>`).join('')}</select>`
    : `<input ${inputAttributes} value="${escapeHtml(field.value)}" autocomplete="off" spellcheck="false">`;
  focused.innerHTML = `
    <div class="review-card-head">
      <div>
        <p class="context-label">${escapeHtml(field.formName)}</p>
        <h2 id="review-field-title" tabindex="-1">${escapeHtml(field.label)}</h2>
      </div>
      <button class="review-button control control-ghost delete-form-button" type="button" aria-label="Delete ${escapeHtml(field.formName)}">Delete form</button>
    </div>
    <div class="review-inspection">
      <div class="review-source">
        <h3>Source handwriting</h3>
        <div class="context-image">${imageMarkup}</div>
      </div>
      <div class="review-editor">
        <div class="value-block">
          <label id="value-label" for="value-input">What Tally read</label>
          ${valueControl}
          <p class="${uncertain ? 'field-help value-flag' : 'field-help'}" id="value-help">${sourceNote}</p>
          <p class="form-error" id="value-error" role="alert"></p>
        </div>
        <div class="decision-buttons">
          <button class="review-button control control-primary" data-action="confirm" type="button">Confirm value</button>
          <button class="review-button control control-outline" data-action="correct" type="button">Save correction</button>
          <button class="review-button control control-ghost" data-action="blank" type="button" aria-keyshortcuts="Alt+Shift+B">Mark blank</button>
          <button class="review-button control control-ghost" data-action="illegible" type="button" aria-keyshortcuts="Alt+Shift+I">Mark illegible</button>
        </div>
      </div>
      ${field.image_url ? `<details class="full-form-details"><summary>View full form</summary>${imageTag(field.image_url, `Full scan of ${field.formName}`)}</details>` : ''}
    </div>`;
  $('.delete-form-button').addEventListener('click', () => deleteForm(field.formId));
  $$('[data-action]').forEach(button => button.addEventListener('click', () => decide(button.dataset.action)));
  $('#value-input').addEventListener('input', () => {
    $('#value-error').textContent = '';
    $('#value-input').removeAttribute('aria-invalid');
    if (field.status === 'pending') $('#value-help').textContent = digitNote(field.type, $('#value-input').value) || 'Compare the handwriting with what you typed.';
  });
  hydrateProtectedImages(focused);
  void ensureLock(field);
}

function focusCurrentReview() {
  if (state.view !== 'review') return;
  const target = $('#value-input') || $('#focused-card h2') || $('#review-title');
  target.focus({preventScroll: true});
  // Selecting the suggestion lets a correction replace it as soon as typing starts.
  if (target.id === 'value-input' && target.select) target.select();
  const bounds = target.getBoundingClientRect();
  if (bounds.top < 0 || bounds.bottom > window.innerHeight) {
    target.scrollIntoView({block: 'center'});
  }
}

$('#field-queue').addEventListener('click', async event => {
  const button = event.target.closest('[data-index]');
  if (!button || state.saving) return;
  state.index = Number(button.dataset.index);
  state.inspectingField = true;
  if (window.matchMedia('(max-width: 680px)').matches) $('#queue-details').open = false;
  renderReview();
  focusCurrentReview();
  await persistCursor(state.items[state.index]?.id);
});

async function saveDecision(field, value, action) {
  const headers = {'Content-Type': 'application/json', 'X-Tally-Reviewer': 'local-user'};
  if (state.lockToken) headers['X-Tally-Lock-Token'] = state.lockToken;
  const result = await api(`/api/fields/${encodeURIComponent(field.id)}/decision`, {method: 'POST', headers, body: JSON.stringify({action, value})});
  state.lockToken = null;
  state.lockField = null;
  storageRemove(sessionStorage, 'tally-lock');
  if (action !== 'undo') state.lastDecision = field.id;
  toast(result.cleanup_warning || (action === 'undo' ? 'Decision undone' : action === 'correct' ? 'Correction saved' : 'Decision saved'));
}

async function decide(action) {
  if (state.saving) return;
  const field = state.items[state.index];
  const input = $('#value-input');
  if (!field || !input) return;
  const value = input.value;
  if (action === 'confirm' && value !== field.value) action = 'correct';
  if ((action === 'correct' || action === 'confirm') && !value.trim()) {
    $('#value-error').textContent = field.type === 'checkbox'
      ? 'Choose Checked or Unchecked, or mark this field illegible.'
      : 'Enter a value, or mark this field blank or illegible.';
    input.setAttribute('aria-invalid', 'true');
    input.focus();
    return;
  }
  state.saving = true;
  try {
    if (!await ensureLock(field)) return;
    await saveDecision(field, value, action);
    state.batch = await api(`/api/batches/${encodeURIComponent(state.batch.id)}`);
    state.items = allReviewItems();
    state.inspectingField = false;
    state.index = firstPendingIndex(state.items, state.index + 1);
    await persistCursor(state.items[state.index]?.id || null);
    if (state.view === 'review') {
      renderReview();
      focusCurrentReview();
    }
  } catch (error) {
    if (error.status === 409) await recoverFromConflict(field, value);
    else toast(error.message);
  } finally {
    state.saving = false;
  }
}

// Another tab took over this field. Drop the stale lock, show the saved state,
// and keep what was typed if the field still needs a decision.
async function recoverFromConflict(field, typed) {
  state.lockToken = null;
  state.lockField = null;
  storageRemove(sessionStorage, 'tally-lock');
  try {
    state.batch = await api(`/api/batches/${encodeURIComponent(state.batch.id)}`);
    renderReview();
    const input = $('#value-input');
    if (input && state.items[state.index]?.id === field.id && state.items[state.index].status === 'pending') input.value = typed;
    toast('This field was open in another tab. Check it and save again.');
  } catch (error) {
    toast(error.message);
  }
}

function findLastDecision() {
  return state.items.find(item => item.id === state.lastDecision && item.status !== 'pending')
    || state.items.filter(item => item.status !== 'pending').sort((a, b) => String(b.reviewed_at).localeCompare(String(a.reviewed_at)))[0];
}

async function undoLastDecision() {
  if (state.saving) return;
  const field = findLastDecision();
  if (!field) return;
  state.saving = true;
  try {
    if (!await ensureLock(field)) return;
    await saveDecision(field, field.value, 'undo');
    state.lastDecision = null;
    state.batch = await api(`/api/batches/${encodeURIComponent(state.batch.id)}`);
    state.items = allReviewItems();
    state.index = state.items.findIndex(item => item.id === field.id);
    state.setAside.add(field.id);
    state.inspectingField = true;
    await persistCursor(field.id);
    if (state.view === 'review') {
      renderReview();
      focusCurrentReview();
    }
  } catch (error) {
    toast(error.message);
  } finally {
    state.saving = false;
  }
}

function selectFiles(files) {
  const errors = [];
  const supported = /\.(pdf|png|jpe?g|webp)$/i;
  const types = new Set(['application/pdf', 'image/png', 'image/jpeg', 'image/webp']);
  state.files = [...files].filter(file => {
    let reason = '';
    const heic = /\.(heic|heif)$/i.test(file.name);
    if (heic && !state.readsHeic) reason = 'This computer cannot open iPhone HEIC photos. Convert it to JPG first.';
    else if (!heic && (!supported.test(file.name) || (file.type && !types.has(file.type)))) reason = 'Use a PDF or a photo (JPG, PNG, WebP, HEIC).';
    else if (!file.size) reason = 'The file is empty.';
    else if (file.size > 15 * 1024 * 1024) reason = 'The file exceeds 15 MB.';
    if (reason) errors.push(`${file.name}: ${reason}`);
    return !reason;
  });
  $('#upload-error').textContent = errors.length ? `Files skipped: ${errors.join(' ')}` : '';
  $('#file-input').setAttribute('aria-invalid', String(Boolean(errors.length)));
  renderFiles();
}

$('#file-input').addEventListener('change', event => selectFiles(event.target.files));
$('#retry-setup').addEventListener('click', async () => {
  if (await loadHealth()) {
    await loadSamples();
    await loadLayouts().catch(error => toast(error.message));
    if (initialBatchId && new URLSearchParams(location.search).has('batch_id')) openBatch(initialBatchId);
    else loadBatches();
  }
});
$('#use-sample').addEventListener('click', useSampleForm);
$('#dropzone').addEventListener('dragover', event => { event.preventDefault(); $('#dropzone').classList.add('dragover'); });
$('#dropzone').addEventListener('dragleave', () => $('#dropzone').classList.remove('dragover'));
$('#dropzone').addEventListener('drop', event => { event.preventDefault(); $('#dropzone').classList.remove('dragover'); selectFiles(event.dataTransfer.files); });
async function submitBatch(sample) {
  const files = sample?.files || state.files;
  if (state.uploading || !files.length) return;
  state.uploading = true;
  const button = $('#start-button');
  const sampleButton = $('#use-sample');
  syncActionStates();
  button.querySelector('span').textContent = 'Reading…';
  setSampleButtonLabel(sampleButton, 'Reading…');
  const errorStatus = $(sample ? '#local-readiness' : '#upload-error');
  errorStatus.textContent = '';
  const data = new FormData();
  files.forEach(file => data.append('files', file));
  data.append('template_id', sample?.template || $('#template').value);
  data.append('batch_name', sample?.name || $('#batch-name').value.trim());
  data.append('retention', sample?.retention || 'delete_after_review');
  try {
    const batch = await api('/api/batches', {method: 'POST', body: data});
    if (!sample) {
      state.files = [];
      $('#file-input').value = '';
      $('#file-input').removeAttribute('aria-invalid');
      $('#batch-name').value = '';
    }
    beginReview(batch);
  } catch (error) {
    errorStatus.textContent = error.message;
    errorStatus.classList.add('warning');
  } finally {
    button.querySelector('span').textContent = 'Read these forms';
    state.uploading = false;
    renderFiles();
    syncActionStates();
    setSampleButtonLabel(sampleButton, 'Run selected sample');
  }
}

$('#upload-form').addEventListener('submit', event => {
  event.preventDefault();
  if (!state.sampling) submitBatch();
});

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
  loadHealth();
  loadLayouts().catch(error => toast(error.message));
  if (state.view === 'work' && initialBatchId && new URLSearchParams(location.search).has('batch_id')) openBatch(initialBatchId);
  else if (state.view === 'work') loadBatches();
});
$('#back-button').addEventListener('click', () => goToWorkspaceView('work'));
$('#undo-decision').addEventListener('click', undoLastDecision);
$('#resume-quick')?.addEventListener('click', () => {
  state.inspectingField = false;
  state.quickSkippedForms.clear();
  renderReview();
  focusCurrentReview();
});
$('#next-field').addEventListener('click', () => moveToNextPending(state.index + 1));
$('#queue-details').open = !window.matchMedia('(max-width: 680px)').matches;

document.addEventListener('keydown', event => {
  if (state.view !== 'review' || document.querySelector('dialog[open]')) return;
  if (event.key === 'Enter' && event.target.id === 'value-input' && !event.isComposing) {
    event.preventDefault();
    decide('confirm');
    return;
  }
  if (!event.altKey || !event.shiftKey || event.metaKey || event.ctrlKey) return;
  if (event.code === 'KeyN') {
    event.preventDefault();
    moveToNextPending(state.index + 1);
  }
  if (event.code === 'KeyU') {
    event.preventDefault();
    undoLastDecision();
  }
  if (event.code === 'KeyB' || event.code === 'KeyI') {
    event.preventDefault();
    decide(event.code === 'KeyB' ? 'blank' : 'illegible');
  }
});

async function initializeWorkspace() {
  syncActionStates();
  const ready = await loadHealth();
  if (ready) await loadSamples();
  if (ready) await loadLayouts().catch(error => toast(error.message));
  if (initialBatchId && ready) openBatch(initialBatchId);
  else if (pageParams.get('view') === 'review') { renderReview(); showView('review'); }
  else if (ready) loadBatches();
  else {
    $('#sample-picker-list').textContent = 'Practice forms need Tally running on your computer. Try the browser demo to test quick check without installing anything.';
    $('#batch-list').setAttribute('aria-busy', 'false');
    $('#batch-list').innerHTML = '<p class="empty-state">Start ./dev.sh on your computer to upload and review batches.</p>';
  }
}
document.head.append(Object.assign(document.createElement('script'), {src: '/layouts.js'}));
initializeWorkspace();
