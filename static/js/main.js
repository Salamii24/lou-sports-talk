// Episode archive: search, team filter and "show more".
// Every episode is already in the page HTML (good for Google); this only hides/shows rows.
(function () {
  var list = document.getElementById('eplist');
  if (!list) return;

  var rows = Array.prototype.slice.call(list.children);
  var q = document.getElementById('q');
  var more = document.getElementById('more');
  var status = document.getElementById('status');
  var chips = Array.prototype.slice.call(document.querySelectorAll('.chips button'));
  var PAGE = 25;
  var shown = PAGE;
  var team = 'all';

  var wanted = new URLSearchParams(location.search).get('team');
  if (wanted && chips.some(function (c) { return c.dataset.team === wanted; })) team = wanted;

  function apply() {
    var term = q.value.trim().toLowerCase();
    var matches = 0;
    chips.forEach(function (c) { c.setAttribute('aria-pressed', String(c.dataset.team === team)); });
    rows.forEach(function (r) {
      var okTeam = team === 'all' || r.dataset.teams.split(' ').indexOf(team) !== -1;
      var okText = !term || r.dataset.search.indexOf(term) !== -1;
      if (okTeam && okText) { matches++; r.hidden = matches > shown; }
      else { r.hidden = true; }
    });
    more.hidden = matches <= shown;
    status.textContent = matches === 0
      ? 'No episodes match that search.'
      : matches + (matches === 1 ? ' episode' : ' episodes');
  }

  q.addEventListener('input', function () { shown = PAGE; apply(); });
  chips.forEach(function (c) {
    c.addEventListener('click', function () { team = c.dataset.team; shown = PAGE; apply(); });
  });
  more.addEventListener('click', function () { shown += PAGE; apply(); });
  apply();
})();
