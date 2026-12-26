// Shows the number behind a bar above the chart. Works with a mouse, a finger and the arrow keys.
for (const list of document.querySelectorAll('[data-bars]')) {
  const readout = document.getElementById(list.dataset.bars || 'readout');
  const bars = [...list.children];
  let current = -1;

  function show(index) {
    bars[current]?.classList.remove('on');
    current = index;
    bars[current]?.classList.add('on');
    readout.textContent = bars[current]?.dataset.value || readout.dataset.hint;
  }

  function nearest(event) {
    const box = list.getBoundingClientRect();
    const index = Math.floor((event.clientX - box.left) / box.width * bars.length);
    show(Math.max(0, Math.min(bars.length - 1, index)));
  }

  list.tabIndex = 0;
  list.addEventListener('pointermove', nearest);
  list.addEventListener('pointerdown', nearest);
  list.addEventListener('pointerleave', event => { if (event.pointerType === 'mouse') show(-1); });
  list.addEventListener('focus', () => { if (current < 0 && list.matches(':focus-visible')) show(bars.length - 1); });
  list.addEventListener('blur', () => show(-1));
  list.addEventListener('keydown', event => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (!step) return;
    event.preventDefault();
    show(Math.max(0, Math.min(bars.length - 1, current + step)));
  });
}
