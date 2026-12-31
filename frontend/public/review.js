// The review screen. Loaded by app.js, whose helpers ($, api, state, toast) it uses.
//
// One sheet is on screen at a time, cut into strips of the real page. Under each piece
// of handwriting is a box with what Tally read. Answers are saved a sheet at a time, in
// the background, so the next sheet can appear at once.
const review = (() => {
  const LETTER = 1100;        // long side of a letter page in template pixels
  const SMALLEST_SCALE = 0.85; // below this, handwriting is too small to check
  const COMFORTABLE = 1.1;
  const LARGEST_SCALE = 1.5;
  const AHEAD = 2;            // sheets fetched before they are needed
  const POLL = 800;
  const READ = new Set(['ready', 'quality_warning']);

  const sessions = new Map(); // batch id -> everything known about that batch, kept while the page is open
  const cuts = new Map();     // layout id -> light grey copy of a page, for cutting between lines of print
  let session = null;         // the batch on screen
  let view = null;            // the sheet on screen
  let openRequest = 0;
  let pollTimer = null;
  let stack = [];             // batches made from one mixed upload

  const stage = $('#sheet-stage');
  const foot = $('#review-foot');
  const save = $('#save-sheet');
  const coarse = window.matchMedia('(pointer: coarse)');
  const pause = ms => new Promise(resolve => { window.setTimeout(resolve, ms); });
  const node = (tag, props = {}, ...children) => {
    const made = Object.assign(document.createElement(tag), props);
    made.append(...children);
    return made;
  };

  // Answers ------------------------------------------------------------------

  // A missing or extra digit is easy to miss by eye. This never blocks an answer:
  // people do write short numbers, and the file should say what the paper says.
  function digitNote(type, value) {
    const digits = String(value || '').replace(/\D/g, '').length;
    if (!digits) return '';
    if (type === 'zip' && digits !== 5 && digits !== 9) return `ZIP codes have 5 digits. This has ${digits}.`;
    if (type === 'phone' && ![7, 10, 11].includes(digits)) return `Phone numbers have 7 or 10 digits. This has ${digits}.`;
    return '';
  }

  // The same rule as eval/layouts.py: "Phone (row 3)" or "3: Phone" on two or more rows.
  function sharedFields(form) {
    const rows = new Map();
    const cells = form.fields.map(field => {
      const label = field.label.trim().replace(/\s+/g, ' ');
      const found = label.match(/^(.+?) \(row (\d{1,3})\)$/i) || label.match(/^#?(\d{1,3})[.)]?: (.+)$/);
      if (!found) return null;
      const byRow = /\(row/i.test(label);
      const [row, column] = byRow ? [found[2], found[1]] : [found[1], found[2]];
      const key = column.toLowerCase();
      rows.set(key, (rows.get(key) || new Set()).add(row));
      return key;
    });
    if (![...rows.values()].some(set => set.size > 1)) return new Set();
    return new Set(form.fields.filter((_, index) => !cells[index] || rows.get(cells[index]).size < 2).map(field => field.id));
  }

  const savedText = field => (field.status === 'illegible' ? '' : field.value || '');
  const freshAnswer = field => ({text: savedText(field), done: false, illegible: field.status === 'illegible'});

  function workFor(target, form) {
    if (!target.work.has(form.id)) target.work.set(form.id, {answers: new Map(), history: []});
    const work = target.work.get(form.id);
    for (const field of form.fields) if (!work.answers.has(field.id)) work.answers.set(field.id, freshAnswer(field));
    return work;
  }

  function isUnsure(target, form, field) {
    return field.status === 'pending'
      && (field.tier !== 'glance' || !form.aligned || target.recheck.has(field.id) || Boolean(digitNote(field.type, field.value)));
  }

  const isChanged = (field, answer) => answer.text.trim() !== savedText(field).trim() || answer.illegible !== (field.status === 'illegible');
  const answerOf = field => view.work.answers.get(field.id);
  const needsAnswer = field => isUnsure(session, view.form, field) && !answerOf(field).done;
  const unsureLeft = () => (view ? view.fields.filter(needsAnswer) : []);

  function decisionFor(field, answer) {
    const base = {id: field.id, seen: field.value || ''};
    if (answer.illegible) return {...base, action: 'illegible', value: ''};
    const text = answer.text.trim();
    if (!text) return {...base, action: 'blank', value: ''};
    return {...base, action: field.status === 'pending' && text === (field.value || '').trim() ? 'confirm' : 'correct', value: text};
  }

  // Every unsure value goes in `decisions` because someone acted on it. `glanced` holds
  // the sure ones, which were on screen beside their handwriting when the sheet was saved.
  function payloadFor(target, form, work) {
    const decisions = [];
    const glanced = [];
    for (const field of form.fields) {
      const answer = work.answers.get(field.id);
      const changed = isChanged(field, answer);
      if (field.status !== 'pending') {
        if (changed) decisions.push(decisionFor(field, answer));
      } else if (changed || isUnsure(target, form, field)) {
        decisions.push(decisionFor(field, answer));
      } else {
        glanced.push({id: field.id, seen: field.value || ''});
      }
    }
    return {decisions, glanced};
  }

  // Suggestions --------------------------------------------------------------

  // "Name (row 3)" and "Name (row 4)" are the same question.
  const question = field => field.label.trim().toLowerCase().replace(/\s+/g, ' ').replace(/ \(row \d+\)$/, '').replace(/^#?\d{1,3}[.)]?: /, '');
  const REPEATS = new Set(['name', 'text', 'address', 'email', 'zip', 'date']); // answers people give again

  // Answers already checked for the same question, most common first.
  function earlierAnswers(field) {
    if (!REPEATS.has(field.type)) return [];
    const asked = question(field);
    const counts = new Map();
    const add = text => { if (text) counts.set(text, (counts.get(text) || 0) + 1); };
    for (const form of session.forms.values()) {
      if (form.id === view.form.id) continue;
      for (const other of form.fields) if (['confirm', 'correct'].includes(other.status) && question(other) === asked) add(savedText(other).trim());
    }
    for (const other of view.fields) if (other.id !== field.id && question(other) === asked && answerOf(other).done) add(answerOf(other).text.trim());
    return [...counts].sort((left, right) => right[1] - left[1]).map(([text]) => text);
  }

  function editsBetween(left, right) {
    let row = Array.from({length: right.length + 1}, (_, index) => index);
    for (let i = 1; i <= left.length; i += 1) {
      const next = [i];
      for (let j = 1; j <= right.length; j += 1) next.push(Math.min(next[j - 1] + 1, row[j] + 1, row[j - 1] + (left[i - 1] !== right[j - 1])));
      row = next;
    }
    return row[right.length];
  }

  // Up to three answers to pick from. An answer checked on an earlier sheet comes before
  // Tally's other readings, because people, towns, and dates come up again.
  function suggestionsFor(field) {
    const options = field.options || [];
    if (field.type === 'checkbox') return options.slice(0, 3);
    const text = answerOf(field).text.trim();
    const lower = text.toLowerCase();
    const known = earlierAnswers(field);
    let found;
    if (view.typing === field.id) {
      found = lower ? [...known, ...options].filter(option => option.toLowerCase().startsWith(lower)) : [...known, ...options];
    } else {
      const most = ['zip', 'date'].includes(field.type) ? 1 : Math.floor(text.length / 3);
      const close = known.map(option => [option, editsBetween(lower, option.toLowerCase())]).filter(([, edits]) => edits <= most);
      found = [...close.sort((left, right) => left[1] - right[1]).map(([option]) => option), ...options];
    }
    return [...new Set(found)].filter(option => option !== text).slice(0, 3);
  }

  // Loading ------------------------------------------------------------------

  function newSession(batch) {
    return {
      id: batch.id, batch, sheets: [], forms: new Map(), loading: new Map(), pages: new Map(), work: new Map(),
      queue: [], draining: false, wake: null, stalled: '', problems: new Map(), recheck: new Set(), saved: [],
      repeats: new Map(), repeating: Promise.resolve(), current: null, typeByHand: false, match: null, uploadNote: '',
    };
  }

  // `asked` is when the server was asked. A sheet saved since then keeps its newer count.
  function takeBatch(target, batch, asked = Infinity) {
    const {forms, ...brief} = batch;
    const newer = new Map(target.sheets.filter(sheet => sheet.savedAt > asked).map(sheet => [sheet.id, sheet]));
    target.batch = {...target.batch, ...brief};
    if (forms) {
      target.sheets = forms.map(form => ({
        id: form.id, filename: form.filename, status: form.status,
        field_count: form.fields ? form.fields.length : form.field_count,
        pending: form.fields ? form.fields.filter(field => field.status === 'pending').length : form.pending,
        ...(newer.has(form.id) ? {pending: newer.get(form.id).pending, savedAt: newer.get(form.id).savedAt} : {}),
      }));
    }
    if (session === target) state.batch = target.batch;
  }

  const queued = (target, id) => target.queue.some(job => job.formId === id);

  function sheetState(target, sheet) {
    if (target.problems.has(sheet.id)) return 'problem';
    if (sheet.status === 'error' || (READ.has(sheet.status) && !sheet.field_count)) return 'failed';
    if (!READ.has(sheet.status)) return 'reading';
    if (queued(target, sheet.id) || !sheet.pending) return 'done';
    return 'todo';
  }

  const isReading = target => target.batch.status === 'processing';

  async function loadForm(target, id) {
    await target.repeating;
    if (target.forms.has(id)) return target.forms.get(id);
    if (!target.loading.has(id)) {
      target.loading.set(id, api(`/api/forms/${encodeURIComponent(id)}`).then(form => {
        target.forms.set(id, form);
        return form;
      }).finally(() => target.loading.delete(id)));
    }
    return target.loading.get(id);
  }

  // One request per sheet. The page is decoded here, before anyone looks at it.
  function loadPage(target, form) {
    if (!form.page_url) return Promise.resolve(null);
    if (!target.pages.has(form.id)) {
      const page = (async () => {
        const response = await localFetch(form.page_url, {headers: withAuthHeaders()}, 30000);
        if (!response.ok) throw Object.assign(new Error('Tally could not open this page.'), {status: response.status});
        const bitmap = await createImageBitmap(await response.blob());
        return {bitmap, light: form.aligned ? lightOf(bitmap) : null};
      })();
      page.catch(() => { if (target.pages.get(form.id) === page) target.pages.delete(form.id); });
      target.pages.set(form.id, page);
    }
    return target.pages.get(form.id);
  }

  function loadAhead(target) {
    const at = target.sheets.findIndex(sheet => sheet.id === target.current);
    const rest = [...target.sheets.slice(at + 1), ...target.sheets.slice(0, Math.max(at, 0))];
    const next = rest.filter(sheet => ['todo', 'problem'].includes(sheetState(target, sheet))).slice(0, AHEAD);
    const keep = new Set([target.current, target.saved.at(-1), ...next.map(sheet => sheet.id)]);
    for (const [id, page] of target.pages) {
      if (keep.has(id)) continue;
      target.pages.delete(id);
      page.then(({bitmap}) => bitmap.close(), () => {});
    }
    (async () => {
      for (const sheet of next) await loadPage(target, await loadForm(target, sheet.id));
    })().catch(() => { /* the sheet reports its own problem when it opens */ });
  }

  async function poll() {
    window.clearTimeout(pollTimer);
    const target = session;
    if (!target || state.view !== 'review' || !isReading(target)) return;
    try {
      const asked = performance.now();
      const progress = await api(`/api/batches/${encodeURIComponent(target.id)}/progress`);
      if (session !== target) return;
      takeBatch(target, progress, asked);
      if (view) loadAhead(target);
      else await goToNext();
      renderBar();
      renderNotices();
    } catch (error) {
      if (error.status === 404) { leaveMissing(); return; }
    }
    if (session === target) pollTimer = window.setTimeout(poll, POLL);
  }

  function leaveMissing() {
    if (session) sessions.delete(session.id);
    goToWorkspaceView('work');
    toast('This batch is no longer here. Upload the scans again.');
  }

  // Strips -------------------------------------------------------------------

  // Fields that sit side by side on the paper share a band. Their boxes go under it.
  function bandsOf(fields, unit) {
    const box = field => ({top: field.bbox[1], bottom: field.bbox[1] + field.bbox[3], height: field.bbox[3]});
    const sideBySide = (a, b) => {
      const small = Math.min(a.height, b.height);
      const overlap = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
      return overlap >= small * 0.5 && Math.abs(a.bottom - b.bottom) <= Math.max(small * 0.5, 22 * unit);
    };
    const bands = [];
    const byBottom = [...fields].sort((a, b) => box(a).bottom - box(b).bottom || a.bbox[0] - b.bbox[0]);
    for (const field of byBottom) {
      const band = bands.slice(-3).find(candidate => candidate.every(other => sideBySide(box(field), box(other))));
      if (band) band.push(field);
      else bands.push([field]);
    }
    return bands.map(members => ({
      fields: members.sort((a, b) => a.bbox[0] - b.bbox[0] || a.bbox[1] - b.bbox[1]),
      top: Math.min(...members.map(field => field.bbox[1])),
      bottom: Math.max(...members.map(field => field.bbox[1] + field.bbox[3])),
    })).sort((a, b) => a.bottom - b.bottom);
  }

  // Phone photos are darker on one side. This is the light on the page, upside down: drawn
  // over a strip with color-dodge it divides the shadow out and leaves the ink as dark,
  // next to the paper, as it was. Places darker than any shadow stay dark.
  function lightOf(bitmap) {
    const width = 288;
    const height = Math.round(width * bitmap.height / bitmap.width);
    const block = 12;
    const context = node('canvas', {width, height}).getContext('2d', {willReadFrequently: true});
    context.drawImage(bitmap, 0, 0, width, height);
    const {data} = context.getImageData(0, 0, width, height);
    const [columns, rows] = [width / block, Math.ceil(height / block)];
    const light = node('canvas', {width: columns + 2, height: rows + 2}); // one spare cell all round, so the edges stay smooth
    const paint = light.getContext('2d');
    for (let cellY = 0; cellY < light.height; cellY += 1) {
      for (let cellX = 0; cellX < light.width; cellX += 1) {
        const x = Math.min(columns - 1, Math.max(0, cellX - 1));
        const y = Math.min(rows - 1, Math.max(0, cellY - 1));
        let brightest = 110;
        for (let row = y * block; row < Math.min(height, (y + 1) * block); row += 1) {
          for (let column = x * block; column < (x + 1) * block; column += 1) brightest = Math.max(brightest, data[(row * width + column) * 4 + 1]);
        }
        const dark = 255 - brightest;
        paint.fillStyle = `rgb(${dark},${dark},${dark})`;
        paint.fillRect(cellX, cellY, 1, 1);
      }
    }
    return light;
  }

  // A small grey copy of the page. Sheets of one form line up, so the first page read
  // decides where every sheet is cut and nothing moves between sheets.
  function keepCuts(form, bitmap) {
    const key = session.batch.template_id;
    if (cuts.has(key) || !form.aligned) return;
    const width = 400;
    const height = Math.round(width * bitmap.height / bitmap.width);
    const context = node('canvas', {width, height}).getContext('2d', {willReadFrequently: true});
    context.drawImage(bitmap, 0, 0, width, height);
    const {data} = context.getImageData(0, 0, width, height);
    cuts.set(key, {width, height, grey: Uint8Array.from({length: width * height}, (_, i) => data[i * 4 + 1])});
  }

  // The emptiest line of the page between two heights, so a strip never slices a label.
  function quietLine(low, high, left, right, prefer) {
    const page = cuts.get(session.batch.template_id);
    if (!page || high <= low) return prefer;
    const [pageWidth, pageHeight] = view.form.page_size;
    const [x0, x1] = [Math.floor(left / pageWidth * page.width), Math.ceil(right / pageWidth * page.width)];
    let best = prefer;
    let least = Infinity;
    for (let row = Math.max(0, Math.floor(low / pageHeight * page.height)); row <= Math.min(page.height - 1, high / pageHeight * page.height); row += 1) {
      let ink = 0;
      for (let x = x0; x < x1; x += 1) ink += Math.max(0, 225 - page.grey[row * page.width + x]);
      const y = (row + 0.5) / page.height * pageHeight;
      const cost = ink + Math.abs(y - prefer) * 0.5;
      if (cost < least) { least = cost; best = y; }
    }
    return best;
  }

  function sizes() {
    return {row: coarse.matches ? 44 : 30, gap: 6};
  }

  function roomFor(field) {
    if (field.type === 'checkbox') return 30;
    const shortest = {integer: 44, zip: 84, date: 84, phone: 116, yes_no: 44}[field.type] || 96;
    return shortest;
  }

  // Keep every box under its handwriting. Neighbours that would collide are nudged a
  // little, and if that is not enough the crowd is dealt into rows.
  function placeBoxes(fields, left, scale, width) {
    const gap = 6;
    const boxes = fields.map(field => {
      const paper = {left: (field.bbox[0] - left) * scale, width: field.bbox[2] * scale};
      const need = Math.min(width, Math.max(paper.width, roomFor(field)));
      return {field, want: Math.min(Math.max(0, paper.left), width - need), width: need, row: 0};
    });
    let edge = 0;
    for (const box of boxes) { box.left = Math.max(box.want, edge); edge = box.left + box.width + gap; }
    edge = width;
    for (const box of [...boxes].reverse()) { box.left = Math.min(box.left, edge - box.width); edge = box.left - gap; }
    if (boxes[0].left < 0 || boxes.some(box => Math.abs(box.left - box.want) > 28)) {
      const rows = [];
      for (const box of boxes) {
        let row = rows.findIndex(end => box.want >= end + gap);
        if (row < 0) row = rows.length;
        rows[row] = box.want + box.width;
        Object.assign(box, {left: box.want, row});
      }
    }
    return {boxes, rows: Math.max(...boxes.map(box => box.row)) + 1};
  }

  // Everything needed to draw the sheet at this window size, in screen pixels.
  function arrange() {
    const {form, bands} = view;
    const [pageWidth, pageHeight] = form.page_size;
    const unit = Math.max(pageWidth, pageHeight) / LETTER;
    const margin = 20 * unit;
    const width = stage.clientWidth;
    const {row, gap} = sizes();
    const reach = fields => [
      Math.max(0, Math.min(...fields.map(field => field.bbox[0])) - margin),
      Math.min(pageWidth, Math.max(...fields.map(field => field.bbox[0] + field.bbox[2])) + margin),
    ];
    const [allLeft, allRight] = reach(form.fields);
    let floor = 0;
    const cutBands = bands.map(band => {
      const top = quietLine(Math.max(floor, band.top - 24 * unit), Math.max(floor, band.top - 16 * unit), allLeft, allRight, Math.max(floor, band.top - 18 * unit));
      const next = bands.find(other => other.top > band.bottom);
      const limit = Math.min(pageHeight, next ? Math.max(band.bottom + 2 * unit, next.top - 16 * unit) : pageHeight);
      const bottom = quietLine(band.bottom + 2 * unit, Math.min(limit, band.bottom + 8 * unit), allLeft, allRight, Math.min(limit, band.bottom + 5 * unit));
      floor = bottom;
      return {...band, top: Math.min(top, band.top), bottom: Math.max(bottom, band.bottom)};
    });
    const across = width / (allRight - allLeft);
    const parts = [];
    let sheetWidth = width;
    if (across * unit >= SMALLEST_SCALE) {
      const paper = cutBands.reduce((sum, band) => sum + band.bottom - band.top, 0);
      const room = window.innerHeight - stage.offsetTop - foot.offsetHeight - 56;
      const fits = (room - cutBands.length * (row + gap)) / paper;
      const scale = Math.min(across, (fits * unit >= SMALLEST_SCALE ? Math.min(fits * unit, LARGEST_SCALE) : COMFORTABLE) / unit);
      sheetWidth = Math.round((allRight - allLeft) * scale);
      for (const band of cutBands) parts.push({...band, scale, left: allLeft, clip: pageWidth, pieces: [allLeft]});
    } else {
      // Not enough width for the whole page across. Show neighbours in smaller groups,
      // and fold a long line of writing onto a second strip.
      const readable = 1 / unit;
      for (const band of cutBands) {
        let group = [];
        let prevEnd = 0;
        const close = nextLeft => {
          if (!group.length) return;
          const [rawLeft, right] = reach(group);
          const firstLeft = Math.min(...group.map(field => field.bbox[0]));
          const left = prevEnd && prevEnd + 4 * unit < firstLeft ? Math.max(rawLeft, prevEnd + 4 * unit) : rawLeft;
          const boxEnd = Math.max(...group.map(field => field.bbox[0] + field.bbox[2]));
          const clip = nextLeft !== undefined ? Math.max(boxEnd, Math.min(nextLeft - 4 * unit, pageWidth)) : pageWidth;
          const scale = Math.max(Math.min(width / (right - left), 1.15 / unit), 0.6 * readable);
          const shown = width / scale;
          const start = Math.max(0, left);
          const pieces = [start];
          while (pieces.at(-1) + shown < right - 1) pieces.push(Math.min(pieces.at(-1) + shown * 0.88, Math.max(0, right - shown)));
          parts.push({...band, fields: group, scale, left: start, clip, pieces});
          prevEnd = boxEnd;
          group = [];
        };
        for (const field of band.fields) {
          const [left, right] = reach([...group, field]);
          if (group.length && (right - left) * readable > width) close(field.bbox[0]);
          group.push(field);
        }
        close();
      }
    }
    for (const part of parts) Object.assign(part, placeBoxes(part.fields, part.left, part.scale, sheetWidth));
    return {width: sheetWidth, parts, shape: parts.map(part => `${part.fields.map(field => field.id)}/${part.pieces.length}`).join('|')};
  }

  // Drawing the sheet --------------------------------------------------------

  function makeBox(field) {
    const id = `answer-${view.form.fields.indexOf(field)}`;
    const note = node('span', {className: 'sr-only', id: `${id}-note`});
    const mark = node('span', {className: 'box-mark'});
    mark.setAttribute('aria-hidden', 'true');
    const box = node('div', {className: 'box'});
    let control;
    if (field.type === 'checkbox') {
      control = node('button', {type: 'button', id, className: 'box-check'}, node('span', {className: 'cb'}), node('span', {className: 'box-word'}));
      control.setAttribute('role', 'checkbox');
    } else {
      control = node('input', {type: 'text', id, className: 'box-text', autocomplete: 'off', spellcheck: false});
      control.setAttribute('enterkeyhint', 'next');
      control.setAttribute('autocapitalize', 'off');
      if (['zip', 'integer'].includes(field.type)) control.inputMode = 'numeric';
      if (field.type === 'phone') control.inputMode = 'tel';
    }
    control.dataset.field = field.id;
    control.setAttribute('aria-label', field.label);
    control.setAttribute('aria-describedby', note.id);
    box.append(control, mark, note);
    return {box, control, note};
  }

  function paintBox(field) {
    const {box, control, note} = view.boxes.get(field.id);
    const answer = answerOf(field);
    const unsure = needsAnswer(field);
    const accepted = !unsure && (answer.done || field.status !== 'pending' || isChanged(field, answer));
    box.classList.toggle('unsure', unsure);
    box.classList.toggle('accepted', accepted);
    box.classList.toggle('illegible', answer.illegible);
    if (field.type === 'checkbox') {
      const known = ['checked', 'unchecked'].includes(answer.text);
      control.setAttribute('aria-checked', known ? String(answer.text === 'checked') : 'mixed');
      control.firstElementChild.classList.toggle('on', answer.text === 'checked');
      control.lastElementChild.textContent = answer.illegible ? 'Can’t read' : known ? (answer.text === 'checked' ? 'Checked' : 'Not checked') : 'Checked or not?';
    } else {
      if (control.value !== answer.text) control.value = answer.text;
      control.placeholder = answer.illegible ? 'Can’t read' : 'Blank';
    }
    const parts = [];
    if (unsure) parts.push('Not sure.');
    if (answer.illegible) parts.push('Marked as can’t read.');
    const digits = digitNote(field.type, answer.text);
    if (digits) parts.push(digits);
    const suggested = unsure ? suggestionsFor(field) : [];
    if (suggested.length) parts.push(`Suggestions: ${suggested.map((option, index) => `${index + 1}, ${option}`).join('; ')}.`);
    note.textContent = parts.join(' ');
  }

  // Sheets that lined up: strips of the page with boxes under them.
  function drawBands() {
    const plan = arrange();
    const rebuild = view.shape !== plan.shape;
    const {row, gap} = sizes();
    if (rebuild) {
      const focused = document.activeElement?.dataset?.field;
      view.shape = plan.shape;
      view.sheet = node('div', {className: 'sheet'});
      view.spot = node('span', {className: 'spot', hidden: true});
      view.strips = plan.parts.map(part => {
        const strips = part.pieces.map(() => node('canvas', {className: 'strip'}));
        strips.forEach(canvas => canvas.setAttribute('aria-hidden', 'true'));
        const boxes = node('div', {className: 'boxes'});
        boxes.append(...part.boxes.map(({field}) => view.boxes.get(field.id).box));
        const paper = node('div', {className: 'paper'}, ...strips);
        const band = node('div', {className: 'band'}, paper, boxes);
        view.sheet.append(band);
        return {band, paper, strips, boxes, seenTop: false, seenBottom: false};
      });
      stage.replaceChildren(view.sheet);
      if (focused && view.boxes.has(focused)) view.boxes.get(focused).control.focus({preventScroll: true});
    }
    view.plan = plan;
    view.sheet.style.width = `${plan.width}px`;
    const density = Math.min(window.devicePixelRatio || 1, 2);
    plan.parts.forEach((part, index) => {
      const {strips, boxes} = view.strips[index];
      const height = Math.round((part.bottom - part.top) * part.scale);
      strips.forEach((canvas, piece) => {
        canvas.style.height = `${height}px`;
        canvas.width = Math.round(plan.width * density);
        canvas.height = Math.round(height * density);
        if (!view.bitmap) return;
        const context = canvas.getContext('2d');
        const zoom = view.bitmap.width / view.form.page_size[0];
        context.imageSmoothingQuality = 'high';
        const maxW = (part.clip ?? view.form.page_size[0]) - part.pieces[piece];
        const sourceW = Math.min(plan.width / part.scale, Math.max(1, maxW));
        const drawW = Math.round(sourceW * part.scale * density);
        const from = [part.pieces[piece], part.top, sourceW, part.bottom - part.top];
        context.drawImage(view.bitmap, ...from.map(value => value * zoom), 0, 0, drawW, canvas.height);
        const patch = (view.light.width - 2) / view.form.page_size[0];
        context.globalCompositeOperation = 'color-dodge';
        context.drawImage(view.light, ...from.map((value, index) => value * patch + (index < 2 ? 1 : 0)), 0, 0, drawW, canvas.height);
      });
      boxes.style.height = `${part.rows * (row + 4) - 4 + gap}px`;
      for (const {field, left, width, row: line} of part.boxes) {
        const {box} = view.boxes.get(field.id);
        const after = part.boxes.filter(other => other.row === line && other.left > left).map(other => other.left - 6);
        const free = Math.min(...after, plan.width) - left;
        view.rooms.set(field.id, {left, width, free, top: line * (row + 4), full: plan.width - left, part: index});
        fitBox(field);
        box.classList.toggle('narrow', width < 64);
      }
    });
    moveSpot();
  }

  // A box is as wide as the line on the paper. It takes free space beside it when the
  // answer is longer, and while someone types it may cover its neighbour, like a cell.
  function fitBox(field) {
    const room = view.rooms.get(field.id);
    if (!room) return;
    const {box, control} = view.boxes.get(field.id);
    const answer = answerOf(field);
    const needed = field.type === 'checkbox' ? 0 : answer.text.length * 10 + 30;
    const typing = document.activeElement === control;
    const limit = typing ? room.full : room.free;
    const width = Math.max(room.width, Math.min(limit, needed));
    box.classList.toggle('spilling', typing && width > room.free);
    Object.assign(box.style, {left: `${room.left}px`, top: `${room.top}px`, width: `${width}px`});
  }

  // Outline the handwriting that belongs to the box being edited.
  function moveSpot() {
    if (!view?.spot) return;
    const field = view.fields.find(item => item.id === document.activeElement?.dataset?.field);
    const room = field && view.rooms.get(field.id);
    view.spot.hidden = !room || view.plan.parts[room.part].pieces.length > 1;
    if (view.spot.hidden) return;
    const part = view.plan.parts[room.part];
    const [x, y, w, h] = field.bbox;
    Object.assign(view.spot.style, {
      left: `${(x - part.left) * part.scale}px`, top: `${(y - part.top) * part.scale}px`, width: `${w * part.scale}px`, height: `${h * part.scale}px`,
    });
    view.strips[room.part].paper.append(view.spot);
  }

  // A page that did not line up has no boxes to cut, so it is shown whole.
  function drawPhoto() {
    if (!view.sheet) {
      const list = node('div', {className: 'answer-list'}, ...view.fields.map(field => {
        const label = node('span', {className: 'answer-label', textContent: field.label});
        label.setAttribute('aria-hidden', 'true');
        return node('div', {className: 'answer-row'}, label, view.boxes.get(field.id).box);
      }));
      view.sheet = node('div', {className: 'photo-sheet'});
      if (view.form.page_url) {
        view.photo = node('canvas', {className: 'photo'});
        view.photo.setAttribute('role', 'img');
        view.photo.setAttribute('aria-label', `Photo of ${view.form.filename}`);
        const zoom = node('button', {type: 'button', className: 'text-button photo-zoom', textContent: 'Zoom in'});
        const scroller = node('div', {className: 'photo-scroll', tabIndex: 0}, view.photo);
        scroller.setAttribute('role', 'region');
        scroller.setAttribute('aria-label', 'Page');
        zoom.addEventListener('click', () => {
          zoom.textContent = scroller.classList.toggle('zoomed') ? 'Zoom out' : 'Zoom in';
        });
        view.sheet.append(node('div', {className: 'photo-side'}, scroller, zoom));
      }
      view.sheet.classList.toggle('no-photo', !view.form.page_url);
      view.sheet.append(list);
      stage.replaceChildren(view.sheet);
    }
    if (view.photo && view.bitmap) {
      view.photo.width = view.bitmap.width;
      view.photo.height = view.bitmap.height;
      view.photo.getContext('2d').drawImage(view.bitmap, 0, 0);
    }
  }

  const usesStrips = form => form.aligned && Boolean(form.page_url) && form.fields.every(field => field.bbox?.length === 4);
  const draw = () => (usesStrips(view.form) ? drawBands() : drawPhoto());

  // Nothing can be approved before its handwriting has been on screen. This notes which
  // strips have been, and the save button asks for the rest.
  function noteSeen() {
    if (!view?.drawn || !view.strips) return;
    const top = $('#review-bar').getBoundingClientRect().bottom;
    const bottom = foot.getBoundingClientRect().top;
    for (const strip of view.strips) {
      const bounds = strip.paper.getBoundingClientRect();
      if (bounds.top >= top - 6 && bounds.top < bottom - 12) strip.seenTop = true;
      if (bounds.bottom <= bottom + 6 && bounds.bottom > top + 12) strip.seenBottom = true;
    }
  }

  function unseenStrip() {
    if (!view.strips) return null;
    return view.strips.find((strip, index) => !(strip.seenTop && strip.seenBottom)
      && view.plan.parts[index].fields.some(field => field.status === 'pending')) || null;
  }

  function placeTray() {
    if (!view?.tray?.isConnected) return;
    view.tray.classList.remove('above');
    if (view.tray.getBoundingClientRect().bottom > foot.getBoundingClientRect().top - 4) view.tray.classList.add('above');
  }

  function keepInView(field) {
    const {box} = view.boxes.get(field.id);
    const around = (box.closest('.band') || box).getBoundingClientRect();
    const top = $('#review-bar').getBoundingClientRect().bottom + 8;
    const bottom = foot.getBoundingClientRect().top - (view.tray?.isConnected ? view.tray.offsetHeight + 8 : 8);
    let move = 0;
    if (around.bottom > bottom) move = around.bottom - bottom;
    if (around.top - move < top) move = around.top - top;
    if (move) window.scrollBy({top: move, behavior: 'instant'});
    placeTray();
    noteSeen();
  }

  // Choices beside the focused box -------------------------------------------

  function trayButton(label, onPick, {keys, className} = {}) {
    const button = node('button', {type: 'button', className: `tray-choice ${className || ''}`.trim(), textContent: label, tabIndex: -1});
    if (keys) button.setAttribute('aria-keyshortcuts', keys);
    button.addEventListener('pointerdown', event => event.preventDefault()); // keep the focus in the box
    button.addEventListener('click', onPick);
    return button;
  }

  function renderTray(field, {keepSuggestions = false} = {}) {
    view.tray?.remove();
    if (!field || !view.drawn) return;
    const answer = answerOf(field);
    const choices = [];
    const digits = digitNote(field.type, answer.text);
    if (digits) choices.push(node('span', {className: 'tray-note', textContent: digits}));
    const undecided = field.type === 'checkbox' && !['checked', 'unchecked'].includes(answer.text);
    if (undecided && !answer.illegible) {
      choices.push(trayButton('Checked', () => pick(field, 'checked')), trayButton('Not checked', () => pick(field, 'unchecked')));
    } else if (needsAnswer(field)) {
      choices.push(trayButton(answer.text ? 'That’s right' : 'It’s blank', () => accept(field), {className: 'tray-right'}));
    }
    const line = restOfLine(field);
    if (line.length > 1) choices.push(trayButton('Whole line', () => acceptLine(field), {keys: 'Shift+Enter', className: 'tray-line'}));
    if (!keepSuggestions) view.suggested = suggestionsFor(field);
    view.suggested.forEach((option, index) => {
      const words = field.type === 'checkbox' ? (option === 'checked' ? 'Checked' : 'Not checked') : option;
      if (undecided) return;
      const button = trayButton(words, () => pick(field, option), {keys: `Alt+${index + 1}`, className: 'tray-reading'});
      button.prepend(node('span', {className: 'tray-key', textContent: String(index + 1)}));
      button.setAttribute('aria-label', `Use ${words}`);
      choices.push(button);
    });
    if (view.shared.has(field.id) && session.sheets.length > 1 && field.type !== 'checkbox') {
      const on = session.repeats.get(field.field_id);
      if (on !== undefined && on === answer.text.trim()) choices.push(trayButton('Stop repeating', () => repeat(field, null), {keys: 'Alt+Shift+S'}));
      else if (answer.text.trim()) choices.push(trayButton('Same on every sheet', () => repeat(field, answer.text.trim()), {keys: 'Alt+Shift+S'}));
    }
    if (!answer.illegible) choices.push(trayButton('Can’t read it', () => markIllegible(field), {keys: 'Alt+Shift+I'}));
    view.tray = node('div', {className: 'tray'}, ...choices);
    view.tray.setAttribute('role', 'group');
    view.tray.setAttribute('aria-label', `Choices for ${field.label}`);
    const {box} = view.boxes.get(field.id);
    box.append(view.tray);
    // The next line of handwriting is under here. Drop the least likely readings before
    // the choices wrap onto it. A phone gets a second row, since little fits in one.
    const tallest = view.tray.firstElementChild.offsetHeight * (stage.clientWidth < 560 ? 2 : 1) + 4;
    const readings = [...view.tray.querySelectorAll('.tray-reading')];
    while (view.tray.offsetHeight > tallest && readings.length) readings.pop().remove();
    const over = box.getBoundingClientRect().left + view.tray.offsetWidth - stage.getBoundingClientRect().right;
    if (over > 0) view.tray.style.left = `${-Math.min(over, box.getBoundingClientRect().left - stage.getBoundingClientRect().left)}px`;
    placeTray();
  }

  // Answering ----------------------------------------------------------------

  function remember(field, group = null) {
    view.work.history.push({id: field.id, before: {...answerOf(field)}, group});
  }

  function update(field) {
    paintBox(field);
    fitBox(field);
    renderFoot();
  }

  function focusField(field, {select = true} = {}) {
    const {control} = view.boxes.get(field.id);
    control.focus({preventScroll: true});
    if (select && control.select) control.select();
    keepInView(field);
  }

  function goToUnsure(from) {
    const start = view.fields.indexOf(from) + 1;
    const next = [...view.fields.slice(start), ...view.fields.slice(0, start)].find(needsAnswer);
    if (next) focusField(next);
    else save.focus({preventScroll: true});
  }

  function accept(field) {
    if (!view.drawn) return;
    const answer = answerOf(field);
    if (field.type === 'checkbox' && !answer.illegible && !['checked', 'unchecked'].includes(answer.text)) {
      toast('Press Space to check or uncheck this one.');
      return;
    }
    if (needsAnswer(field)) {
      remember(field);
      answer.done = true;
    }
    update(field);
    goToUnsure(field);
  }

  // The answers still to check in this strip, from this one on. They sit side by side
  // under one line of handwriting. A number with a digit missing is always asked alone.
  function restOfLine(field) {
    // A paper line can fold into separate strips on narrow screens.
    const band = view.plan?.parts.find(item => item.fields.includes(field));
    if (!band || !needsAnswer(field)) return [];
    const line = band.fields.slice(band.fields.indexOf(field)).filter(needsAnswer);
    if (line.some(item => digitNote(item.type, answerOf(item).text)
      || (item.type === 'checkbox' && !['checked', 'unchecked'].includes(answerOf(item).text)))) return [];
    return line;
  }

  function lineVisible(field) {
    const band = view.boxes.get(field.id).box.closest('.band');
    if (!band) return false;
    const bounds = band.getBoundingClientRect();
    return bounds.top >= $('#review-bar').getBoundingClientRect().bottom - 6 && bounds.bottom <= foot.getBoundingClientRect().top + 1;
  }

  function acceptLine(field) {
    const line = restOfLine(field);
    if (!view.drawn || line.length < 2) { accept(field); return; }
    if (!lineVisible(field)) { keepInView(field); toast('Look over the whole line first. Enter checks one answer.'); return; }
    const group = Symbol('line');
    for (const item of line) {
      remember(item, group);
      answerOf(item).done = true;
      update(item);
    }
    goToUnsure(line.at(-1));
  }

  // Put the next reading in the box, and after the last one what was there first.
  function tryReading(field, direction) {
    if (!view.drawn || field.type === 'checkbox') return;
    const answer = answerOf(field);
    if (view.trying?.id !== field.id) view.trying = {id: field.id, list: [answer.text, ...view.suggested], at: 0};
    const {list} = view.trying;
    if (list.length < 2) return;
    if (!view.trying.at) remember(field);
    view.trying.at = (view.trying.at + direction + list.length) % list.length;
    Object.assign(answer, {text: list[view.trying.at], illegible: false});
    answer.done = isChanged(field, answer);
    view.typing = null;
    update(field);
    renderTray(field, {keepSuggestions: true});
    view.boxes.get(field.id).control.select();
  }

  function setAnswer(field, change, {move = true} = {}) {
    if (!view.drawn) return;
    remember(field);
    Object.assign(answerOf(field), {illegible: false, done: true}, change);
    update(field);
    if (move) goToUnsure(field);
    else renderTray(field);
  }

  const pick = (field, text) => setAnswer(field, {text});
  const markIllegible = field => setAnswer(field, {text: '', illegible: true});

  function restore(field) {
    const answer = answerOf(field);
    if (!isChanged(field, answer) && !answer.done) return;
    remember(field);
    Object.assign(answer, freshAnswer(field));
    update(field);
    renderTray(field);
    view.boxes.get(field.id).control.select?.();
  }

  // Type it once, and Tally fills it in on the other sheets. Each one still shows it.
  function repeat(field, value) {
    const target = session;
    const formId = view.form.id;
    if (value === null) target.repeats.delete(field.field_id);
    else target.repeats.set(field.field_id, value);
    target.repeating = target.repeating.then(async () => {
      try {
        const result = await api(`/api/batches/${encodeURIComponent(target.id)}/repeat`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({field_id: field.field_id, value})});
        for (const id of result.forms || []) {
          if (id === formId || queued(target, id)) continue;
          target.forms.delete(id);
          const answers = target.work.get(id)?.answers;
          for (const key of answers?.keys() || []) if (key.endsWith(`:${field.field_id}`)) answers.delete(key);
        }
        toast(value === null ? 'Tally will stop repeating this answer.' : `“${value}” will be filled in on every sheet.`);
      } catch (error) {
        target.repeats.delete(field.field_id);
        toast(error.message);
      }
    });
    target.repeating.then(() => { if (session === target) loadAhead(target); });
    if (value === null) renderTray(field);
    else accept(field);
  }

  function undo() {
    if (!view) { undoSaved(); return; }
    const {history} = view.work;
    if (!history.length) { undoSaved(); return; }
    let last;
    let field;
    do { // a line accepted together comes back together
      last = history.pop();
      field = view.fields.find(item => item.id === last.id);
      if (!field) return;
      Object.assign(answerOf(field), last.before);
      update(field);
    } while (last.group && history.at(-1)?.group === last.group);
    view.trying = null;
    focusField(field);
    renderTray(field);
  }

  stage.addEventListener('input', event => {
    const field = view?.fields.find(item => item.id === event.target.dataset.field);
    if (!field) return;
    const answer = answerOf(field);
    if (view.typing !== field.id) { remember(field); view.typing = field.id; }
    view.trying = null;
    answer.text = event.target.value;
    answer.illegible = false;
    answer.done = isChanged(field, answer);
    update(field);
    renderTray(field);
  });

  stage.addEventListener('click', event => {
    const control = event.target.closest('.box-check');
    const field = control && view?.fields.find(item => item.id === control.dataset.field);
    if (field) setAnswer(field, {text: answerOf(field).text === 'checked' ? 'unchecked' : 'checked'}, {move: false});
  });

  stage.addEventListener('focusin', event => {
    const field = view?.fields.find(item => item.id === event.target.dataset?.field);
    if (!field) return;
    view.typing = null;
    view.trying = null;
    renderTray(field);
    moveSpot();
    fitBox(field);
    keepInView(field);
    renderFoot();
  });

  stage.addEventListener('focusout', event => {
    const field = view?.fields.find(item => item.id === event.target.dataset?.field);
    if (!field) return;
    view.tray?.remove();
    window.queueMicrotask(() => {
      if (!view?.boxes.has(field.id)) return;
      fitBox(field);
      moveSpot();
    });
  });

  document.addEventListener('keydown', event => {
    if (state.view !== 'review' || document.querySelector('dialog[open]')) return;
    const field = view?.fields.find(item => item.id === event.target.dataset?.field);
    const plain = !event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey;
    if (field && !event.isComposing && event.key === 'Enter' && event.shiftKey && !event.altKey && !event.ctrlKey && !event.metaKey) {
      event.preventDefault();
      if (!event.repeat) acceptLine(field);
      return;
    }
    if (field && !event.isComposing && plain) {
      if (event.key === 'Enter') {
        event.preventDefault();
        if (!event.repeat) accept(field); // holding Enter down must not approve a row of answers
      } else if (event.key === 'Escape') {
        event.preventDefault();
        view.trying = null;
        restore(field);
      } else if (['ArrowDown', 'ArrowUp'].includes(event.key) && field.type !== 'checkbox') {
        event.preventDefault();
        tryReading(field, event.key === 'ArrowDown' ? 1 : -1);
      }
      return;
    }
    if (event.key === 'Enter' && event.repeat && event.target === save) { event.preventDefault(); return; }
    if (!event.altKey || event.metaKey || event.ctrlKey) return;
    // Option plus a key types a symbol on a Mac, so go by the key that was pressed.
    const digit = event.code.match(/^(?:Digit|Numpad)([1-3])$/)?.[1];
    if (field && digit && !event.shiftKey) {
      const option = view.suggested?.[digit - 1];
      if (!option || !view.tray?.querySelector(`[aria-keyshortcuts="Alt+${digit}"]`)) return; // only what is on screen
      event.preventDefault();
      if (!event.repeat) pick(field, option);
      return;
    }
    if (!event.shiftKey) return;
    const actions = {
      KeyN: () => view && goToUnsure(field),
      KeyP: () => step(-1),
      KeyU: undo,
      KeyI: () => field && markIllegible(field),
      KeyS: () => field && view.shared.has(field.id) && session.sheets.length > 1 && answerOf(field).text.trim()
        && repeat(field, session.repeats.get(field.field_id) === answerOf(field).text.trim() ? null : answerOf(field).text.trim()),
    };
    if (!actions[event.code]) return;
    event.preventDefault();
    if (!event.repeat) actions[event.code]();
  });

  // Saving -------------------------------------------------------------------

  function trySave() {
    if (!view?.drawn) return;
    const left = unsureLeft();
    if (left.length) { focusField(left[0]); return; }
    const hidden = unseenStrip();
    if (hidden) {
      const top = hidden.band.getBoundingClientRect().top - $('#review-bar').getBoundingClientRect().bottom - 8;
      window.scrollBy({top, behavior: 'instant'});
      noteSeen();
      renderFoot();
      return;
    }
    const {form, work} = view;
    const body = payloadFor(session, form, work);
    if (body.decisions.length || body.glanced.length) {
      enqueue(session, {formId: form.id, body, before: structuredClone(form), started: false, attempts: 0});
      settleLocally(form, body, work);
      session.saved = [...session.saved.filter(id => id !== form.id), form.id];
    } else session.problems.delete(form.id); // they looked again and left it as it is
    goToNext({after: form.id});
  }

  // Show the sheet as saved straight away. The server's copy replaces this one later.
  function settleLocally(form, body, work) {
    const glanced = new Set(body.glanced.map(item => item.id));
    const decided = new Map(body.decisions.map(item => [item.id, item]));
    for (const field of form.fields) {
      const decision = decided.get(field.id);
      if (glanced.has(field.id)) field.status = field.value ? 'confirm' : 'blank';
      else if (decision) Object.assign(field, {status: decision.action, value: decision.value});
      else continue;
      work.answers.set(field.id, freshAnswer(field));
      session.recheck.delete(field.id);
    }
    work.saved = work.history.at(-1)?.id || null;
    work.history = [];
    work.takenBack = false;
  }

  function enqueue(target, job) {
    target.problems.delete(job.formId);
    target.queue.push(job);
    drain(target);
  }

  async function drain(target) {
    if (target.draining) return;
    target.draining = true;
    while (target.queue.length) {
      const [job] = target.queue;
      job.started = true;
      try {
        const result = await api(`/api/forms/${encodeURIComponent(job.formId)}/decisions`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(job.body)});
        target.queue.shift();
        target.stalled = '';
        settle(target, job, result);
      } catch (error) {
        const refused = error.status && error.status !== 401 && error.status !== 429 && error.status < 500;
        job.attempts += 1;
        if (refused || (error.status >= 500 && job.attempts >= 4)) {
          target.queue.shift();
          giveBack(target, job, error.message);
        } else {
          if (job.attempts > 1 || error.status === 401) target.stalled = error.status === 401 ? 'Tally needs the access token before it can save.' : 'Tally isn’t answering, so your last answers aren’t saved yet. It keeps trying.';
          if (session === target) renderNotices();
          await Promise.race([pause(Math.min(8000, 700 * 2 ** job.attempts)), new Promise(resolve => { target.wake = resolve; })]);
        }
      }
      if (session === target) { renderBar(); renderNotices(); renderFoot(); }
    }
    target.draining = false;
    if (session === target && !view) goToNext();
  }

  function intended(job) {
    const wanted = new Map(job.body.decisions.map(item => [item.id, item]));
    return field => {
      const decision = wanted.get(field.id);
      if (!decision) return field.status !== 'pending';
      return field.status === decision.action && (field.value || '') === decision.value;
    };
  }

  function putForm(target, form) {
    const sheet = target.sheets.find(item => item.id === form.id);
    if (sheet) Object.assign(sheet, {pending: form.fields.filter(field => field.status === 'pending').length, field_count: form.fields.length, savedAt: performance.now()});
    if (queued(target, form.id)) return; // a newer save is waiting, and it already shows
    target.forms.set(form.id, form);
    if (view?.form.id === form.id && session === target) {
      const fresh = field => form.fields.find(item => item.id === field.id) || field;
      view.form = form;
      view.fields = view.fields.map(fresh);
      for (const part of [...view.bands, ...(view.plan?.parts || [])]) part.fields = part.fields.map(fresh);
      view.fields.forEach(paintBox);
    }
  }

  function settle(target, job, result) {
    if (result.batch) takeBatch(target, result.batch);
    const isSaved = intended(job);
    // A save can land twice when an answer to it got lost. That is not a problem.
    const missed = (result.skipped || []).filter(item => {
      const field = result.form.fields.find(other => other.id === item.id);
      return field && !isSaved(field);
    });
    const work = target.work.get(job.formId);
    if (missed.length && work) {
      for (const {id} of missed) {
        const field = result.form.fields.find(item => item.id === id);
        const typed = job.body.decisions.find(item => item.id === id && item.action !== 'confirm');
        target.recheck.add(id);
        work.answers.set(id, typed ? {text: typed.value, illegible: typed.action === 'illegible', done: false} : freshAnswer(field));
      }
      const names = missed.map(item => result.form.fields.find(field => field.id === item.id).label.replace(/:$/, ''));
      const which = names.length > 2 ? `${names.length} answers` : names.join(' and ');
      const were = names.length > 1 ? 'were' : 'was';
      target.problems.set(job.formId, missed.some(item => item.reason === 'locked')
        ? `${which} ${were} not saved because this sheet is open in another tab.`
        : `${which} ${were} already saved with a different answer, shown below. Check ${names.length > 1 ? 'them' : 'it'} again.`);
    }
    putForm(target, result.form);
  }

  function giveBack(target, job, message) {
    const later = target.queue.filter(item => item.formId === job.formId);
    target.queue = target.queue.filter(item => item.formId !== job.formId);
    const work = target.work.get(job.formId);
    if (work) {
      for (const item of [job, ...later].flatMap(entry => entry.body.decisions)) {
        work.answers.set(item.id, {text: item.value, illegible: item.action === 'illegible', done: true});
      }
      for (const field of job.before.fields) if (!work.answers.has(field.id)) work.answers.set(field.id, freshAnswer(field));
    }
    target.problems.set(job.formId, `Not saved. ${message}`);
    putForm(target, job.before);
  }

  // Take the last saved sheet back, with every answer as it was left.
  async function undoSaved() {
    const target = session;
    const id = target?.saved.at(-1);
    if (!id) { toast('Nothing to undo.'); return; }
    const answers = new Map([...target.work.get(id).answers].map(([key, answer]) => [key, {...answer, done: true}]));
    const lastField = target.work.get(id).saved;
    const waiting = target.queue.findLast(job => job.formId === id && !job.started);
    try {
      if (waiting) {
        target.queue = target.queue.filter(job => job !== waiting);
        target.forms.set(id, waiting.before);
        const sheet = target.sheets.find(item => item.id === id);
        sheet.pending = waiting.before.fields.filter(field => field.status === 'pending').length;
      } else {
        while (queued(target, id)) await pause(40);
        if (target.forms.get(id) && !target.forms.get(id).page_url) {
          toast('Tally has deleted these scans, so this can’t be undone. You can still go back and change an answer.');
          return;
        }
        const result = await api(`/api/forms/${encodeURIComponent(id)}/undo`, {method: 'POST'});
        if (result.batch) takeBatch(target, result.batch);
        putForm(target, result.form);
      }
      target.saved = target.saved.filter(item => item !== id);
      const work = target.work.get(id);
      Object.assign(work, {answers, takenBack: true});
      await openSheet(id, {focus: lastField});
      toast('Sheet taken back. Change what you need, then save it again.');
    } catch (error) {
      toast(error.message);
    }
  }

  const unsavedSheets = () => [...sessions.values()].some(target => target.queue.length || target.problems.size
    || [...target.work.values()].some(work => work.history.length || work.takenBack));

  window.addEventListener('beforeunload', event => { if (unsavedSheets()) event.preventDefault(); });

  // Moving between sheets ----------------------------------------------------

  async function goToNext({after = session?.current} = {}) {
    const target = session;
    if (!target) return;
    const at = target.sheets.findIndex(sheet => sheet.id === after);
    const order = [...target.sheets.slice(at + 1), ...target.sheets.slice(0, at + 1)];
    const next = order.find(sheet => sheetState(target, sheet) === 'problem') || order.find(sheet => sheetState(target, sheet) === 'todo');
    if (next) { await openSheet(next.id); return; }
    if (isReading(target)) { showWaiting(); return; }
    if (target.queue.length) { showMessage('Saving the last answers…', ''); return; }
    await showDone();
  }

  function step(direction) {
    if (!session) return;
    const open = session.sheets.filter(sheet => !['reading', 'failed'].includes(sheetState(session, sheet)));
    const at = open.findIndex(sheet => sheet.id === (view?.form.id || null));
    const next = at < 0 ? open.at(direction < 0 ? -1 : 0) : open[at + direction];
    if (next) openSheet(next.id);
    else if (direction > 0) goToNext();
  }

  function closeSheet() {
    view = null;
    state.reviewing = false;
    foot.hidden = true;
  }

  async function openSheet(id, {focus, fresh} = {}) {
    const target = session;
    const request = ++openRequest;
    target.current = id;
    let form;
    try {
      form = await loadForm(target, id);
    } catch (error) {
      if (request !== openRequest) return;
      if (error.status === 404) { leaveMissing(); return; }
      showMessage('Tally couldn’t open this sheet', error.message, {label: 'Try again', run: () => openSheet(id, {focus})});
      return;
    }
    if (request !== openRequest || session !== target || state.view !== 'review') return;
    if (await wrongLayout(target, form)) return;
    if (request !== openRequest) return;
    $('#export-section').hidden = true;
    const work = workFor(target, form);
    const unit = Math.max(...form.page_size || [LETTER]) / LETTER;
    const strips = usesStrips(form);
    const bands = strips ? bandsOf(form.fields, unit) : [];
    view = {
      form, work, bands, boxes: new Map(), rooms: new Map(), drawn: false, bitmap: null, shape: null, sheet: null, typing: null, trying: null, suggested: [],
      fields: strips ? bands.flatMap(band => band.fields) : [...form.fields], shared: target.batch.people_rows ? sharedFields(form) : new Set(),
    };
    const mine = view;
    for (const field of view.fields) view.boxes.set(field.id, makeBox(field));
    foot.hidden = false;
    state.reviewing = true;
    // A page fetched ahead is already decoded, so it is drawn in the same frame as the boxes.
    const page = loadPage(target, form);
    const ready = await Promise.race([page.catch(() => null), pause(0).then(() => undefined)]);
    if (view !== mine) return;
    if (ready) { Object.assign(view, ready); keepCuts(form, ready.bitmap); }
    window.scrollTo({top: 0, behavior: 'instant'});
    draw();
    view.fields.forEach(paintBox);
    renderBar();
    renderNotices();
    const first = view.fields.find(field => field.id === focus) || view.fields.find(needsAnswer);
    if (ready || !form.page_url) await showSheet(mine, first);
    else {
      stage.classList.add('loading');
      setReadOnly(true);
      renderFoot();
      if (first) focusField(first);
      try {
        const found = await page;
        if (view !== mine) return;
        Object.assign(view, found);
        keepCuts(form, found.bitmap);
        draw();
        await showSheet(mine, first);
      } catch (error) {
        if (view !== mine) return;
        // Finishing a batch deletes its scans, and this sheet was fetched before that. Ask again once:
        // its answers can still be changed without the picture.
        if (error.status === 404 && !fresh) {
          target.forms.delete(id);
          openSheet(id, {focus, fresh: true});
          return;
        }
        view.failed = true;
        renderNotices();
        renderFoot();
      }
    }
    loadAhead(target);
  }

  // The strips are painted in this frame. Only after that can anything be approved.
  async function showSheet(mine, first) {
    stage.classList.remove('loading');
    setReadOnly(false);
    mine.failed = false;
    const place = session.sheets.findIndex(sheet => sheet.id === mine.form.id) + 1;
    const left = unsureLeft().length;
    $('#view-announcement').textContent = `Sheet ${place} of ${session.sheets.length}. ${left ? `${left} to check.` : 'Nothing to check.'}`;
    const target = first || (mine.form.fields.some(field => field.status === 'pending') ? null : view.fields[0]);
    if (target) focusField(target);
    else save.focus({preventScroll: true});
    if (mine.form.page_url) await new Promise(resolve => { window.requestAnimationFrame(() => window.setTimeout(resolve, 0)); });
    if (view !== mine) return;
    // Without a page there is no handwriting, so waiting answers cannot be approved.
    mine.drawn = Boolean(mine.bitmap) || !mine.form.fields.some(field => field.status === 'pending');
    noteSeen();
    renderFoot();
    renderNotices();
    renderTray(view.fields.find(field => field.id === document.activeElement?.dataset?.field));
    document.dispatchEvent(new CustomEvent('tally:sheet', {detail: mine.form.id}));
  }

  function setReadOnly(locked) {
    for (const {control} of view.boxes.values()) if (control.tagName === 'INPUT') control.readOnly = locked;
  }

  // Around the sheet ---------------------------------------------------------

  function renderBar() {
    if (!session) return;
    const {batch, sheets} = session;
    $('#review-title').textContent = batch.name || layoutTitle(batch.template_id);
    const states = sheets.map(sheet => sheetState(session, sheet));
    const done = states.filter(item => item === 'done').length;
    const place = sheets.findIndex(sheet => sheet.id === view?.form.id) + 1;
    $('#sheet-position').textContent = place ? `Sheet ${numberFormat.format(place)} of ${numberFormat.format(sheets.length)}` : countLabel(sheets.length, 'sheet');
    // With one sheet there is nowhere to step to, and nothing to count.
    $('.sheet-steps').hidden = sheets.length < 2;
    const read = states.filter(item => item !== 'reading').length;
    $('#sheet-count').textContent = isReading(session)
      ? `${numberFormat.format(done)} checked, ${numberFormat.format(read)} of ${numberFormat.format(sheets.length)} read`
      : sheets.length === 1 ? (done ? 'Checked' : 'This sheet')
        : `${numberFormat.format(done)} of ${numberFormat.format(sheets.length)} checked`;
    $('#previous-sheet').disabled = !view || !sheets.slice(0, place - 1).some((_, index) => !['reading', 'failed'].includes(states[index]));
    $('#next-sheet').disabled = !view || !sheets.slice(place).some((_, index) => !['reading', 'failed'].includes(states[place + index]));
    const marks = $('#review-tally');
    marks.hidden = sheets.length < 2 || sheets.length > 60;
    if (!marks.hidden) {
      const groups = [];
      for (let start = 0; start < sheets.length; start += 5) {
        groups.push(node('span', {className: 'tally-group'}, ...states.slice(start, start + 5).map((item, index) => node('span', {
          className: `tally-mark${item === 'done' ? ' on' : ''}${index === 4 ? ' cross' : ''}${start + index === place - 1 ? ' here' : ''}${item === 'reading' ? ' unread' : ''}`,
        }))));
      }
      marks.replaceChildren(...groups);
    }
    if ($('#sheet-menu').open) renderSheetList();
    $('#retention-label').textContent = humanRetention(batch.retention);
    $('#delete-sheet').hidden = !view;
    renderStack();
  }

  const stateWords = {done: 'Checked', todo: 'To check', reading: 'Not read yet', failed: 'Couldn’t be read', problem: 'Not saved'};

  function renderSheetList() {
    $('#sheet-list').replaceChildren(...session.sheets.map((sheet, index) => {
      const kind = sheetState(session, sheet);
      const button = node('button', {type: 'button', disabled: ['reading', 'failed'].includes(kind)},
        node('span', {className: 'sheet-number', textContent: String(index + 1)}),
        node('span', {className: 'sheet-name', textContent: sheet.filename}),
        node('span', {className: `sheet-word ${kind}`, textContent: kind === 'todo' ? `${stateWords.todo}` : stateWords[kind]}));
      if (sheet.id === view?.form.id) button.setAttribute('aria-current', 'true');
      button.addEventListener('click', () => { $('#sheet-menu').open = false; openSheet(sheet.id); });
      return node('li', {}, button);
    }));
  }

  function renderFoot() {
    if (!view) return;
    const label = save.querySelector('[data-button-label]');
    const status = $('#sheet-status');
    const left = unsureLeft().length;
    const words = !view.form.page_url && !view.drawn ? ['Tally no longer has this scan', 'Save sheet']
      : view.failed ? ['The page didn’t load', 'Save sheet']
        : !view.drawn ? ['Loading the handwriting…', 'Save sheet']
          : left ? [`${numberFormat.format(left)} to check`, 'Next to check']
            : unseenStrip() ? ['Look over the rest of the sheet', 'Show the rest']
              : hasSomethingToSave() ? ['Ready to save', 'Save sheet']
                : ['Already saved', session.sheets.some(sheet => sheet.id !== view.form.id && sheetState(session, sheet) !== 'done') ? 'Next sheet' : 'Finish'];
    status.textContent = words[0];
    label.textContent = words[1];
    save.disabled = !view.drawn;
    save.classList.toggle('control-primary', !left);
    save.classList.toggle('control-outline', Boolean(left));
    $('#undo-decision').disabled = !view.work.history.length && !session.saved.length;
  }

  function hasSomethingToSave() {
    const body = payloadFor(session, view.form, view.work);
    return body.decisions.length + body.glanced.length > 0;
  }

  function renderNotices() {
    if (!session) return;
    const notices = [];
    const add = (text, actions = [], urgent = false) => {
      const line = node('div', {className: `notice${urgent ? ' urgent' : ''}`}, node('p', {textContent: text}));
      for (const [label, run] of actions) {
        const button = node('button', {type: 'button', className: 'text-button', textContent: label});
        button.addEventListener('click', run);
        line.append(button);
      }
      notices.push(line);
    };
    const number = id => session.sheets.findIndex(sheet => sheet.id === id) + 1;
    if (session.stalled) add(session.stalled, [['Try now', () => session.wake?.()]], true);
    for (const [id, message] of session.problems) {
      add(`Sheet ${number(id)}: ${message}`, view?.form.id === id ? [] : [[`Go to sheet ${number(id)}`, () => openSheet(id)]], true);
    }
    if (view?.failed) add('Tally couldn’t show this page, so nothing on it can be saved yet.', [['Try again', () => openSheet(view.form.id)]], true);
    if (view && !view.form.page_url) {
      add(view.form.fields.some(field => field.status === 'pending')
        ? 'Tally no longer has this scan, so its answers can’t be checked. Delete the sheet and upload it again.'
        : 'Tally has deleted this scan. If you change an answer, check it against the paper.');
    } else if (view && !view.form.aligned) add('This page didn’t line up with the form. Read each answer from the photo.');
    const issues = view && view.form.aligned ? view.form.quality?.issues || [] : [];
    if (issues.length) add(`${issues.slice(0, 2).map(issue => issue.charAt(0).toUpperCase() + issue.slice(1).replace(/[.!?]$/, '')).join('. ')}.`);
    if (session.uploadNote) add(session.uploadNote, [['Dismiss', () => { session.uploadNote = ''; renderNotices(); }]]);
    for (const sheet of session.sheets) {
      if (sheetState(session, sheet) === 'failed') add(`${sheet.filename} couldn’t be read. Delete it, then try a clearer scan.`, [[`Delete ${sheet.filename}`, () => deleteSheet(sheet.id)]], true);
    }
    if (!view && session.batch.cleanup_warning) add(session.batch.cleanup_warning, [], true);
    const box = $('#review-notices');
    const key = notices.map(item => item.textContent).join('\n');
    if (box.dataset.key === key) return;
    box.dataset.key = key;
    box.replaceChildren(...notices);
    if (view?.sheet && usesStrips(view.form)) draw();
  }

  // One upload can hold several kinds of form. Each kind is its own batch.
  function renderStack() {
    const nav = $('#stack-nav');
    const mine = stack.some(item => item.id === session?.id) ? stack : [];
    nav.hidden = mine.length < 2;
    if (nav.hidden) return;
    const links = mine.map(item => {
      const link = node('a', {href: `?batch_id=${encodeURIComponent(item.id)}`, textContent: `${layoutTitle(item.template_id)}, ${countLabel(item.total_forms, 'sheet')}`});
      if (item.id === session.id) link.setAttribute('aria-current', 'page');
      link.addEventListener('click', event => {
        if (event.metaKey || event.ctrlKey || event.shiftKey) return;
        event.preventDefault();
        openBatch(item.id);
      });
      return node('li', {}, link);
    });
    nav.replaceChildren(node('p', {textContent: `This stack held ${mine.length} kinds of form.`}), node('ul', {}, ...links));
  }

  function showMessage(title, text, action) {
    closeSheet();
    const heading = node('h2', {tabIndex: -1, textContent: title});
    const box = node('div', {className: 'stage-message'}, heading, ...(text ? [node('p', {textContent: text})] : []));
    if (action) {
      const button = node('button', {type: 'button', className: 'control control-outline', textContent: action.label});
      button.addEventListener('click', action.run);
      box.append(button);
    }
    const already = stage.querySelector('.stage-message h2')?.textContent === title;
    stage.classList.remove('loading');
    if (already && !action) stage.querySelector('.stage-message p')?.replaceWith(node('p', {textContent: text}));
    else { stage.replaceChildren(box); $('#export-section').hidden = true; heading.focus({preventScroll: true}); }
    renderBar();
    renderNotices();
  }

  function showWaiting() {
    const total = session.sheets.length;
    const read = session.sheets.filter(sheet => sheetState(session, sheet) !== 'reading').length;
    const next = numberFormat.format(Math.min(read + 1, total));
    if (!read) showMessage('Reading the first sheet', `It opens here as soon as it’s ready. ${total > 1 ? `The other ${numberFormat.format(total - 1)} are read while you work. ` : ''}Just after Tally starts, the first one can take up to a minute.`);
    else showMessage('You’ve caught up', `Tally is reading sheet ${next} of ${numberFormat.format(total)}. It opens here by itself.`);
  }

  // Every page failing to line up almost always means the wrong form was picked.
  // Say so before anyone starts typing answers into the wrong fields.
  async function wrongLayout(target, form) {
    const {batch} = target;
    const untouched = sheet => sheet.pending === sheet.field_count;
    if (form.aligned || batch.retention === 'no_retention' || target.typeByHand || !form.page_url) return false;
    const read = target.sheets.filter(sheet => READ.has(sheet.status) && sheet.field_count);
    if (!read.every(untouched)) return false;
    try {
      for (const sheet of isReading(target) ? read.slice(0, 3) : read) if ((await loadForm(target, sheet.id)).aligned) return false;
    } catch { return false; }
    if (session !== target) return true;
    renderWrongLayout(target);
    return true;
  }

  function renderWrongLayout(target) {
    const {batch} = target;
    closeSheet();
    stage.classList.remove('loading');
    if (!target.match && !isReading(target)) {
      target.match = {done: false, id: null};
      api(`/api/batches/${encodeURIComponent(batch.id)}/layout-match`).then(found => found.template_id, () => null).then(id => {
        target.match = {done: true, id};
        if (session === target && stage.querySelector('.wrong-layout')) renderWrongLayout(target);
      });
    }
    const found = target.match;
    const others = state.layouts.filter(layout => layout.id !== batch.template_id);
    const name = layoutTitle(batch.template_id);
    const advice = isReading(target) ? 'Tally is still reading the other sheets. You can choose another form when it finishes.'
      : !found?.done ? 'Looking for the form it matches…'
        : found.id ? `It looks like ${layoutTitle(found.id)}. Tally can read the scans again without another upload.`
          : 'Pick the right form below. If it isn’t listed, add a blank copy of it. If the form is right, try a flatter, sharper scan.';
    const heading = node('h2', {tabIndex: -1, textContent: `${target.sheets.length === 1 ? 'This page doesn’t' : 'These pages don’t'} match ${name}`});
    const select = node('select', {id: 'right-layout'}, ...others.map(layout => node('option', {value: layout.id, textContent: layoutTitle(layout.id), selected: layout.id === found?.id})));
    const again = node('button', {id: 'read-again', type: 'button', className: 'control control-primary', textContent: 'Read again', disabled: isReading(target) || !found?.done || !others.length});
    const error = node('p', {className: 'form-error', id: 'read-again-error'});
    error.setAttribute('role', 'alert');
    const add = node('button', {id: 'wrong-layout-add', type: 'button', className: 'inline-action', textContent: 'Add a blank copy of my form'});
    const type = node('button', {id: 'wrong-layout-type', type: 'button', className: 'inline-action', textContent: 'Type the answers myself'});
    add.addEventListener('click', () => { goToWorkspaceView('work'); $('#add-layout').focus(); });
    type.addEventListener('click', () => { target.typeByHand = true; goToNext({after: null}); });
    again.addEventListener('click', async () => {
      again.disabled = true;
      try {
        const next = await api(`/api/batches/${encodeURIComponent(batch.id)}/layout`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({template_id: select.value})});
        sessions.delete(batch.id);
        stack = stack.map(item => (item.id === next.id ? {...item, template_id: next.template_id} : item));
        open(next);
      } catch (problem) {
        error.textContent = problem.message;
        again.disabled = false;
      }
    });
    const advised = node('p', {textContent: advice});
    advised.setAttribute('role', 'status');
    const label = node('label', {htmlFor: 'right-layout', textContent: 'Which form is it?'});
    const redraw = Boolean(stage.querySelector('.wrong-layout'));
    stage.replaceChildren(node('div', {className: 'stage-message'}, heading, advised,
      node('div', {className: 'wrong-layout'}, node('div', {className: 'field-row'}, label, select), again), error,
      node('p', {className: 'wrong-layout-more'}, add, type)));
    $('#export-section').hidden = true;
    if (!redraw) heading.focus({preventScroll: true});
    renderBar();
    renderNotices();
  }

  async function deleteSheet(id) {
    const target = session;
    const sheet = target.sheets.find(item => item.id === id);
    if (!sheet) return;
    if (!await confirmDestructive(`Delete ${sheet.filename}?`, 'Tally removes this sheet’s answers and scan. Copies you already downloaded stay where they are.', 'Delete sheet')) return;
    try {
      await api(`/api/forms/${encodeURIComponent(id)}`, {method: 'DELETE'});
      const wasOpen = view?.form.id === id;
      const at = target.sheets.indexOf(sheet);
      const before = target.sheets[at - 1]?.id || null;
      target.sheets = target.sheets.filter(item => item !== sheet);
      target.saved = target.saved.filter(item => item !== id);
      for (const map of [target.forms, target.work, target.problems, target.pages]) map.delete(id);
      target.queue = target.queue.filter(job => job.formId !== id);
      $('#sheet-menu').open = false;
      toast('Sheet deleted');
      if (wasOpen || !view) await goToNext({after: before});
      renderBar();
      renderNotices();
    } catch (error) {
      toast(error.message);
    }
  }

  async function showDone() {
    const target = session;
    const request = ++openRequest;
    closeSheet();
    let batch;
    try {
      batch = await api(`/api/batches/${encodeURIComponent(target.id)}`);
    } catch (error) {
      if (request === openRequest) showMessage('Tally couldn’t finish this batch', error.message, {label: 'Try again', run: () => goToNext()});
      return;
    }
    if (request !== openRequest || session !== target) return;
    takeBatch(target, batch);
    if (batch.pending_review || batch.status === 'processing') {
      if (target.sheets.some(sheet => ['todo', 'reading'].includes(sheetState(target, sheet)))) {
        if (batch.pending_review && !isReading(target)) for (const sheet of target.sheets) if (sheet.pending) target.forms.delete(sheet.id);
        await goToNext();
        return;
      }
    }
    const failed = target.sheets.filter(sheet => sheetState(target, sheet) === 'failed').length;
    const checked = target.sheets.length - failed;
    const heading = node('h2', {id: 'export-title', tabIndex: -1, textContent: !target.sheets.length ? 'No sheets left in this batch'
      : failed ? `${countLabel(failed, 'sheet')} couldn’t be read`
        : checked === 1 ? 'The sheet is checked' : `All ${numberFormat.format(checked)} sheets are checked`});
    const blocked = !target.sheets.length || failed > 0;
    stage.classList.remove('loading');
    stage.replaceChildren(node('div', {className: 'stage-message'}, heading, node('p', {textContent: !target.sheets.length
      ? 'Go back to the workspace to upload more scans.'
      : failed ? `Delete ${failed === 1 ? 'it' : 'them'} above to download the rest.` : 'Your spreadsheet is ready.'})));
    $('#export-section').hidden = blocked;
    showExport(batch, blocked);
    renderBar();
    renderNotices();
    const waiting = stack.some(item => item.id === target.id) && stack.find(item => item.id !== target.id && !item.finished);
    const mine = stack.find(item => item.id === target.id);
    if (mine) mine.finished = true;
    const more = $('#next-batch');
    more.hidden = !waiting;
    if (waiting) {
      more.querySelector('[data-button-label]').textContent = `Check ${layoutTitle(waiting.template_id)}, ${countLabel(waiting.total_forms, 'sheet')}`;
      more.onclick = () => openBatch(waiting.id);
    }
    window.scrollTo({top: 0, behavior: 'instant'});
    if (blocked) heading.focus({preventScroll: true});
    else $('#export-xlsx').focus({preventScroll: true});
    $('#view-announcement').textContent = heading.textContent;
  }

  // Opening and closing ------------------------------------------------------

  function open(batch, {alsoCreated, uploadNote} = {}) {
    if (alsoCreated) {
      stack = alsoCreated.length ? [batch, ...alsoCreated].map(({id, name, template_id, total_forms}) => ({id, name, template_id, total_forms})) : [];
    }
    window.clearTimeout(pollTimer);
    openRequest += 1;
    closeSheet();
    if (!sessions.has(batch.id)) sessions.set(batch.id, newSession(batch));
    session = sessions.get(batch.id);
    if (uploadNote) session.uploadNote = uploadNote;
    takeBatch(session, batch);
    for (const form of batch.forms) {
      const usable = READ.has(form.status) && form.fields.length && 'page_url' in form;
      if (usable && !session.work.get(form.id)?.history.length && !queued(session, form.id) && !session.problems.has(form.id)) session.forms.set(form.id, form);
    }
    stage.replaceChildren();
    $('#export-section').hidden = true;
    $('#sheet-menu').open = false;
    showView('review');
    renderBar();
    renderNotices();
    const back = session.current && session.sheets.find(sheet => sheet.id === session.current && ['todo', 'problem'].includes(sheetState(session, sheet)));
    if (back) openSheet(back.id);
    else goToNext({after: null});
    poll();
  }

  function close() {
    window.clearTimeout(pollTimer);
    openRequest += 1;
    closeSheet();
    stage.replaceChildren();
    if (!session) return;
    for (const page of session.pages.values()) page.then(found => found?.bitmap.close(), () => {});
    session.pages.clear();
    session = null;
  }

  // Called when a batch is deleted from the workspace list.
  function forget(id) {
    sessions.delete(id);
    stack = stack.filter(item => item.id !== id);
  }

  save.addEventListener('click', trySave);
  $('#previous-sheet').addEventListener('click', () => step(-1));
  $('#next-sheet').addEventListener('click', () => step(1));
  $('#undo-decision').addEventListener('click', undo);
  $('#delete-sheet').addEventListener('click', () => view && deleteSheet(view.form.id));
  $('#sheet-menu').addEventListener('toggle', event => { if (event.target.open) renderSheetList(); });
  for (const menu of [$('#sheet-menu'), $('#key-help')]) {
    menu.addEventListener('keydown', event => {
      if (event.key !== 'Escape' || !menu.open) return;
      menu.open = false;
      menu.querySelector('summary').focus();
    });
    document.addEventListener('pointerdown', event => { if (!menu.contains(event.target)) menu.open = false; });
  }
  document.addEventListener('tally:token', () => { for (const target of sessions.values()) target.wake?.(); if (view?.failed) openSheet(view.form.id); });

  window.addEventListener('scroll', () => { if (view) { noteSeen(); renderFoot(); } }, {passive: true});
  let resizeFrame = 0;
  let lastWidth = window.innerWidth;
  window.addEventListener('resize', () => {
    // A phone's keyboard changes only the height. The sheet should not move for that.
    if (coarse.matches && window.innerWidth === lastWidth) return;
    lastWidth = window.innerWidth;
    window.cancelAnimationFrame(resizeFrame);
    resizeFrame = window.requestAnimationFrame(() => {
      if (!view?.sheet) return;
      draw();
      const field = view.fields.find(item => item.id === document.activeElement?.dataset?.field);
      renderTray(field);
      if (field) keepInView(field);
      noteSeen();
      renderFoot();
    });
  });

  return {open, close, forget};
})();
