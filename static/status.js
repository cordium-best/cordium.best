const statusElements = {
  live: document.querySelector('#status-live'),
  lines: document.querySelector('#status-lines'),
  reserved: document.querySelector('#status-reserved'),
  storage: document.querySelector('#status-storage'),
  heading: document.querySelector('#health-heading'),
  description: document.querySelector('#health-description'),
  application: document.querySelector('#status-application'),
  publishing: document.querySelector('#status-publishing'),
  database: document.querySelector('#status-database'),
  queue: document.querySelector('#status-queue'),
  checked: document.querySelector('#status-checked'),
  dot: document.querySelector('.health-dot'),
  error: document.querySelector('#status-update-error'),
};
let updateTimer;
let updateInProgress = false;

function formatStorage(bytes) {
  for (const [size, unit] of [[1000000000000, 'TB'], [1000000000, 'GB'], [1000000, 'MB'], [1000, 'KB']]) {
    if (bytes >= size) return `${(bytes / size).toFixed(1)} ${unit}`;
  }
  return `${bytes.toLocaleString('en-US')} B`;
}

async function updateStatus() {
  clearTimeout(updateTimer);
  if (document.hidden || updateInProgress) return;
  updateInProgress = true;
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 7000);
  try {
    const response = await fetch('/status.json', {
      cache: 'no-store', credentials: 'omit', signal: controller.signal,
      headers: { Accept: 'application/json' },
    });
    if (![200, 503].includes(response.status)) throw new Error('Status unavailable');
    const data = await response.json();
    if (typeof data.healthy !== 'boolean' || typeof data.database_ok !== 'boolean' ||
        typeof data.queue_delayed !== 'boolean' || !/^\d{2}:\d{2}:\d{2} UTC$/.test(data.checked_at)) {
      throw new Error('Invalid status response');
    }
    if (data.statistics !== null && !['live', 'lines', 'reserved', 'html_bytes'].every(key =>
      Number.isSafeInteger(data.statistics?.[key]) && data.statistics[key] >= 0)) {
      throw new Error('Invalid statistics');
    }
    statusElements.live.textContent = data.statistics ? data.statistics.live.toLocaleString('en-US') : '—';
    statusElements.lines.textContent = data.statistics ? data.statistics.lines.toLocaleString('en-US') : '—';
    statusElements.reserved.textContent = data.statistics ? data.statistics.reserved.toLocaleString('en-US') : '—';
    statusElements.storage.textContent = data.statistics ? formatStorage(data.statistics.html_bytes) : '—';
    const paused = data.publishing?.paused === true;
    statusElements.publishing.textContent = paused ? 'Paused' : 'Open';
    statusElements.heading.textContent = !data.healthy ? 'Service needs attention' : paused ? 'Publishing is paused' : 'Current checks are passing';
    statusElements.description.textContent = data.healthy && paused ? `Existing pages remain available. ${data.publishing.message}` : data.healthy
      ? 'The application and database are responding, with no publication waiting over a minute.'
      : 'Some checks are delayed or unavailable. Keep a copy of your HTML and check again shortly.';
    statusElements.application.textContent = 'Responding';
    statusElements.database.textContent = data.database_ok ? 'Reachable' : 'Unavailable';
    statusElements.queue.textContent = !data.database_ok ? 'Could not check' : data.queue_delayed ? 'Delayed' : 'No prolonged waits';
    statusElements.dot.classList.toggle('health-warning', !data.healthy || paused);
    statusElements.checked.textContent = data.checked_at;
    statusElements.error.hidden = true;
  } catch (error) {
    statusElements.error.textContent = 'Could not refresh. The values above are from the last successful check. Retrying automatically.';
    statusElements.error.hidden = false;
  } finally {
    clearTimeout(timeout);
    updateInProgress = false;
    if (!document.hidden) updateTimer = setTimeout(updateStatus, 10000);
  }
}

document.addEventListener('visibilitychange', () => {
  clearTimeout(updateTimer);
  if (!document.hidden) updateStatus();
});
updateTimer = setTimeout(updateStatus, 10000);
