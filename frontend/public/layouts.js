// Layout editor. Loaded by app.js, whose helpers ($, api, state, toast) it uses.
(() => {
  const fieldTypes = [
    ['free_text', 'Text'],
    ['name', 'Name'],
    ['address', 'Address'],
    ['email', 'Email'],
    ['integer', 'Count'],
    ['digits', 'Number or ID'],
    ['date', 'Date'],
    ['phone', 'Phone'],
    ['zip', 'ZIP code'],
    ['checkbox', 'Checkbox'],
  ];
  const SMALLEST = 0.006;
  const editor = {id: null, file: null, page: 1, pageCount: 1, fields: [], selected: null, history: [], dirty: false, busy: false, nextKey: 1, imageUrl: null};
  const area = $('#layout-page-area');
  const boxes = $('#layout-boxes');
  const list = $('#layout-fields');
  const clamp = (value, low, high) => Math.min(Math.max(value, low), high);
  const find = key => editor.fields.find(field => field.key === key);

  // Workspace list -----------------------------------------------------------

  function renderLayoutList() {
    const own = state.layouts.filter(layout => layout.custom);
    $('#add-layout').disabled = editor.busy || !state.backendReady;
    $('#layout-list').replaceChildren(...own.map(layout => {
      const item = document.createElement('li');
      item.className = 'layout-item';
      const name = document.createElement('div');
      const title = Object.assign(document.createElement('p'), {className: 'layout-item-name', textContent: layout.title});
      const meta = Object.assign(document.createElement('p'), {className: 'batch-meta', textContent: countLabel(layout.fields.length, 'field')});
      name.append(title, meta);
      const actions = document.createElement('div');
      actions.className = 'layout-item-actions';
      const button = (action, label) => {
        const node = Object.assign(document.createElement('button'), {type: 'button', className: `text-button${action === 'delete' ? ' layout-delete' : ''}`, textContent: label});
        node.dataset.layoutAction = action;
        node.dataset.layout = layout.id;
        node.setAttribute('aria-label', `${label} ${layout.title}`);
        return node;
      };
      actions.append(button('edit', 'Edit'), button('export', 'Export'), button('delete', 'Delete'));
      item.append(name, actions);
      return item;
    }));
  }
  document.addEventListener('tally:layouts', renderLayoutList);

  $('#layout-list').addEventListener('click', async event => {
    const button = event.target.closest('[data-layout-action]');
    if (!button) return;
    const layout = state.layouts.find(item => item.id === button.dataset.layout);
    if (!layout) return;
    try {
      if (button.dataset.layoutAction === 'edit') await editLayout(layout);
      if (button.dataset.layoutAction === 'export') await exportLayout(layout);
      if (button.dataset.layoutAction === 'delete') await deleteLayout(layout);
    } catch (error) {
      toast(error.message);
    }
  });

  async function fetchFile(path) {
    const response = await localFetch(path, {headers: withAuthHeaders()});
    if (!response.ok) throw new Error((await response.json().catch(() => ({}))).detail || 'Tally could not open this layout. Reload the workspace and try again.');
    return response;
  }

  async function exportLayout(layout) {
    const response = await fetchFile(`/api/templates/${encodeURIComponent(layout.id)}/file`);
    const url = URL.createObjectURL(await response.blob());
    const link = Object.assign(document.createElement('a'), {href: url, download: response.headers.get('content-disposition')?.match(/filename="([^"]+)"/)?.[1] || 'layout.tally.json'});
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast('Layout file downloaded. Add it on another computer with Add a layout.');
  }

  async function deleteLayout(layout) {
    if (!await confirmDestructive(`Delete “${layout.title}”?`, 'Tally will remove the blank page and its fields. Export the layout first if you may need it again.', 'Delete layout')) return;
    await api(`/api/templates/${encodeURIComponent(layout.id)}`, {method: 'DELETE'});
    await loadLayouts();
    $('#layouts-title').focus();
    toast('Layout deleted');
  }

  // Opening ------------------------------------------------------------------

  function setBusy(busy, label) {
    editor.busy = busy;
    setSampleButtonLabel($('#add-layout'), label || 'Add a layout');
    $('#add-layout').disabled = busy || !state.backendReady;
    $('#waiting-add').disabled = busy;
    $('#waiting-add').textContent = label || 'Add a blank copy';
  }

  function requestDraft(file, page) {
    const data = new FormData();
    data.append('file', file);
    data.append('page', String(page));
    return api('/api/templates/draft', {method: 'POST', body: data});
  }

  // "tool-library_signin.pdf" is a fair first name. "scan0042" is not.
  function nameOf(file) {
    const words = file.name.replace(/\.[^.]+$/, '').replace(/[_-]+/g, ' ').trim();
    if (/\d{3}/.test(words) || !/[a-z]{3}/i.test(words)) return '';
    return words.charAt(0).toUpperCase() + words.slice(1);
  }

  async function addLayout(file) {
    // Someone adding a form for scans they already chose is looking at the upload panel.
    const error = state.files.length ? $('#upload-error') : $('#layout-add-error');
    error.textContent = '';
    if (editor.busy) return;
    if (/\.(heic|heif)$/i.test(file.name) && !state.readsHeic) {
      error.textContent = 'This computer cannot open iPhone HEIC photos. Convert it to JPG first.';
      return;
    }
    if (!/\.(pdf|png|jpe?g|webp|heic|heif|json)$/i.test(file.name)) {
      error.textContent = 'Use a PDF, PNG, JPG, or WebP of the blank form, or a Tally layout file.';
      return;
    }
    if (file.size > (/\.json$/i.test(file.name) ? 24 : 15) * 1024 * 1024) {
      error.textContent = 'The blank form must be under 15 MB, and a layout file under 24 MB.';
      return;
    }
    setBusy(true, 'Reading blank form…');
    try {
      const draft = await requestDraft(file, 1);
      open({id: null, file, page: 1, pageCount: draft.page_count, title: draft.title || nameOf(file), quick: draft.quick_check, fields: draft.fields, image: draft.image, warnings: draft.warnings});
    } catch (problem) {
      error.textContent = problem.message;
    } finally {
      setBusy(false);
    }
  }

  async function editLayout(layout) {
    const response = await fetchFile(`/api/templates/${encodeURIComponent(layout.id)}/blank`);
    const url = URL.createObjectURL(await response.blob());
    open({
      id: layout.id, file: null, page: 1, pageCount: 1, title: layout.title, quick: layout.quick_check, image: url, warnings: [],
      fields: layout.fields.map(field => ({id: field.id, label: field.label, type: field.type, box: field.bbox})),
    });
    editor.imageUrl = url;
  }

  function open({id, file, page, pageCount, title, quick, fields, image, warnings}) {
    if (editor.imageUrl) URL.revokeObjectURL(editor.imageUrl);
    Object.assign(editor, {id, file, page, pageCount, imageUrl: null, history: [], selected: null, dirty: false});
    editor.fields = fields.map(field => ({...field, box: [...field.box], key: editor.nextKey++}));
    $('#layout-view-title').textContent = id ? 'Edit layout' : 'Add a layout';
    $('#layout-name').value = title || '';
    $('#layout-quick').checked = Boolean(quick);
    $('#layout-error').textContent = '';
    $('#layout-image').src = image;
    const notes = [...(warnings || [])];
    if (!id && !fields.length) notes.unshift('Tally found no answer spaces on this page. Use Add field for each one.');
    $('#layout-warning').hidden = !notes.length;
    $('#layout-warning').textContent = notes.join(' ');
    $('#layout-page-picker').hidden = pageCount < 2;
    $('#layout-page').replaceChildren(...Array.from({length: pageCount}, (_, index) => Object.assign(document.createElement('option'), {value: String(index + 1), textContent: `${numberFormat.format(index + 1)} of ${numberFormat.format(pageCount)}`})));
    $('#layout-page').value = String(page);
    if (state.view === 'work') state.workspaceScroll = window.scrollY;
    render();
    showView('layout');
  }

  async function leave() {
    if (editor.dirty && !await confirmDestructive('Discard your changes?', 'The boxes and names you changed on this layout will be lost.', 'Discard changes')) return false;
    close();
    return true;
  }

  function close() {
    editor.dirty = false;
    if (editor.imageUrl) URL.revokeObjectURL(editor.imageUrl);
    editor.imageUrl = null;
    state.returnToBatch = null;
    showView('work');
  }

  // Editing ------------------------------------------------------------------

  function remember() {
    editor.history.push(JSON.stringify(editor.fields));
    if (editor.history.length > 100) editor.history.shift();
    editor.dirty = true;
    $('#layout-undo').disabled = false;
  }

  function undo() {
    const previous = editor.history.pop();
    if (!previous) return;
    editor.fields = JSON.parse(previous);
    if (!find(editor.selected)) editor.selected = null;
    render();
  }

  function place(node, field) {
    const [x, y, w, h] = field.box;
    Object.assign(node.style, {left: `${x * 100}%`, top: `${y * 100}%`, width: `${w * 100}%`, height: `${h * 100}%`});
  }

  function render() {
    boxes.replaceChildren(...editor.fields.map(field => {
      const box = document.createElement('div');
      box.className = 'layout-box';
      box.tabIndex = 0;
      box.role = 'button';
      box.dataset.key = field.key;
      box.innerHTML = '<span class="layout-box-label"></span><i data-edge="nw"></i><i data-edge="ne"></i><i data-edge="sw"></i><i data-edge="se"></i>';
      place(box, field);
      return box;
    }));
    list.replaceChildren(...editor.fields.map((field, index) => {
      const row = document.createElement('li');
      row.className = 'layout-field';
      row.dataset.key = field.key;
      const label = Object.assign(document.createElement('input'), {type: 'text', value: field.label, maxLength: 120, autocomplete: 'off'});
      label.setAttribute('aria-label', `Name of field ${index + 1}`);
      const type = document.createElement('select');
      type.setAttribute('aria-label', `Type of field ${index + 1}`);
      type.append(...fieldTypes.map(([value, text]) => Object.assign(document.createElement('option'), {value, textContent: text})));
      type.value = field.type;
      const remove = Object.assign(document.createElement('button'), {type: 'button', className: 'layout-remove'});
      remove.setAttribute('aria-label', `Remove field ${index + 1}`);
      remove.innerHTML = '<svg class="lucide" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>';
      row.append(label, type, remove);
      return row;
    }));
    $('#layout-field-count').textContent = numberFormat.format(editor.fields.length);
    $('#layout-undo').disabled = !editor.history.length;
    mark();
  }

  function mark() {
    for (const node of boxes.children) {
      const field = find(Number(node.dataset.key));
      const label = field.label.trim() || 'Unnamed field';
      node.classList.toggle('selected', field.key === editor.selected);
      node.setAttribute('aria-pressed', String(field.key === editor.selected));
      node.setAttribute('aria-label', label);
      node.firstElementChild.textContent = label;
      node.classList.toggle('near-top', field.box[1] < 0.03);
    }
    for (const row of list.children) row.classList.toggle('selected', Number(row.dataset.key) === editor.selected);
  }

  function select(key, {scrollRow = false, scrollBox = false} = {}) {
    editor.selected = key;
    mark();
    if (scrollRow) {
      // Scroll the list only. scrollIntoView would also move the page under the pointer.
      const row = list.querySelector(`[data-key="${key}"]`);
      if (row && list.scrollHeight > list.clientHeight) {
        const top = row.offsetTop - list.offsetTop;
        if (top < list.scrollTop || top + row.offsetHeight > list.scrollTop + list.clientHeight) list.scrollTop = top - list.clientHeight / 2;
      }
    }
    if (scrollBox) boxes.querySelector(`[data-key="${key}"]`)?.scrollIntoView({block: 'nearest'});
  }

  // New fields join in reading order, which is also the order of export columns.
  function insert(field) {
    const middle = box => box[1] + box[3] / 2;
    const before = other => {
      const gap = middle(other.box) - middle(field.box);
      return Math.abs(gap) < 0.009 ? other.box[0] > field.box[0] : gap > 0;
    };
    const index = editor.fields.findIndex(before);
    editor.fields.splice(index < 0 ? editor.fields.length : index, 0, field);
  }

  function add(box) {
    if (editor.fields.length >= 200) {
      toast('A layout can have at most 200 fields.');
      return;
    }
    remember();
    const width = area.clientWidth;
    const height = area.clientHeight;
    const square = box[2] * width < 30 && box[3] * height < 30;
    const field = {key: editor.nextKey++, label: '', type: square ? 'checkbox' : 'free_text', box};
    insert(field);
    render();
    select(field.key, {scrollRow: true});
    list.querySelector(`[data-key="${field.key}"] input`)?.focus({preventScroll: window.matchMedia('(min-width: 841px)').matches});
  }

  function removeField(key) {
    const index = editor.fields.findIndex(field => field.key === key);
    if (index < 0) return;
    remember();
    editor.fields.splice(index, 1);
    editor.selected = null;
    render();
    const next = boxes.children[Math.min(index, boxes.children.length - 1)];
    (next || $('#layout-add-field')).focus({preventScroll: true});
    toast('Field removed. Undo brings it back.');
  }

  function shift(field, dx, dy, edge) {
    let [x, y, w, h] = field.box;
    if (!edge) {
      x = clamp(x + dx, 0, 1 - w);
      y = clamp(y + dy, 0, 1 - h);
    } else {
      const right = x + w;
      const bottom = y + h;
      if (edge.includes('w')) { x = clamp(x + dx, 0, right - SMALLEST); w = right - x; }
      if (edge.includes('e')) w = clamp(w + dx, SMALLEST, 1 - x);
      if (edge.includes('n')) { y = clamp(y + dy, 0, bottom - SMALLEST); h = bottom - y; }
      if (edge.includes('s')) h = clamp(h + dy, SMALLEST, 1 - y);
    }
    field.box = [x, y, w, h];
  }

  area.addEventListener('pointerdown', event => {
    if (event.button !== 0 || editor.busy) return;
    const bounds = area.getBoundingClientRect();
    const at = moved => [clamp((moved.clientX - bounds.left) / bounds.width, 0, 1), clamp((moved.clientY - bounds.top) / bounds.height, 0, 1)];
    const start = at(event);
    const node = event.target.closest('.layout-box');
    // On a touch screen a drag on the page scrolls it. Add field makes a box there.
    if (!node && event.pointerType === 'touch') return;
    event.preventDefault();
    const field = node && find(Number(node.dataset.key));
    const edge = event.target.dataset?.edge;
    let ghost = null;
    let last = start;
    let changed = false;
    if (field) {
      select(field.key, {scrollRow: true});
      node.focus({preventScroll: true});
    } else {
      document.activeElement?.blur?.();
    }
    const onMove = moved => {
      const point = at(moved);
      const far = Math.hypot((point[0] - start[0]) * bounds.width, (point[1] - start[1]) * bounds.height) > 3;
      if (!changed && !far) return;
      if (field) {
        if (!changed) remember();
        shift(field, point[0] - last[0], point[1] - last[1], edge);
        place(node, field);
      } else {
        if (!ghost) {
          ghost = Object.assign(document.createElement('div'), {className: 'layout-ghost'});
          area.append(ghost);
        }
        place(ghost, {box: [Math.min(start[0], point[0]), Math.min(start[1], point[1]), Math.abs(point[0] - start[0]), Math.abs(point[1] - start[1])]});
      }
      changed = true;
      last = point;
    };
    const finish = ended => {
      area.removeEventListener('pointermove', onMove);
      area.removeEventListener('pointerup', finish);
      area.removeEventListener('pointercancel', finish);
      ghost?.remove();
      if (ended.type === 'pointercancel') return;
      if (!field && changed) {
        const box = [Math.min(start[0], last[0]), Math.min(start[1], last[1]), Math.abs(last[0] - start[0]), Math.abs(last[1] - start[1])];
        if (box[2] >= SMALLEST && box[3] >= SMALLEST) add(box);
      } else if (!field) {
        select(null);
      }
    };
    area.setPointerCapture(event.pointerId);
    area.addEventListener('pointermove', onMove);
    area.addEventListener('pointerup', finish);
    area.addEventListener('pointercancel', finish);
  });

  boxes.addEventListener('focusin', event => {
    const node = event.target.closest('.layout-box');
    if (node) select(Number(node.dataset.key), {scrollRow: true});
  });

  boxes.addEventListener('keydown', event => {
    const node = event.target.closest('.layout-box');
    const field = node && find(Number(node.dataset.key));
    if (!field || event.metaKey || event.ctrlKey || event.altKey) return;
    const direction = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1]}[event.key];
    if (direction) {
      event.preventDefault();
      if (!event.repeat) remember();
      shift(field, direction[0] * 2 / area.clientWidth, direction[1] * 2 / area.clientHeight, event.shiftKey ? 'se' : '');
      place(node, field);
    } else if (event.key === 'Delete' || event.key === 'Backspace') {
      event.preventDefault();
      removeField(field.key);
    } else if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      const input = list.querySelector(`[data-key="${field.key}"] input`);
      input.focus();
      input.select();
    }
  });

  list.addEventListener('focusin', event => {
    const row = event.target.closest('.layout-field');
    if (row && !event.target.classList.contains('layout-remove')) select(Number(row.dataset.key), {scrollBox: true});
    event.target.dataset.before = JSON.stringify(editor.fields);
  });

  list.addEventListener('input', event => {
    const field = find(Number(event.target.closest('.layout-field')?.dataset.key));
    if (!field) return;
    if (event.target.dataset.before) {  // one undo step per visit to a control
      editor.history.push(event.target.dataset.before);
      delete event.target.dataset.before;
      editor.dirty = true;
      $('#layout-undo').disabled = false;
    }
    if (event.target.tagName === 'SELECT') field.type = event.target.value;
    else field.label = event.target.value;
    event.target.removeAttribute('aria-invalid');
    $('#layout-error').textContent = '';
    mark();
  });

  list.addEventListener('click', event => {
    const button = event.target.closest('.layout-remove');
    if (button) removeField(Number(button.closest('.layout-field').dataset.key));
  });

  // Enter in a name moves to the next one instead of saving half-checked fields.
  list.addEventListener('keydown', event => {
    if (event.key !== 'Enter' || event.target.tagName !== 'INPUT' || event.isComposing) return;
    event.preventDefault();
    const next = event.target.closest('.layout-field').nextElementSibling?.querySelector('input');
    if (next) { next.focus(); next.select(); } else $('#layout-save').focus();
  });

  $('#layout-add-field').addEventListener('click', () => {
    const bounds = area.getBoundingClientRect();
    const middle = (clamp(window.innerHeight / 2, bounds.top, bounds.bottom) - bounds.top) / bounds.height;
    add([0.35, clamp(middle - 0.02, 0, 0.96), 0.3, 0.035]);
  });
  $('#layout-undo').addEventListener('click', undo);
  $('#layout-back').addEventListener('click', leave);
  $('#layout-name').addEventListener('input', event => {
    editor.dirty = true;
    event.target.removeAttribute('aria-invalid');
    $('#layout-error').textContent = '';
  });
  $('#layout-quick').addEventListener('change', () => { editor.dirty = true; });

  $('#layout-page').addEventListener('change', async event => {
    const page = Number(event.target.value);
    if (editor.dirty && !await confirmDestructive('Discard your changes?', 'Choosing another page replaces the boxes and names on this one.', 'Discard changes')) {
      event.target.value = String(editor.page);
      return;
    }
    event.target.disabled = true;
    try {
      const draft = await requestDraft(editor.file, page);
      open({id: null, file: editor.file, page, pageCount: draft.page_count, title: $('#layout-name').value || draft.title, quick: false, fields: draft.fields, image: draft.image, warnings: draft.warnings});
    } catch (error) {
      event.target.value = String(editor.page);
      $('#layout-error').textContent = error.message;
    } finally {
      event.target.disabled = false;
    }
  });

  function problem(message, control) {
    $('#layout-error').textContent = message;
    control?.setAttribute('aria-invalid', 'true');
    control?.focus();
  }

  $('#layout-form').addEventListener('submit', async event => {
    event.preventDefault();
    if (editor.busy) return;
    const name = $('#layout-name');
    if (!name.value.trim()) return problem('Name the layout.', name);
    if (!editor.fields.length) return problem('Add at least one field.', $('#layout-add-field'));
    const unnamed = editor.fields.findIndex(field => !field.label.trim());
    if (unnamed >= 0) return problem(`Name field ${unnamed + 1}, or remove it.`, list.children[unnamed].querySelector('input'));
    const layout = {
      title: name.value.trim(),
      quick_check: $('#layout-quick').checked,
      fields: editor.fields.map(({id, label, type, box}) => ({...(id ? {id} : {}), label: label.trim(), type, box})),
    };
    const button = $('#layout-save');
    editor.busy = true;
    button.disabled = true;
    setSampleButtonLabel(button, 'Saving…');
    try {
      let saved;
      if (editor.id) {
        saved = await api(`/api/templates/${encodeURIComponent(editor.id)}`, {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(layout)});
      } else {
        const data = new FormData();
        data.append('file', editor.file);
        data.append('page', String(editor.page));
        data.append('layout', JSON.stringify(layout));
        saved = await api('/api/templates', {method: 'POST', body: data});
      }
      const added = !editor.id;
      await loadLayouts(saved.id);
      close();
      toast(!added ? 'Layout saved' : state.files.length ? 'Layout saved. Your scans are ready to read.' : 'Layout saved. Add filled copies to start a batch.');
      if (added && state.files.length) $('#read-waiting').focus();
    } catch (error) {
      $('#layout-error').textContent = error.message;
    } finally {
      editor.busy = false;
      button.disabled = false;
      setSampleButtonLabel(button, 'Save layout');
      renderLayoutList();
    }
    return undefined;
  });

  $('#add-layout').addEventListener('click', () => $('#layout-file').click());
  $('#layout-file').addEventListener('change', event => {
    const [file] = event.target.files;
    event.target.value = '';
    if (file) addLayout(file);
  });

  document.addEventListener('keydown', event => {
    if (state.view !== 'layout' || document.querySelector('dialog[open]')) return;
    const typing = event.target.matches?.('input[type=text], textarea');
    if (!typing && (event.metaKey || event.ctrlKey) && !event.shiftKey && event.key.toLowerCase() === 'z') {
      event.preventDefault();
      undo();
    }
  });
  window.addEventListener('beforeunload', event => {
    if (state.view === 'layout' && editor.dirty) event.preventDefault();
  });

  renderLayoutList();
})();
