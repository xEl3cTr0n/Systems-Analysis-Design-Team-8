// Refresh only the read-only regions. Draft filters and the AI form stay in place.
(() => {
  const stats = document.getElementById('pantry_stats');
  if (!stats) return;
  let version = stats.dataset.version;
  let busy = false;

  async function update() {
    if (busy || document.hidden) return;
    busy = true;
    try {
      const response = await fetch(location.pathname + location.search, {
        headers: {'X-Pantry-Version': version}, cache: 'no-store'
      });
      if (response.redirected) {
        location.reload();
        return;
      }
      if (!response.ok || response.status === 204) return;
      const state = await response.json();
      if (String(state.owner) !== stats.dataset.owner) {
        location.reload();
        return;
      }
      for (const [id, markup] of Object.entries(state.fragments)) {
        const region = document.getElementById(id);
        if (region) updateRegion(region, markup);
      }
      version = state.version;
    } catch {
      // A sleeping phone or transient network failure can resume on the next poll.
    } finally {
      busy = false;
    }
  }
  function updateRegion(region, markup) {
    const active = document.activeElement;
    const hadFocus = region.contains(active);
    const activeLink = hadFocus ? active.closest('a')?.getAttribute('href') : null;
    const updated = document.createElement('template');
    updated.innerHTML = markup;

    // Carry progress forward only when the server still returns this recipe
    // with the same instructions.
    const guides = new Map(Array.from(region.querySelectorAll('[data-recipe-id]'),
      guide => [guide.dataset.recipeId, guide]));
    let nextFocus;
    for (const guide of updated.content.querySelectorAll('[data-recipe-id]')) {
      const current = guides.get(guide.dataset.recipeId);
      if (!current) continue;
      const oldSteps = Array.from(current.querySelectorAll('.step-content'));
      const newSteps = Array.from(guide.querySelectorAll('.step-content'));
      if (oldSteps.length !== newSteps.length ||
          oldSteps.some((step, index) => step.textContent !== newSteps[index].textContent)) continue;
      guide.open = current.open;
      if (active === current.querySelector('summary')) nextFocus = guide.querySelector('summary');
      for (const [index, step] of oldSteps.entries()) {
        const oldCheck = step.querySelector('input');
        const newCheck = newSteps[index].querySelector('input');
        newCheck.checked = oldCheck.checked;
        if (active === oldCheck) nextFocus = newCheck;
      }
    }
    region.replaceChildren(updated.content);
    if (hadFocus) {
      nextFocus ||= Array.from(region.querySelectorAll('a'))
        .find(link => activeLink && link.getAttribute('href') === activeLink);
      (nextFocus || region.closest('section')?.querySelector('h2'))?.focus({preventScroll: true});
    }
  }

  setInterval(update, 5000);
  document.addEventListener('visibilitychange', update);
  window.addEventListener('pageshow', update);
})();
