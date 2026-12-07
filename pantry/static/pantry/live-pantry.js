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
        document.getElementById(id).innerHTML = markup;
      }
      version = state.version;
    } catch {
      // A sleeping phone or transient network failure can resume on the next poll.
    } finally {
      busy = false;
    }
  }
  setInterval(update, 5000);
  document.addEventListener('visibilitychange', update);
  window.addEventListener('pageshow', update);
})();
