function setTheme(theme) {
  document.documentElement.dataset.theme = theme;
  document.querySelectorAll('.theme-toggle').forEach(button => {
    const dark = theme === 'dark';
    const icon = dark
      ? '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/>'
      : '<path d="M20.5 13A8.5 8.5 0 0 1 11 3.5 8.5 8.5 0 1 0 20.5 13Z"/>';
    button.innerHTML = '<svg class="theme-icon" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">' + icon + '</svg><span>' + (dark ? 'Light' : 'Dark') + '</span>';
    button.setAttribute('aria-label', dark ? 'Switch to light theme' : 'Switch to dark theme');
  });
}

try {
  setTheme(localStorage.getItem('cordium-theme') === 'light' ? 'light' : 'dark');
} catch (error) {
  setTheme('dark');
}

document.addEventListener('DOMContentLoaded', () => {
  setTheme(document.documentElement.dataset.theme);
  document.querySelectorAll('.theme-toggle').forEach(button => {
    button.addEventListener('click', () => {
      document.documentElement.classList.add('theme-changing');
      clearTimeout(window.cordiumThemeTimer);
      window.cordiumThemeTimer = setTimeout(() => document.documentElement.classList.remove('theme-changing'), 300);
      const theme = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
      setTheme(theme);
      try {
        localStorage.setItem('cordium-theme', theme);
      } catch (error) {
        // Theme selection remains available when browser storage is disabled.
      }
    });
  });
});
