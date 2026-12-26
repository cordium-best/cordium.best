const $ = selector => document.querySelector(selector);
const $$ = selector => document.querySelectorAll(selector);
const home = $('#home');
const panel = $('#panel');
const code = $('#html');
const nameField = $('#title');
const fileInput = $('#file');
const submitButton = $('#submit');
const submitLabel = submitButton.querySelector('span');
const arrow = $('#arrow').innerHTML;
const calm = matchMedia('(prefers-reduced-motion: reduce)');
const split = matchMedia('(min-width: 700px) and (orientation: landscape)');
const limitBytes = Math.round(Number(panel.dataset.limitMb) * 1000000);
const limitLabel = `${Math.floor(Number(panel.dataset.limitMb) * 100) / 100} MB`;
const NOT_HTML = 'What you copied isn’t HTML. Copy the whole code, then try again.';

const pageUrl = id => `${location.origin}/${id}`;
const pageLabel = id => `${location.host}/${id}`;

let sayTimer;
function say(message) {
  $('#say').textContent = message;
  $('#say').classList.add('on');
  clearTimeout(sayTimer);
  sayTimer = setTimeout(() => $('#say').classList.remove('on'), 3500);
}

async function copyText(text, done, blocked = 'Copying is blocked here. Press and hold the text instead.') {
  try {
    await navigator.clipboard.writeText(text);
    say(done);
  } catch (error) {
    say(blocked);
  }
}

function setMessage(selector, message) {
  $(selector).textContent = message || '';
  $(selector).hidden = !message;
}

/* Your pages: names, links and deletion keys, kept only in this browser. */

const PAGES_KEY = 'cordium-pages';
let memoryPages = []; // Pages that browser storage refused to keep.

function storedPages() {
  try {
    const list = JSON.parse(localStorage.getItem(PAGES_KEY));
    return Array.isArray(list) ? list.filter(page => page && /^[a-z0-9]{12}$/.test(page.id)) : [];
  } catch (error) {
    return [];
  }
}

function allPages() {
  const stored = storedPages();
  return [...memoryPages.filter(page => !stored.some(other => other.id === page.id)), ...stored];
}

// Always start from what is stored now, so two open tabs never drop each other's keys.
function changePages(change) {
  const next = change(allPages());
  let saved = false;
  try {
    const text = JSON.stringify(next);
    localStorage.setItem(PAGES_KEY, text);
    saved = localStorage.getItem(PAGES_KEY) === text;
  } catch (error) {
    // Storage is blocked or full. The caller tells people to keep the key themselves.
  }
  if (saved) {
    memoryPages = [];
  } else {
    const stored = storedPages();
    memoryPages = next.filter(page => !stored.some(other => other.id === page.id));
  }
  renderPages();
  return saved;
}

const updatePage = (id, values) => changePages(list => list.map(page => (page.id === id ? { ...page, ...values } : page)));
const forgetPage = id => changePages(list => list.filter(page => page.id !== id));

const SHORT_LIST = 5;
let showAllPages = false;

function renderPages() {
  const list = allPages();
  const shown = showAllPages || list.length <= SHORT_LIST ? list : list.slice(0, SHORT_LIST - 1);
  $('#mine').hidden = !list.length;
  $('#all-pages').hidden = shown.length === list.length;
  $('#all-pages').textContent = `Show all ${list.length} pages`;
  $('#pages').replaceChildren(...shown.map(page => {
    const item = document.createElement('li');
    const button = document.createElement('button');
    const text = document.createElement('span');
    const title = document.createElement('b');
    const detail = document.createElement('small');
    button.type = 'button';
    title.textContent = page.name || 'Untitled page';
    detail.textContent = page.waiting ? 'Waiting to go online' : pageLabel(page.id);
    text.append(title, detail);
    button.append(text);
    button.insertAdjacentHTML('beforeend', arrow);
    button.addEventListener('click', () => openPageSheet(page.id));
    item.append(button);
    return item;
  }));
  if (sheetPage) fillPageSheet();
}

$('#all-pages').addEventListener('click', () => {
  showAllPages = true;
  renderPages();
  $$('#pages button')[SHORT_LIST - 1]?.focus();
});
addEventListener('storage', event => {
  if (event.key === PAGES_KEY || event.key === null) renderPages();
});

/* Moving between start, check and done. The phone's own back button works everywhere. */

let at = 'start';
let sending = false; // The upload itself is under way, so leaving could lose the key.
let lastPublished = null;
let closingSheet = null;
let opening = null;

function fitPanel() {
  const covered = !split.matches && at !== 'start';
  home.inert = covered;
  document.body.style.overflow = covered ? 'hidden' : '';
  document.documentElement.style.setProperty('--dock', `${at === 'start' && !split.matches ? panel.offsetHeight : 230}px`);
}
new ResizeObserver(() => { if (at === 'start') fitPanel(); }).observe(panel);
split.addEventListener('change', fitPanel);

function show(next) {
  if (next === 'done' && !lastPublished) next = 'start';
  if (next === at) return;
  const previous = at;
  const from = panel.getBoundingClientRect();
  if (previous === 'check') leaveCheck();
  at = next;
  panel.dataset.s = next;
  fitPanel();
  // Slides, and never animates the cut corner itself: some phones keep drawing the last animated shape.
  opening?.cancel();
  opening = null;
  if (!split.matches && previous === 'start' && !calm.matches && panel.animate) {
    opening = panel.animate(
      [{ transform: `translateY(${from.top}px)` }, { transform: 'none' }],
      { duration: 280, easing: 'cubic-bezier(.25,.8,.25,1)' }
    );
  }
  if (next === 'start') {
    const draft = Boolean(code.value.trim());
    const name = nameField.value.trim();
    $('#resume').hidden = !draft;
    $('#resume').textContent = name ? `Continue with “${name.length > 28 ? `${name.slice(0, 27).trim()}…` : name}”` : 'Continue with your page';
    $('#paste').classList.toggle('main', !draft);
    $('#paste').classList.toggle('second', draft);
    setMessage('#oops', '');
    fitPanel();
    $(draft ? '#resume' : '#paste').focus({ preventScroll: true });
  }
  if (next === 'check') {
    showTab(!code.value.trim());
    refreshControls();
    if (submission?.unsure) setMessage('#error', 'We’re not sure your last try arrived. Try again to check. You won’t get a second page.');
    $('#leave').focus({ preventScroll: true });
  }
  if (next === 'done') {
    $('#result-title').focus({ preventScroll: true });
    $('#done').scrollTop = 0;
  }
}

function step(next, replace = false) {
  history[replace ? 'replaceState' : 'pushState']({ s: next }, '');
  show(next);
}

if (history.state?.s) history.replaceState({ s: 'start' }, '');

addEventListener('popstate', event => {
  const open = $('dialog[open]');
  if (open) open.close();
  if (closingSheet) {
    closingSheet.resolve();
    closingSheet = null;
  }
  const next = event.state?.s || 'start';
  if (sending) {
    if (next !== 'check') history.pushState({ s: 'check' }, '');
    return;
  }
  show(next);
});

function openSheet(dialog) {
  if ($('dialog[open]')) return;
  dialog.showModal();
  history.pushState({ s: at }, '');
}

function closeSheet() {
  if (!$('dialog[open]')) return Promise.resolve();
  if (!closingSheet) {
    closingSheet = {};
    closingSheet.promise = new Promise(resolve => { closingSheet.resolve = resolve; });
    history.back();
  }
  return closingSheet.promise;
}

$$('[data-sheet]').forEach(link => {
  link.setAttribute('role', 'button');
  link.setAttribute('aria-haspopup', 'dialog');
  link.addEventListener('click', event => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    openSheet($(`#${link.dataset.sheet}`));
  });
  link.addEventListener('keydown', event => {
    if (event.key !== ' ') return;
    event.preventDefault();
    link.click();
  });
});
$$('[data-shut]').forEach(button => button.addEventListener('click', closeSheet));
$$('dialog').forEach(dialog => {
  dialog.addEventListener('cancel', event => {
    event.preventDefault();
    closeSheet();
  });
  dialog.addEventListener('close', () => { if (dialog.id === 'one') sheetPage = null; });
  dialog.addEventListener('click', event => {
    if (event.target !== dialog) return;
    const box = dialog.getBoundingClientRect();
    if (event.clientY < box.top || event.clientY > box.bottom || event.clientX < box.left || event.clientX > box.right) closeSheet();
  });
});
$$('[data-copy]').forEach(button => button.addEventListener('click', async () => {
  const text = button.closest('dialog').querySelector('pre').textContent;
  await closeSheet();
  copyText(text, button.dataset.copy);
}));

/* Getting the page in. */

const isHtml = text => /<(!doctype|[a-z][a-z0-9-]*)[\s>/]/i.test(text);

// AI chats wrap code in ``` marks and add text around it. A page that starts with a tag is left alone.
function unwrap(text) {
  const trimmed = text.trim();
  if (trimmed.startsWith('<')) return trimmed;
  const blocks = [...trimmed.matchAll(/^[ \t]*```[^\n`]*\n([\s\S]*?)(?:^[ \t]*```[ \t]*$|$(?![\s\S]))/gm)]
    .map(match => match[1].trim())
    .filter(isHtml);
  if (!blocks.length) return trimmed;
  return blocks.find(block => /<!doctype|<html[\s>]/i.test(block)) || blocks.sort((a, b) => b.length - a.length)[0];
}

const parse = text => new DOMParser().parseFromString(text, 'text/html');
const titleOf = text => parse(text).title.trim().slice(0, 120);

function openPage(text, fallbackName = '') {
  setMessage('#oops', '');
  resetSubmission();
  code.value = unwrap(text);
  nameField.value = titleOf(code.value) || fallbackName;
  if (at === 'check') showTab(false);
  else step('check', at === 'done');
}

// An unsent page is never wiped: it stays selected, so pasting replaces it and leaving keeps it.
function writePage() {
  if (at !== 'check') step('check', at === 'done');
  showTab(true);
  code.focus();
  if (!code.readOnly) code.select();
}

function problem(message) {
  if (at === 'start') setMessage('#oops', message);
  else say(message);
}

async function takeFile(file) {
  if (!file || busy) return;
  if (at === 'check' && code.value.trim()) return say('Go back first to open another file.');
  if (!/\.html?$/i.test(file.name) && file.type !== 'text/html') return problem('That isn’t an HTML file. Choose one that ends in .html.');
  if (file.size > limitBytes) return problem(`That file is over ${limitLabel}. Make its images smaller and try again.`);
  try {
    const text = await file.text();
    if (!text.trim()) return problem('That file is empty. Choose another one.');
    openPage(text, file.name.replace(/\.html?$/i, ''));
  } catch (error) {
    problem('That file couldn’t be opened. Try pasting its HTML instead.');
  }
}

$('#paste').addEventListener('click', async () => {
  let text;
  try {
    text = await navigator.clipboard.readText();
  } catch (error) {
    writePage();
    say('Paste your HTML here.');
    return;
  }
  if (!text.trim()) return setMessage('#oops', 'Nothing copied yet. Copy your HTML first, then tap Paste HTML.');
  if (!isHtml(text)) return setMessage('#oops', NOT_HTML);
  openPage(text);
});
$('#write').addEventListener('click', writePage);
$('#resume').addEventListener('click', () => step('check'));
$('#pick').addEventListener('click', () => fileInput.click());
fileInput.addEventListener('change', () => {
  takeFile(fileInput.files[0]);
  fileInput.value = '';
});

addEventListener('paste', event => {
  if ($('dialog[open]')) return;
  const file = event.clipboardData.files[0];
  const text = event.clipboardData.getData('text');
  if (at === 'start') {
    if (file) takeFile(file);
    else if (isHtml(text)) openPage(text);
    else setMessage('#oops', NOT_HTML);
    return;
  }
  // Pasting a whole AI answer into an empty (or fully selected) editor keeps only its HTML.
  if (event.target !== code || code.readOnly || code.selectionStart !== 0 || code.selectionEnd !== code.value.length) return;
  const page = unwrap(text);
  if (page === text.trim() || !isHtml(page)) return;
  event.preventDefault();
  code.value = page;
  code.dispatchEvent(new Event('input'));
});

const hasFile = event => Array.from(event.dataTransfer?.types || []).includes('Files');
function setDragging(on) {
  document.body.classList.toggle('drag', on);
  $('#drop-text').textContent = on ? 'Let go to open it' : 'Drop your HTML file here';
}
addEventListener('dragover', event => {
  if (!hasFile(event)) return;
  event.preventDefault();
  setDragging(true);
});
addEventListener('dragleave', event => { if (!event.relatedTarget) setDragging(false); });
addEventListener('drop', event => {
  if (!hasFile(event)) return;
  event.preventDefault();
  setDragging(false);
  takeFile(event.dataTransfer.files[0]);
});

$('#example').addEventListener('click', () => openPage(`<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width">
<title>Sunday soup club</title>
<style>
  body { margin: 0; min-height: 100vh; display: grid;
         place-content: center; text-align: center;
         font: 20px Georgia, serif;
         background: #23483a; color: #fbe9c6; }
  h1 { font-size: clamp(48px, 13vw, 110px); line-height: 1;
       margin: 0 16px; font-weight: 400; }
  p  { margin: 20px 16px 0; }
</style>
</head>
<body>
  <h1>Sunday<br>soup club</h1>
  <p>Bring a bowl. We start at six.</p>
</body>
</html>`));

/* Check: the preview or the code. */

let frame = null;

function removePreview() {
  frame?.remove();
  frame = null;
}

// A new frame each time: reloading one would add steps to the phone's back button.
function showPreview() {
  removePreview();
  frame = document.createElement('iframe');
  frame.id = 'frame';
  frame.title = 'Preview of your page';
  frame.setAttribute('sandbox', 'allow-scripts allow-forms');
  frame.src = '/preview';
  $('#stage').append(frame);
}
addEventListener('message', event => {
  if (!frame || frame.dataset.filled || event.source !== frame.contentWindow || event.data !== 'ready') return;
  frame.dataset.filled = 'yes';
  frame.contentWindow.postMessage(code.value, '*');
});

function showTab(codeTab) {
  $('#tab-code').setAttribute('aria-selected', codeTab);
  $('#tab-preview').setAttribute('aria-selected', !codeTab);
  $('#tab-code').tabIndex = codeTab ? 0 : -1;
  $('#tab-preview').tabIndex = codeTab ? -1 : 0;
  code.hidden = !codeTab;
  if (codeTab) removePreview();
  else showPreview();
  warnAboutFiles();
}
$('#tab-preview').addEventListener('click', () => showTab(false));
$('#tab-code').addEventListener('click', () => showTab(true));
$('.seg').addEventListener('keydown', event => {
  if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
  const codeTab = code.hidden;
  showTab(codeTab);
  $(codeTab ? '#tab-code' : '#tab-preview').focus();
});

// Files that sit next to the page are not sent with it. Say so before it goes online.
function warnAboutFiles() {
  const missing = new Set();
  parse(code.value).querySelectorAll('img[src],script[src],link[rel~=stylesheet][href],source[src],video[src],audio[src]').forEach(element => {
    const address = (element.getAttribute('src') || element.getAttribute('href') || '').trim();
    if (address && !/^(https?:|data:|blob:|\/\/|#)/i.test(address)) missing.add(address.split(/[?#]/)[0].split('/').pop() || address);
  });
  const names = [...missing];
  const more = names.length > 2 ? ` and ${names.length - 2} more` : '';
  setMessage('#warn', names.length ? `${names.slice(0, 2).join(more ? ', ' : ' and ')}${more} won’t show. Put everything inside the one HTML file.` : '');
}

let inputTimer;
code.addEventListener('input', () => {
  clearTimeout(inputTimer);
  inputTimer = setTimeout(warnAboutFiles, 400);
});

/* Going online. */

let busy = false;
let submission = null; // { body, key, unsure }: what was sent, for safe retries with the same key.
let accepted = null; // The publication the server has saved but not put online yet.
let stopWaiting = null;
let currentRun = 0; // Goes up when a try starts or is left, so an old one can't move the page.

const STOPPED = Symbol('stopped');
class Problem extends Error {}

function resetSubmission() {
  submission = null;
  accepted = null;
  setMessage('#error', '');
  setMessage('#progress-text', '');
}

// Waits in steps, because timers cannot run longer than 24.8 days and stop while a phone sleeps.
async function wait(milliseconds) {
  const until = Date.now() + milliseconds;
  let stopped = false;
  let wake = () => {};
  stopWaiting = () => {
    stopped = true;
    wake();
  };
  try {
    while (!stopped && Date.now() < until) {
      await new Promise(resolve => {
        wake = resolve;
        setTimeout(resolve, Math.min(until - Date.now(), 2147483647));
      });
    }
  } finally {
    stopWaiting = null;
  }
  if (stopped) throw STOPPED;
}

function retryDelay(response) {
  const value = response.headers.get('Retry-After');
  const seconds = /^\d+$/.test(value || '') ? Number(value) : Math.max(1, (Date.parse(value) - Date.now()) / 1000 || 1);
  return seconds * 1000 + 100 + Math.random() * 900;
}

function clock(delay) {
  const time = new Date(Date.now() + delay);
  return delay > 12 * 3600 * 1000
    ? time.toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })
    : time.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

function setProgress(label, amount, message = '') {
  submitLabel.textContent = label;
  submitButton.querySelector('i').style.transform = `scaleX(${amount})`;
  setMessage('#progress-text', message);
}

function refreshControls() {
  const unsure = Boolean(submission?.unsure) && !accepted;
  const locked = busy || unsure || Boolean(accepted);
  code.readOnly = locked;
  nameField.readOnly = locked;
  submitButton.disabled = busy;
  $('#leave').disabled = sending;
  $('#edit').hidden = busy || !unsure;
  if (busy) return;
  submitLabel.innerHTML = accepted ? 'Check again' : unsure ? 'Try again' : `Put it online ${arrow}`;
  submitButton.querySelector('i').style.transform = '';
  setMessage('#progress-text', '');
}

function validatePublication(data) {
  if (!data || !/^[a-z0-9]{12}$/.test(data.id)) throw new Problem('cordium’s answer didn’t look right. Try again to check safely. You won’t get a second page.');
  let url;
  try {
    url = new URL(data.url);
  } catch (error) {
    url = {};
  }
  if (url.origin !== location.origin || url.pathname !== `/${data.id}`) throw new Problem('The link we got back didn’t look right. Try again to check safely. You won’t get a second page.');
  return data;
}

function limitReason(status, data) {
  if (data?.error_code === 'publishing_paused') return data.error;
  if (data?.error_code === 'uploads') return 'You’ve used this hour’s uploads.';
  if (data?.error_code === 'upload-bytes') return 'You’ve sent as much as one hour allows.';
  return status === 429 ? 'cordium has reached its limit for now.' : 'cordium is busy right now.';
}

function rejection(status, data, delay) {
  if (status === 413) return `This page is over ${limitLabel}. Make its images smaller.`;
  if (status === 429) return `${limitReason(status, data)} Try again after ${clock(delay)}.`;
  if (status === 507) return 'cordium is full right now, so your page wasn’t sent. Keep your HTML and try again later.';
  if (status >= 500) return 'cordium didn’t answer properly. Try again in a moment. You won’t get a second page.';
  return data?.error || 'That didn’t work. Check your page and try again.';
}

async function sendPage() {
  for (let attempt = 1; ; attempt += 1) {
    setProgress('Sending your page…', 0.35);
    sending = true;
    refreshControls();
    let response;
    let data;
    try {
      response = await fetch('/api/projects', {
        method: 'POST',
        credentials: 'omit',
        headers: { 'Content-Type': 'application/json', 'Idempotency-Key': submission.key },
        body: submission.body
      });
      data = await response.json().catch(() => null);
    } catch (error) {
      submission.unsure = true;
      throw new Problem('The connection dropped. Check your internet, then try again. You won’t get a second page.');
    } finally {
      sending = false;
      refreshControls();
    }
    if (response.ok) {
      try {
        return validatePublication(data);
      } catch (error) {
        submission.unsure = true;
        throw error;
      }
    }
    const paused = data?.error_code === 'publishing_paused';
    // A server error can hide a page that was saved. Only a clear "no" allows new content.
    if (response.status >= 500 && response.status !== 507 && !paused) submission.unsure = true;
    if (paused && !data.resume_at) throw new Problem(`${data.error} Your page wasn’t sent. Try again later.`);
    const delay = retryDelay(response);
    if ((response.status !== 429 && response.status !== 503) || attempt === 4) throw new Problem(rejection(response.status, data, delay));
    const message = delay < 10000
      ? `${limitReason(response.status, data)} Trying again in a moment.`
      : `${limitReason(response.status, data)} Trying again at ${clock(delay)}. Keep this page open, or go back and try later.`;
    setProgress('Waiting to try again…', 0.35, message);
    await wait(delay);
  }
}

async function waitUntilOnline(run) {
  const stopIfLeft = () => { if (run !== currentRun) throw STOPPED; };
  for (let attempt = 0; attempt < 60; attempt += 1) {
    const ahead = Number(accepted.queued_ahead) || 0;
    setProgress('Saved. Going online…', 0.8, attempt < 3 && !ahead ? '' : `Your page is saved. ${ahead ? `${ahead} ahead of it in line.` : 'It’s next in line.'}`);
    await wait(1000 + Math.random() * 500);
    let response;
    let data;
    try {
      response = await fetch(`/api/publications/${accepted.id}`, { credentials: 'omit', cache: 'no-store' });
      data = await response.json().catch(() => null);
    } catch (error) {
      stopIfLeft();
      setProgress('Saved. Going online…', 0.8, 'Your page is saved. The connection dropped, so we’ll keep checking.');
      await wait(3000);
      continue;
    }
    stopIfLeft();
    if (response.status === 429 || response.status >= 500) {
      const delay = retryDelay(response);
      setProgress('Saved. Going online…', 0.8, 'Your page is saved. Checking again in a moment.');
      await wait(delay);
      continue;
    }
    if (!response.ok) throw new Problem('Your page is saved, but we couldn’t check on it. Check again in a moment.');
    accepted = validatePublication(data);
    if (accepted.state === 'published') return;
    if (accepted.state === 'deleted') {
      forgetPage(accepted.id);
      resetSubmission();
      throw new Problem('This page has been deleted.');
    }
  }
  throw new Problem('Your page is saved and still in line. It goes online by itself. You can check again or leave.');
}

function acceptPublication(data, name) {
  const known = allPages().find(page => page.id === data.id);
  const page = { id: data.id, key: data.deletion_secret || known?.key || null, name, waiting: data.state !== 'published' };
  accepted = data;
  // The key arrives only once, so it is saved before anything else happens.
  changePages(list => [page, ...list.filter(other => other.id !== page.id)]);
}

async function publish() {
  if (busy) return;
  setMessage('#error', '');
  if (!accepted) {
    if (!code.value.trim()) {
      showTab(true);
      code.focus();
      return setMessage('#error', 'Add your HTML first.');
    }
    if (!isHtml(code.value)) {
      showTab(true);
      return setMessage('#error', 'This isn’t HTML yet. Check the code.');
    }
    if (new Blob([code.value]).size > limitBytes) return setMessage('#error', `This page is over ${limitLabel}. Make its images smaller.`);
    const body = JSON.stringify({ title: nameField.value.trim() || titleOf(code.value), html: code.value });
    if (submission?.body !== body) submission = { body, key: crypto.randomUUID(), unsure: false };
  }
  const name = nameField.value.trim() || titleOf(code.value) || 'Untitled page';
  const run = currentRun += 1;
  busy = true;
  refreshControls();
  try {
    if (!accepted) acceptPublication(await sendPage(), name);
    if (accepted.state !== 'published') await waitUntilOnline(run);
    setProgress('Online', 1);
    updatePage(accepted.id, { waiting: false });
    await finish(accepted.id, name);
  } catch (error) {
    if (error === STOPPED || run !== currentRun) return;
    busy = false;
    refreshControls();
    setMessage('#error', error instanceof Problem ? error.message : 'Something went wrong. Try again. You won’t get a second page.');
  } finally {
    if (run === currentRun) {
      busy = false;
      refreshControls();
    }
  }
}

async function finish(id, name) {
  const page = allPages().find(other => other.id === id);
  lastPublished = { id, name, key: page?.key || null };
  $('#what').textContent = name;
  $('#public-link').textContent = pageLabel(id);
  $('#open-link').href = pageUrl(id);
  $('#key-buttons').hidden = !lastPublished.key;
  $('#key-text').textContent = !lastPublished.key
    ? 'The deletion key was lost when the connection dropped. Only the administrator can delete this page.'
    : storedPages().some(other => other.id === id && other.key)
      ? 'This browser remembers the deletion key for you. Save a copy too, in case you clear it or switch device.'
      : 'You need the deletion key, and it’s only shown now. Save it somewhere safe.';
  $('#share').textContent = navigator.share ? 'Share link' : 'Copy link';
  $('#copy-link').hidden = !navigator.share;
  // Closing an open sheet goes one step back, so wait for that before replacing the step.
  await closeSheet();
  resetSubmission();
  code.value = '';
  nameField.value = '';
  busy = false;
  step('done', true);
}

// Runs whenever the check step closes, by its button or the phone's back button.
function leaveCheck() {
  currentRun += 1;
  stopWaiting?.();
  busy = false;
  removePreview();
  if (accepted && accepted.state !== 'published') {
    say('Your page is saved. It goes online by itself.');
    resetSubmission();
    code.value = '';
    nameField.value = '';
    followWaitingPages();
  }
  setMessage('#error', '');
}

$('#upload').addEventListener('submit', event => {
  event.preventDefault();
  publish();
});
$('#leave').addEventListener('click', () => { if (!sending) history.back(); });
$('#edit').addEventListener('click', () => {
  resetSubmission();
  refreshControls();
  say('Your first try may still go online as a separate page.');
});
addEventListener('keydown', event => {
  if ((event.ctrlKey || event.metaKey) && event.key === 'Enter' && at === 'check' && !$('dialog[open]')) {
    event.preventDefault();
    $('#upload').requestSubmit();
  }
});
addEventListener('beforeunload', event => { if (sending) event.preventDefault(); });

// Pages left in line (tab closed, or "Back" while waiting) are checked quietly until they are online.
let following = false;
async function followWaitingPages() {
  if (following) return;
  following = true;
  try {
    for (let round = 0; round < 40; round += 1) {
      const waiting = allPages().filter(page => page.waiting && page.id !== accepted?.id);
      if (!waiting.length) return;
      for (const page of waiting) {
        const response = await fetch(`/api/publications/${page.id}`, { credentials: 'omit', cache: 'no-store' });
        if (!response.ok) continue;
        const { state } = await response.json();
        if (state === 'published') updatePage(page.id, { waiting: false });
        if (state === 'deleted') forgetPage(page.id);
      }
      await new Promise(resolve => setTimeout(resolve, 2000 + round * 500 + Math.random() * 1000));
    }
  } catch (error) {
    // Offline for now. The next visit checks again.
  } finally {
    following = false;
  }
}

/* Online. */

$('#share').addEventListener('click', async () => {
  const url = pageUrl(lastPublished.id);
  if (!navigator.share) return copyText(url, 'Link copied');
  try {
    await navigator.share({ title: lastPublished.name, url });
  } catch (error) {
    if (error.name !== 'AbortError') copyText(url, 'Link copied');
  }
});
$('#copy-link').addEventListener('click', () => copyText(pageUrl(lastPublished.id), 'Link copied'));
$('#copy-secret').addEventListener('click', () => copyText(lastPublished.key, 'Key copied', 'Copying is blocked here. Use Save key instead.'));
$('#download-secret').addEventListener('click', () => {
  const text = `${lastPublished.name}\nLink: ${pageUrl(lastPublished.id)}\nDeletion key: ${lastPublished.key}\n\nTo delete the page, go to ${location.origin}/remove\nKeep this key private. Anyone who has it can delete the page.\n`;
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([text], { type: 'text/plain' }));
  link.download = `cordium-key-${lastPublished.id}.txt`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 5000);
  say('Key saved');
});
$('#again').addEventListener('click', () => history.back());

/* One of your pages. */

let sheetPage = null;
let sureToDelete = false;
let deleting = false;

function openPageSheet(id) {
  sheetPage = id;
  sureToDelete = false;
  setMessage('#one-error', '');
  fillPageSheet();
  openSheet($('#one'));
}

function fillPageSheet() {
  const page = allPages().find(other => other.id === sheetPage);
  if (!page) return;
  $('#one-title').textContent = page.name || 'Untitled page';
  $('#one-link').textContent = pageLabel(page.id);
  $('#one-open').href = pageUrl(page.id);
  $('#one-copy').hidden = Boolean(page.waiting);
  $('#one-open').hidden = Boolean(page.waiting);
  $('#one-key').hidden = !page.key;
  $('#one-delete').hidden = !page.key;
  $('#one-delete').disabled = deleting;
  $('#one-delete').textContent = deleting ? 'Deleting…' : sureToDelete ? 'Delete for good? Tap again' : 'Delete page';
  setMessage('#one-note', page.waiting
    ? 'This page is saved and goes online by itself. The link works after that.'
    : page.key ? '' : 'This browser doesn’t have the deletion key, so only the administrator can delete this page.');
}

$('#one-copy').addEventListener('click', async () => {
  const url = pageUrl(sheetPage);
  await closeSheet();
  copyText(url, 'Link copied');
});
$('#one-key').addEventListener('click', async () => {
  const { key } = allPages().find(page => page.id === sheetPage);
  await closeSheet();
  copyText(key, 'Key copied', 'Copying is blocked here.');
});
$('#one-delete').addEventListener('click', async () => {
  if (deleting) return;
  if (!sureToDelete) {
    sureToDelete = true;
    return fillPageSheet();
  }
  const { id, key } = allPages().find(page => page.id === sheetPage);
  deleting = true;
  setMessage('#one-error', '');
  fillPageSheet();
  let message = '';
  try {
    const response = await fetch(`/api/projects/${id}`, { method: 'DELETE', credentials: 'omit', headers: { Authorization: `Bearer ${key}` } });
    const data = await response.json().catch(() => null);
    if (response.status === 429) message = `Too many tries. Try again after ${clock(retryDelay(response))}.`;
    else if (response.status === 403) message = 'The deletion key didn’t work, so the page is still online.';
    else if (!response.ok || data?.state !== 'deleted') message = 'The page couldn’t be deleted. Try again in a moment.';
  } catch (error) {
    message = 'The connection dropped. Check your internet, then try again.';
  }
  deleting = false;
  sureToDelete = false;
  if (message) {
    if (sheetPage === id) {
      setMessage('#one-error', message);
      fillPageSheet();
    } else {
      say(message);
    }
    return;
  }
  if (sheetPage === id) await closeSheet();
  forgetPage(id);
  if (at === 'done' && lastPublished?.id === id) history.back();
  if (lastPublished?.id === id) lastPublished = null;
  say('Page deleted. Copies can stay reachable for about 5 minutes.');
});

renderPages();
fitPanel();
refreshControls();
followWaitingPages();
