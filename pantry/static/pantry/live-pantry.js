// Refresh only the read-only regions. Draft filters and the AI form stay in place.
(() => {
  const stats = document.getElementById('pantry_stats');
  if (!stats) return;
  const status = document.getElementById('pantry-sync-status');
  const matches = document.getElementById('pantry_matches');
  const lastMarkup = new Map();
  let version = stats.dataset.version;
  let busy = false;
  let retryAfter = 0;

  function pause(message, hideMatches = false) {
    status.textContent = message;
    if (hideMatches && matches.contains(document.activeElement)) {
      document.getElementById('recipe-section-title').focus();
    }
    if (hideMatches) matches.hidden = true;
    version = '';
    retryAfter = Date.now() + 15000;
  }

  async function update() {
    if (busy || document.hidden || Date.now() < retryAfter) return;
    busy = true;
    try {
      const response = await fetch(location.pathname + location.search, {
        headers: {'X-Pantry-Version': version}, cache: 'no-store'
      });
      if (response.redirected) {
        location.reload();
        return;
      }
      if (response.status === 204) return;
      const isJson = response.headers.get('content-type')?.startsWith('application/json');
      const state = isJson ? await response.json() : {};
      if (state.owner !== undefined && String(state.owner) !== stats.dataset.owner) {
        location.reload();
        return;
      }
      if (!response.ok || !state.fragments) {
        pause(state.error || 'Live updates are paused. We’ll try again shortly.', response.status === 503);
        return;
      }
      for (const [id, markup] of Object.entries(state.fragments)) {
        const region = document.getElementById(id);
        if (!region || lastMarkup.get(id) === markup) continue;
        updateRegion(region, markup);
        lastMarkup.set(id, markup);
      }
      status.textContent = '';
      matches.hidden = false;
      version = state.version;
    } catch {
      pause('Live updates are paused. We’ll try again shortly.');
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

    // Keep the guide open and keep progress for steps whose text still matches.
    const guides = new Map(Array.from(region.querySelectorAll('[data-recipe-id]'),
      guide => [guide.dataset.recipeId, guide]));
    let nextFocus;
    for (const guide of updated.content.querySelectorAll('[data-recipe-id]')) {
      const current = guides.get(guide.dataset.recipeId);
      if (!current) continue;
      const oldSteps = Array.from(current.querySelectorAll('.step-content'));
      const newSteps = Array.from(guide.querySelectorAll('.step-content'));
      guide.open = current.open;
      if (current.contains(active)) nextFocus = guide.querySelector('summary');
      for (const [index, step] of newSteps.entries()) {
        const oldStep = oldSteps[index];
        if (!oldStep) continue;
        const oldCheck = oldStep.querySelector('input');
        const newCheck = step.querySelector('input');
        if (step.textContent === oldStep.textContent) newCheck.checked = oldCheck.checked;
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
