(() => {
  const retry = document.querySelector('[data-retry]');
  if (!retry) return;
  let remaining = Math.ceil(Number(retry.dataset.retry));
  if (!Number.isFinite(remaining) || remaining <= 0) return;
  const label = seconds => (seconds === 1 ? '1 second' : `${seconds} seconds`);
  const tick = () => {
    if (remaining <= 0) {
      retry.textContent = 'a moment';
      return;
    }
    retry.textContent = label(remaining);
    remaining -= 1;
    window.setTimeout(tick, 1000);
  };
  tick();
})();
