// A page deleted here also leaves the "Your pages" list on the home page.
function forgetPage(projectId) {
  try {
    const pages = JSON.parse(localStorage.getItem('cordium-pages'));
    if (Array.isArray(pages)) localStorage.setItem('cordium-pages', JSON.stringify(pages.filter(page => page?.id !== projectId)));
  } catch (error) {
    // The page is gone either way; only the list in this browser stays as it was.
  }
}

document.querySelector('#removal-form').addEventListener('submit', async event => {
  event.preventDefault();
  const status = document.querySelector('#removal-status');
  const button = event.currentTarget.querySelector('button');
  const fail = message => {
    status.classList.add('err');
    status.textContent = message;
  };
  status.classList.remove('err');
  let projectId = document.querySelector('#project-id').value.trim();
  try {
    if (projectId.startsWith(`${location.host}/`)) projectId = `${location.origin}/${projectId.slice(location.host.length + 1)}`;
    if (/^https?:\/\//.test(projectId)) {
      let url;
      try {
        url = new URL(projectId);
      } catch (error) {
        throw new Error('That link doesn’t look right. Copy it again.');
      }
      if (url.host !== location.host) throw new Error('Use a page link on cordium.best.');
      projectId = url.pathname.slice(1);
    }
    if (!/^[a-z0-9]{12}$/.test(projectId)) throw new Error('Enter a 12-character page ID or its public link.');
    button.disabled = true;
    status.textContent = 'Checking the key and removing your page…';
    let response;
    try {
      response = await fetch(`/api/projects/${projectId}`, {
        method: 'DELETE', credentials: 'omit',
        headers: { Authorization: `Bearer ${document.querySelector('#removal-secret').value.trim()}` }
      });
    } catch (error) {
      throw new Error('The connection dropped. Check your internet, then try again.');
    }
    const data = await response.json().catch(() => null);
    if (response.status === 403) throw new Error('That deletion key is invalid for this page. Copy the whole key and try again.');
    if (!response.ok) throw new Error(data?.error || 'Removal could not complete. Please try again.');
    if (!data) throw new Error('Could not confirm removal. Check your link and try again.');
    status.textContent = 'Page removed. Copies can stay reachable for about 5 minutes.';
    document.querySelector('#removal-secret').value = '';
    forgetPage(projectId);
  } catch (error) {
    fail(error.message);
  } finally {
    button.disabled = false;
  }
});
