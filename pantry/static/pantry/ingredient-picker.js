(() => {
  const picker = document.getElementById('ingredient-picker');
  const input = document.getElementById('id_display_name');
  const data = document.getElementById('ingredient-picker-data');
  if (!picker || !input || !data) return;

  const labels = {
    produce: 'Produce', protein: 'Protein', dairy: 'Dairy', grain: 'Grains',
    canned: 'Canned goods', frozen: 'Frozen', pantry: 'Pantry staples',
  };
  const entries = JSON.parse(data.textContent).map(entry => ({
    name: entry.name,
    category: Object.hasOwn(labels, entry.category) ? entry.category : 'other',
  }));
  const categories = document.getElementById('ingredient-categories');
  const results = document.getElementById('ingredient-results');
  const status = document.getElementById('ingredient-results-status');
  const pager = document.getElementById('ingredient-pager');
  const previous = document.getElementById('ingredient-prev');
  const next = document.getElementById('ingredient-next');
  const pageSize = 6;
  let category = 'all';
  let offset = 0;

  function showResults() {
    const terms = input.value.trim().toLocaleLowerCase().split(/\s+/);
    const matches = entries.filter(entry => (
      (category === 'all' || entry.category === category) &&
      terms.every(term => entry.name.toLocaleLowerCase().includes(term))
    ));
    const visible = matches.slice(offset, offset + pageSize);
    results.replaceChildren(...visible.map(entry => {
      const row = document.createElement('li');
      const option = document.createElement('button');
      option.type = 'button';
      option.className = 'picker-option';
      option.textContent = entry.name;
      option.addEventListener('click', () => {
        input.value = entry.name;
        category = 'all';
        offset = 0;
        input.focus();
        showResults();
        status.textContent = `${entry.name} selected.`;
      });
      row.append(option);
      return row;
    }));
    for (const button of categories.children) {
      button.setAttribute('aria-pressed', String(button.dataset.category === category));
    }
    status.textContent = matches.length
      ? `Showing ${offset + 1}–${offset + visible.length} of ${matches.length}`
      : 'No catalog matches. Try another category or keep the name you typed.';
    pager.hidden = matches.length <= pageSize;
    previous.disabled = offset === 0;
    next.disabled = offset + pageSize >= matches.length;
  }

  for (const [value, label] of Object.entries({all: 'All ingredients', ...labels, other: 'Other'})) {
    if (value !== 'all' && !entries.some(entry => entry.category === value)) continue;
    const button = document.createElement('button');
    button.type = 'button';
    button.dataset.category = value;
    button.className = 'filter-option';
    button.textContent = label;
    button.addEventListener('click', () => {
      category = value;
      offset = 0;
      showResults();
    });
    categories.append(button);
  }

  input.addEventListener('input', () => {
    offset = 0;
    showResults();
  });
  for (const [button, change] of [[previous, -pageSize], [next, pageSize]]) {
    button.addEventListener('click', () => {
      offset += change;
      showResults();
      if (button.disabled) (change < 0 ? next : previous).focus();
    });
  }
  input.removeAttribute('list');
  input.setAttribute('aria-describedby', [input.getAttribute('aria-describedby'), 'ingredient-picker-help'].filter(Boolean).join(' '));
  picker.hidden = false;
  showResults();
})();
