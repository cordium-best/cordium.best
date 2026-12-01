const settingsForm = document.querySelector('.settings-form');

settingsForm?.addEventListener('invalid', event => {
  const section = event.target.closest('details');
  if (section) section.open = true;
}, true);

for (const input of document.querySelectorAll('[data-upload-limit]')) {
  const description = document.querySelector(`[data-limit-description="${input.id}"]`);
  input.addEventListener('input', () => {
    if (!input.validity.valid) {
      description.textContent = 'Enter a whole number from 1 to 10,000.';
      return;
    }
    const route = input.dataset.uploadLimit === 'MCP' ? 'AI-client' : 'website or REST API';
    description.textContent = `${Number(input.value).toLocaleString('en-US')} ${route} publishing attempts per IP, each hour.`;
  });
}

const publishingForm = document.querySelector('.publishing-control-form');
if (publishingForm) {
  const mode = publishingForm.querySelector('[name="publishing_mode"]');
  const start = publishingForm.querySelector('[name="pause_start"]');
  const end = publishingForm.querySelector('[name="pause_end"]');
  const timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  publishingForm.querySelectorAll('[data-schedule-zone]').forEach(label => { label.textContent = timeZone; });
  for (const input of publishingForm.querySelectorAll('[data-schedule-date]')) {
    if (input.dataset.utc) {
      const date = new Date(input.dataset.utc);
      const part = value => String(value).padStart(2, '0');
      input.value = `${date.getFullYear()}-${part(date.getMonth()+1)}-${part(date.getDate())}T${part(date.getHours())}:${part(date.getMinutes())}`;
    }
  }
  function updateScheduleFields() {
    start.disabled = mode.value !== 'scheduled';
    start.required = mode.value === 'scheduled';
    end.disabled = mode.value === 'open';
    end.required = mode.value === 'scheduled';
  }
  mode.addEventListener('change', updateScheduleFields);
  updateScheduleFields();
  publishingForm.addEventListener('submit', () => {
    for (const input of [start, end]) {
      const hidden = publishingForm.querySelector(`[name="${input.name}_utc"]`);
      hidden.value = !input.disabled && input.value ? new Date(input.value).toISOString() : '';
    }
  });
}
