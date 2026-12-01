const form = document.querySelector('#parse');
const endpoint = document.querySelector('#endpoint');
const input = document.querySelector('#file');
const status = document.querySelector('#status');
const display = document.querySelector('#pages');
const downloads = document.querySelector('#downloads');
const cancel = document.querySelector('#cancel');
const saveText = document.querySelector('#text-download');
const saveJson = document.querySelector('#json-download');
let controller;
let viewVersion = 0;
let historyVersion = 0;
const historyList = document.querySelector('#history-list');
const historyStatus = document.querySelector('#history-status');
const historyMore = document.querySelector('#history-more');

async function loadHistory(before) {
  const version = ++historyVersion;
  historyMore.disabled = true;
  try {
    const response = await fetch(before ? `/history?before=${before}` : '/history', { cache: 'no-store' });
    if (!response.ok) throw new Error();
    const data = await response.json();
    if (version !== historyVersion) return;
    if (!before) historyList.replaceChildren();
    for (const entry of data.results) {
      const item = document.createElement('li');
      const open = document.createElement('button');
      const date = document.createElement('time');
      open.type = 'button';
      open.textContent = entry.filename;
      open.addEventListener('click', () => openSaved(entry.id));
      date.dateTime = `${entry.created_at.replace(' ', 'T')}Z`;
      date.textContent = new Date(date.dateTime).toLocaleString();
      item.append(open, date);
      historyList.append(item);
    }
    historyStatus.textContent = historyList.children.length ? '' : 'Parsed documents will be saved here.';
    historyMore.hidden = !data.next_before;
    historyMore.onclick = () => loadHistory(data.next_before);
  } catch {
    if (version === historyVersion) historyStatus.textContent = 'Could not load saved results.';
  } finally {
    if (version === historyVersion) historyMore.disabled = false;
  }
}

async function openSaved(id) {
  if (controller) {
    historyStatus.textContent = 'Wait for the current parse to finish before opening a saved result.';
    return;
  }
  const version = ++viewVersion;
  try {
    const response = await fetch(`/history/${id}`, { cache: 'no-store' });
    if (!response.ok) throw new Error();
    const data = await response.json();
    if (version !== viewVersion) return;
    render(data.result, data.filename);
    historyStatus.textContent = '';
    status.dataset.error = 'false';
    status.textContent = `Opened saved result for ${data.filename}.`;
    document.querySelector('#result-heading').scrollIntoView({ block: 'nearest' });
  } catch {
    if (version === viewVersion) historyStatus.textContent = 'Could not open that saved result.';
  }
}

loadHistory();

endpoint.value = localStorage.getItem('relay-endpoint') || new URL('/parse', location.href).href;
const drop = document.querySelector('#drop');
drop.addEventListener('dragover', event => event.preventDefault());
drop.addEventListener('drop', event => {
  event.preventDefault();
  if (controller || !event.dataTransfer.files.length) return;
  const transfer = new DataTransfer();
  transfer.items.add(event.dataTransfer.files[0]);
  input.files = transfer.files;
  showFile();
});

function showFile() {
  document.querySelector('#filename').textContent = input.files[0]?.name || 'File support depends on your model server.';
}

input.addEventListener('change', showFile);
cancel.addEventListener('click', () => controller?.abort());

function download(name, content, type) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

function render(data, name) {
  display.replaceChildren();
  document.querySelector('#result-heading').textContent = name;
  const pages = Array.isArray(data?.pages) ? data.pages : [data];
  const text = pages.map((page, index) => {
    const body = typeof page === 'string' ? page : page?.markdown ?? page?.text ?? JSON.stringify(page, null, 2);
    const panel = document.createElement('details');
    const title = document.createElement('summary');
    const content = document.createElement('pre');
    title.textContent = `Page ${page?.page ?? index + 1}`;
    content.textContent = body;
    panel.open = index === 0;
    panel.append(title, content);
    display.append(panel);
    return typeof body === 'string' ? body : JSON.stringify(body, null, 2);
  });
  document.querySelector('#empty').hidden = true;
  downloads.hidden = false;
  saveText.onclick = () => download(`${name}.txt`, text.join('\n\n'), 'text/plain;charset=utf-8');
  saveJson.onclick = () => download(`${name}.json`, JSON.stringify(data, null, 2), 'application/json');
  return pages.length;
}

form.addEventListener('submit', async event => {
  event.preventDefault();
  const file = input.files[0];
  if (controller || !file) return;
  viewVersion++;
  status.dataset.error = 'false';
  let url;
  try {
    url = new URL(endpoint.value);
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) throw new Error();
  } catch {
    status.dataset.error = 'true';
    status.textContent = 'Enter an HTTP or HTTPS endpoint without embedded credentials.';
    return;
  }
  localStorage.setItem('relay-endpoint', url.href);
  controller = new AbortController();
  const submit = form.querySelector('[type=submit]');
  submit.disabled = input.disabled = endpoint.disabled = true;
  cancel.hidden = false;
  downloads.hidden = true;
  display.replaceChildren();
  document.querySelector('#empty').hidden = true;
  status.textContent = 'Waiting for the model server…';
  const payload = new FormData();
  payload.append('file', file);
  try {
    const response = await fetch(url, { method: 'POST', body: payload, signal: controller.signal, redirect: 'error' });
    const raw = await response.text();
    let result = raw;
    if (response.headers.get('content-type')?.includes('json')) result = JSON.parse(raw);
    if (!response.ok) throw new Error(result?.error || `Server returned HTTP ${response.status}.`);
    const count = render(result, file.name);
    const received = `Received ${count} ${count === 1 ? 'result' : 'results'}.`;
    cancel.hidden = true;
    status.textContent = `${received} Saving locally…`;
    try {
      const saved = await fetch('/history', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ filename: file.name, result })
      });
      if (!saved.ok) throw new Error();
      status.textContent = `${received} Saved locally.`;
      await loadHistory();
    } catch {
      status.dataset.error = 'true';
      status.textContent = `${received} Could not save locally. You can still download it.`;
    }
  } catch (error) {
    status.dataset.error = String(error.name !== 'AbortError');
    status.textContent = error.name === 'AbortError' ? 'Stopped waiting for the response.' : error instanceof TypeError ? 'Could not reach the endpoint. Check the URL and the server’s browser access settings.' : error.message;
    document.querySelector('#empty').hidden = false;
  } finally {
    controller = undefined;
    submit.disabled = input.disabled = endpoint.disabled = false;
    cancel.hidden = true;
  }
});
