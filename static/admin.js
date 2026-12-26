const showPassword = document.querySelector('#show-password');
if (showPassword) {
  showPassword.hidden = false;
  showPassword.addEventListener('click', () => {
    const password = document.querySelector('#password');
    const show = password.type === 'password';
    password.type = show ? 'text' : 'password';
    showPassword.textContent = show ? 'Hide' : 'Show';
    showPassword.setAttribute('aria-label', show ? 'Hide password' : 'Show password');
    showPassword.setAttribute('aria-pressed', String(show));
  });
}

// The back button must not bring back an admin page from before signing out.
window.addEventListener('pageshow', event => {
  if (event.persisted) location.reload();
});
