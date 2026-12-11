(() => {
  const pantry = document.getElementById('pantry');
  const meals = document.getElementById('meals');
  if (!pantry || !meals) return;

  const title = document.getElementById('kitchen-title');
  const description = document.getElementById('kitchen-description');
  const links = document.querySelectorAll('[data-kitchen-nav]');
  let section = 'pantry';
  function showSection() {
    if (['', '#pantry'].includes(location.hash)) section = 'pantry';
    if (['#recipes', '#ai'].includes(location.hash)) section = 'recipes';
    const recipes = section === 'recipes';
    pantry.hidden = recipes;
    meals.hidden = !recipes;
    title.textContent = recipes ? 'What can I make?' : 'My pantry';
    description.textContent = recipes
      ? 'Find a meal that fits your ingredients and your evening.'
      : 'See what you have and what to use next.';
    for (const link of links) {
      const current = link.dataset.kitchenNav === section;
      link.toggleAttribute('data-current', current);
      if (current) link.setAttribute('aria-current', 'location');
      else link.removeAttribute('aria-current');
    }
  }

  for (const link of links) {
    link.hash = link.dataset.kitchenNav;
    link.addEventListener('click', event => {
      if (event.button !== 0 || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
      event.preventDefault();
      if (location.hash !== link.hash) history.pushState(null, '', link.hash);
      showSection();
      const heading = document.getElementById(link.dataset.kitchenNav === 'pantry' ? 'inventory-title' : 'recipe-section-title');
      heading.focus();
      heading.scrollIntoView({block: 'nearest'});
    });
  }

  function updateSection() {
    showSection();
    if (location.hash === '#ai') document.getElementById('ai')?.scrollIntoView();
  }

  window.addEventListener('popstate', updateSection);
  window.addEventListener('hashchange', updateSection);
  updateSection();

  const controls = document.getElementById('inventory-controls');
  const search = document.getElementById('inventory-search');
  const filters = document.getElementById('inventory-filters');
  const inventory = document.getElementById('pantry_items');
  const status = document.getElementById('inventory-results');
  const empty = document.getElementById('inventory-empty');
  let active = 'all';

  function filterItems() {
    const query = search.value.trim().toLocaleLowerCase();
    const rows = inventory.querySelectorAll('[data-item-location]');
    let count = 0;
    for (const row of rows) {
      const locationMatches = active === 'all' || row.dataset.itemLocation === active ||
        (active === 'soon' && row.dataset.useSoon === 'true');
      const nameMatches = row.querySelector('h3').textContent.toLocaleLowerCase().includes(query);
      row.hidden = !locationMatches || !nameMatches;
      if (!row.hidden) count += 1;
    }
    controls.hidden = rows.length === 0;
    empty.hidden = count > 0;
    const text = `${count} ingredient${count === 1 ? '' : 's'} shown`;
    if (status.textContent !== text) status.textContent = text;
  }

  filters.addEventListener('click', event => {
    const option = event.target.closest('[data-filter]');
    if (!option) return;
    active = option.dataset.filter;
    for (const button of filters.children) button.setAttribute('aria-pressed', String(button === option));
    filterItems();
  });
  search.addEventListener('input', filterItems);
  new MutationObserver(filterItems).observe(inventory, {childList: true});
  filterItems();
})();
