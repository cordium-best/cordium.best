// Loaded before the page is drawn, so the right colours show from the start.
(() => {
  const root = document.documentElement;
  const night = matchMedia('(prefers-color-scheme: dark)');
  root.classList.add('js');

  function savedTheme() {
    try {
      const theme = localStorage.getItem('cordium-theme');
      return theme === 'light' || theme === 'dark' ? theme : null;
    } catch (error) {
      return null;
    }
  }

  function setTheme(theme) {
    root.dataset.theme = theme;
    const colour = document.querySelector('meta[name=theme-color]');
    if (colour) colour.content = theme === 'dark' ? '#151412' : '#ffffff';
    document.querySelectorAll('.theme-toggle').forEach(button => {
      button.setAttribute('aria-label', theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme');
    });
  }

  const deviceTheme = () => (night.matches ? 'dark' : 'light');
  setTheme(savedTheme() || deviceTheme());
  night.addEventListener('change', () => { if (!savedTheme()) setTheme(deviceTheme()); });

  document.addEventListener('DOMContentLoaded', () => {
    setTheme(root.dataset.theme);
    document.querySelectorAll('.theme-toggle').forEach(button => {
      button.addEventListener('click', () => {
        const theme = root.dataset.theme === 'dark' ? 'light' : 'dark';
        setTheme(theme);
        try {
          localStorage.setItem('cordium-theme', theme);
        } catch (error) {
          // The theme still changes for this page when browser storage is blocked.
        }
      });
    });
  });
})();
