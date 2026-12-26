const select = selector => document.querySelector(selector);
async function sleep(milliseconds) {
  const until = Date.now() + milliseconds;
  while (Date.now() < until) await new Promise(resolve => setTimeout(resolve, Math.min(until - Date.now(), 2147483647)));
}
const publishButton = select('#submit');
let currentPublication = null;
let currentSecret = null;
let requestInProgress = false;
let pendingSubmission = null;

function showError(message) {
  select('#error').textContent = message;
  select('#error').hidden = false;
}

function hideError() {
  select('#error').hidden = true;
}

function showProgress(message) {
  select('#progress').hidden = false;
  select('#progress-text').textContent = message;
}

function retryDelay(response) {
  const value = response.headers.get('Retry-After');
  const seconds = /^\d+$/.test(value || '') ? Number(value) : Math.max(1, (Date.parse(value) - Date.now()) / 1000 || 1);
  return seconds * 1000 + 100 + Math.random() * 900;
}

async function readResponse(response, message) {
  try {
    return await response.json();
  } catch (error) {
    throw new Error(message);
  }
}

function validatePublication(publication) {
  if (!/^[a-z0-9]{12}$/.test(publication.id)) throw new Error('The server returned an invalid publication ID.');
  const url = new URL(publication.url);
  if (url.origin !== location.origin || url.pathname !== `/${publication.id}`) throw new Error('Could not verify the returned public link.');
  return publication;
}

async function checkStatus(publication) {
  select('#resume').hidden = true;
  for (let attempt = 0; attempt < 60; attempt += 1) {
    showProgress(publication.queued_ahead > 0 ? `Saved in the queue. ${publication.queued_ahead} publication(s) ahead of yours.` : 'Saved in the queue. Waiting for a publication worker.');
    await sleep(1000 + Math.random() * 500);
    const response = await fetch(`/api/publications/${publication.id}`, { credentials: 'omit', cache: 'no-store' });
    if (response.status === 429 || response.status === 503) {
      const delay = retryDelay(response);
      showProgress(`Publication is saved. Checking again after ${Math.ceil(delay / 1000)} seconds.`);
      await sleep(delay);
      continue;
    }
    if (!response.ok) throw new Error('Could not check publication status. Your HTML may still be queued. Use “Check publication again”.');
    publication = validatePublication(await readResponse(response, 'Could not check publication status. Your HTML is saved; check again in a moment.'));
    currentPublication = publication;
    if (publication.state === 'published') return publication;
    if (publication.state === 'deleted') throw new Error('This publication has been removed.');
  }
  throw new Error('Your page is still queued. Your HTML is saved; check again in a moment.');
}

function showPublication(publication) {
  const link = select('#public-link');
  link.href = publication.url;
  link.textContent = publication.url;
  select('#result-title').textContent = publication.state === 'published' ? 'Your idea has an address.' : 'Saved. Waiting to go live.';
  select('#deletion-secret').value = currentSecret || '';
  select('#copy-secret').disabled = !currentSecret;
  select('#download-secret').disabled = !currentSecret;
  select('#secret-warning').textContent = currentSecret ? 'Copy or download this secret before leaving this page.' : 'The secret is shown only on the original submission response. It cannot be recovered from a status check.';
  select('#result').hidden = false;
}

async function publish() {
  if (requestInProgress) return;
  requestInProgress = true;
  publishButton.disabled = true;
  select('#error').hidden = true;
  try {
    if (!select('#html').value.trim()) throw new Error('Paste some HTML or choose an HTML file first.');
    const body = JSON.stringify({ title: select('#title').value, html: select('#html').value });
    if (pendingSubmission && pendingSubmission.body !== body) throw new Error('The previous submission needs a status check before you change its content. Reload to start a separate publication.');
    pendingSubmission ||= { body, key: crypto.randomUUID() };
    showProgress('Sending your HTML. This page will be public.');
    let response;
    for (let attempt = 0; attempt < 4; attempt += 1) {
      response = await fetch('/api/projects', {
        method: 'POST', credentials: 'omit',
        headers: { 'Content-Type': 'application/json', 'Idempotency-Key': pendingSubmission.key },
        body: pendingSubmission.body
      });
      if (response.status !== 429 && response.status !== 503) break;
      if (attempt === 3) break;
      const details = await response.clone().json().catch(() => ({}));
      if (details.error_code === 'publishing_paused' && !details.resume_at) {
        pendingSubmission = null;
        throw new Error(`${details.error} Your HTML has not been accepted. Try again after publishing resumes.`);
      }
      const delay = retryDelay(response);
      const time = new Date(Date.now() + delay).toLocaleString();
      const reason = typeof details.error === 'string' ? details.error : response.status === 429 ? 'A publishing limit was reached.' : 'Publishing is temporarily unavailable.';
      showProgress(`${reason} Retrying at ${time}.`);
      await sleep(delay);
    }
    const data = await readResponse(response, 'Could not confirm publication. Retry the same submission to check safely.');
    if (!response.ok) {
      if (response.status < 500 && response.status !== 429) pendingSubmission = null;
      throw new Error(data.error || 'Publishing could not complete. Please try again.');
    }
    const previousId = currentPublication?.id;
    currentPublication = validatePublication(data);
    currentSecret = data.deletion_secret || (previousId === data.id ? currentSecret : null);
    showPublication(currentPublication);
    if (currentPublication.state === 'queued') currentPublication = await checkStatus(currentPublication);
    if (currentPublication.state !== 'published') throw new Error('This publication is no longer available.');
    showPublication(currentPublication);
    pendingSubmission = null;
    select('#progress').hidden = true;
    select('#result').focus({ preventScroll: true });
    select('#result').scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth', block: 'start' });
  } catch (error) {
    select('#progress').hidden = true;
    showError(error.message || 'The connection was interrupted. Retry the same submission to avoid creating another page.');
    if (currentPublication?.state === 'queued') select('#resume').hidden = false;
  } finally {
    requestInProgress = false;
    publishButton.disabled = false;
  }
}

select('#upload').addEventListener('submit', event => {
  event.preventDefault();
  publish();
});

const htmlInput = select('#html');
const editorStats = select('#editor-stats');

function updateEditorStats() {
  if (!editorStats || !htmlInput) return;
  const value = htmlInput.value;
  const lines = value ? value.split(/\r\n|\r|\n/).length : 0;
  const characters = value.length;
  editorStats.textContent = `${lines.toLocaleString()} ${lines === 1 ? 'line' : 'lines'} · ${characters.toLocaleString()} ${characters === 1 ? 'character' : 'characters'}`;
}

htmlInput.addEventListener('input', updateEditorStats);
updateEditorStats();

const editorPanel = select('.editor-panel');
let dragDepth = 0;
const isFileDrag = event => Array.from(event.dataTransfer?.types || []).includes('Files');
editorPanel.addEventListener('dragenter', event => {
  if (!isFileDrag(event)) return;
  event.preventDefault();
  dragDepth += 1;
  editorPanel.classList.add('is-dragging');
});
editorPanel.addEventListener('dragover', event => {
  if (!isFileDrag(event)) return;
  event.preventDefault();
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'copy';
});
editorPanel.addEventListener('dragleave', event => {
  if (!isFileDrag(event)) return;
  dragDepth = Math.max(0, dragDepth - 1);
  if (!dragDepth) editorPanel.classList.remove('is-dragging');
});
editorPanel.addEventListener('drop', async event => {
  if (!isFileDrag(event)) return;
  event.preventDefault();
  dragDepth = 0;
  editorPanel.classList.remove('is-dragging');
  const file = event.dataTransfer?.files?.[0];
  if (!file) return;
  if (!/\.html?$/i.test(file.name) && file.type !== 'text/html') {
    showError('Drop an .html or .htm file, or paste the code below.');
    return;
  }
  try {
    htmlInput.value = await file.text();
    if (!select('#title').value) select('#title').value = file.name.replace(/\.html?$/i, '');
    hideError();
    updateEditorStats();
  } catch (error) {
    showError('The file could not be read. Try pasting your HTML.');
  }
});

document.addEventListener('keydown', event => {
  if ((event.ctrlKey || event.metaKey) && event.key === 'Enter' && !event.defaultPrevented) {
    event.preventDefault();
    select('#upload').requestSubmit();
  }
});

select('#resume').addEventListener('click', async () => {
  if (!currentPublication || requestInProgress) return;
  requestInProgress = true;
  try {
    currentPublication = await checkStatus(currentPublication);
    showPublication(currentPublication);
    select('#progress').hidden = true;
    select('#error').hidden = true;
    pendingSubmission = null;
  } catch (error) {
    showError(error.message);
    select('#resume').hidden = false;
  } finally {
    requestInProgress = false;
  }
});

select('#file').addEventListener('change', async event => {
  const file = event.target.files[0];
  if (!file) return;
  try {
    select('#html').value = await file.text();
    if (!select('#title').value) select('#title').value = file.name.replace(/\.html?$/i, '');
    hideError();
    updateEditorStats();
  } catch (error) {
    showError('The file could not be read. Try pasting your HTML.');
  }
});

select('#example').addEventListener('click', () => {
  select('#title').value = 'A small hello';
  select('#html').value = `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="dark">
  <title>A small hello</title>
  <style>
    * { box-sizing: border-box; }
    body {
      margin: 0;
      min-height: 100vh;
      min-height: 100svh;
      display: grid;
      place-items: center;
      padding: 32px 20px;
      background: #151412;
      color: #f2eee7;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      text-align: center;
    }
    main {
      width: min(100%, 680px);
      overflow: hidden;
      padding: 0;
      border: 1px solid #403a30;
      border-radius: 24px;
      background: #211f1b;
    }
    .window-bar {
      display: flex;
      align-items: center;
      justify-content: center;
      position: relative;
      min-height: 52px;
      border-bottom: 1px solid #403a30;
      color: #b5ab9c;
      font-size: 12px;
    }
    .window-dots { position: absolute; left: 20px; display: flex; gap: 6px; }
    .window-dots i { width: 6px; height: 6px; border-radius: 50%; background: #403a30; }
    .content { padding: clamp(36px, 7vw, 64px) 24px 48px; }
    .spark {
      display: grid;
      place-items: center;
      width: 48px;
      height: 48px;
      margin: 0 auto 24px;
      border: 1px solid #403a30;
      border-radius: 16px;
      color: #edbd77;
      font-size: 28px;
    }
    .eyebrow {
      margin: 0 0 16px;
      color: #b5ab9c;
      font-size: 12px;
      font-weight: 600;
      letter-spacing: 0.12em;
      text-transform: uppercase;
    }
    h1 {
      margin: 0 0 24px;
      font-size: clamp(40px, 9vw, 68px);
      font-weight: 700;
      letter-spacing: -0.05em;
      line-height: 1.08;
    }
    h1 span { color: #edbd77; }
    .message {
      max-width: 30ch;
      margin: 0 auto;
      color: #bcb4a8;
      font-size: clamp(16px, 3vw, 18px);
      line-height: 1.7;
    }
    .signature {
      margin: 0;
      padding: 18px 24px;
      border-top: 1px solid #403a30;
      color: #b5ab9c;
      font-size: 12px;
    }
  </style>
</head>
<body>
  <main>
    <div class="window-bar"><span class="window-dots" aria-hidden="true"><i></i><i></i><i></i></span>hello.html</div>
    <div class="content">
    <div class="spark" aria-hidden="true">✳</div>
    <p class="eyebrow">A small hello</p>
    <h1>Hello, <span>world.</span></h1>
    <p class="message">Every good idea starts somewhere. This little corner of the web is yours.</p>
    </div>
    <p class="signature">Made with a little HTML. Shared with cordium.</p>
  </main>
</body>
</html>`;
  select('#html').focus();
  updateEditorStats();
});

async function copyText(button, text) {
  try {
    await navigator.clipboard.writeText(text);
    const original = button.textContent;
    button.textContent = 'Copied';
    setTimeout(() => { button.textContent = original; }, 2000);
  } catch (error) {
    showError('Clipboard access is unavailable. Select the text and copy it manually.');
  }
}

select('#copy-link').addEventListener('click', event => copyText(event.currentTarget, currentPublication.url));
select('#copy-secret').addEventListener('click', event => copyText(event.currentTarget, currentSecret));
select('#download-secret').addEventListener('click', () => {
  if (!currentSecret || !currentPublication) return;
  const instructions = `cordium publication\nPublic link: ${currentPublication.url}\n\nPRIVATE deletion secret: ${currentSecret}\n\nKeep this file private. Anyone with the secret can delete this page.\nRemove it at ${location.origin}/remove\nThe secret cannot be recovered.\n`;
  const url = URL.createObjectURL(new Blob([instructions], { type: 'text/plain' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = `cordium-${currentPublication.id}-removal.txt`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});

select('#copy-prompt').addEventListener('click', event => copyText(event.currentTarget, select('#cordium-prompt').value));
