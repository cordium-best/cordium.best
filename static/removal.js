document.querySelector('#removal-form').addEventListener('submit', async event => {
  event.preventDefault();
  const status = document.querySelector('#removal-status');
  const button = event.currentTarget.querySelector('button');
  let projectId = document.querySelector('#project-id').value.trim();
  try {
    if (/^https?:\/\//.test(projectId)) {
      const url = new URL(projectId);
      if (url.origin !== location.origin) throw new Error('Use a page link on cordium.best.');
      projectId = url.pathname.slice(1);
    }
    if (!/^[a-z0-9]{12}$/.test(projectId)) throw new Error('Enter a 12-character page ID or its public link.');
    button.disabled = true;
    status.textContent = 'Verifying the secret and removing your page…';
    const response = await fetch(`/api/projects/${projectId}`, {
      method: 'DELETE', credentials: 'omit',
      headers: { Authorization: `Bearer ${document.querySelector('#removal-secret').value.trim()}` }
    });
    let data;
    try {
      data = await response.json();
    } catch (error) {
      throw new Error('Could not confirm removal. Check your link and try again.');
    }
    if (!response.ok) throw new Error(data.error || 'Removal could not complete. Please try again.');
    status.textContent = data.message;
    document.querySelector('#removal-secret').value = '';
  } catch (error) {
    status.textContent = error.message || 'The connection was interrupted. Please try again.';
  } finally {
    button.disabled = false;
  }
});
