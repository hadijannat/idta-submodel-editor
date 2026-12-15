// Keep the generated table usable on GitHub and without JavaScript.
// Material replaces the article during instant navigation, including browser Back.
let scrollRegions;
function enhanceStudioGuides() {
  // Material wraps wide tables in scrolling containers. Make overflow reachable
  // with the keyboard, without turning every short table into a tab stop.
  if (typeof ResizeObserver !== 'undefined') {
    scrollRegions?.disconnect();
    scrollRegions = new ResizeObserver((entries) => {
      for (const { target } of entries) {
        if (target.scrollWidth > target.clientWidth) target.tabIndex = 0;
        else target.removeAttribute('tabindex');
      }
    });
    document
      .querySelectorAll('article .md-typeset__scrollwrap')
      .forEach((el) => scrollRegions.observe(el));
  }
  const section = document.querySelector('article #published-releases');
  const next = section?.nextElementSibling;
  const table = next?.matches('table') ? next : next?.querySelector('table');
  if (!table?.tHead || !table.tBodies.length || table.hasAttribute('data-studio-releases')) return;

  const headers = Array.from(table.tHead.rows[0].cells, (cell) => cell.textContent.trim());
  const rows = Array.from(table.tBodies[0].rows, (row) => {
    const values = Array.from(row.cells, (cell, index) => {
      cell.dataset.label = headers[index];
      return cell.textContent.trim().toLowerCase();
    });
    const [number, title, version] = Array.from(row.cells)
      .slice(0, 3)
      .map((cell) => cell.textContent.trim());
    row.cells[1]
      .querySelector('a')
      ?.setAttribute('aria-label', title + ' · IDTA ' + number + ' ' + version + ' PDF');
    row.cells[2]
      .querySelector('a')
      ?.setAttribute('aria-label', version + ' · IDTA ' + number + ' source files');
    return { row, values, text: 'idta ' + values[0] + ' ' + values[1] + ' v' + values[2] };
  });
  table.setAttribute('data-studio-releases', '');
  table.setAttribute('aria-labelledby', section.id);

  const controls = document.createElement('div');
  controls.className = 'studio-filters';
  const query = document.createElement('input');
  query.type = 'search';
  query.placeholder = 'e.g. 02017 or material';
  const filter = document.createElement('select');
  filter.add(new Option('All results', 'all'));
  filter.add(new Option('Original opens', 'original'));
  filter.add(new Option('Classic checks passed', 'classic'));
  filter.add(new Option('Buyer ZIP passed', 'buyer'));
  filter.add(new Option('Buyer ZIP blocked', 'blocked'));
  const reset = document.createElement('button');
  reset.type = 'button';
  reset.textContent = 'Clear filters';
  const count = document.createElement('span');
  count.setAttribute('role', 'status');
  function label(name, field) {
    const element = document.createElement('label');
    element.append(name, field);
    return element;
  }
  controls.append(
    label('Number, title or version', query),
    label('Check result', filter),
    reset,
    count
  );
  section.after(controls);

  function update() {
    const words = query.value.toLowerCase().trim().split(/\s+/).filter(Boolean);
    let shown = 0;
    for (const { row, values, text } of rows) {
      const match =
        filter.value === 'all' ||
        (filter.value === 'original' && values[3] === 'opens') ||
        (filter.value === 'classic' && values[4] === 'passed') ||
        (filter.value === 'buyer' && values[5] === 'passed') ||
        (filter.value === 'blocked' && values[5] === 'blocked');
      row.hidden = !match || !words.every((word) => text.includes(word));
      if (!row.hidden) shown++;
    }
    count.textContent = shown
      ? shown + ' of ' + rows.length + ' release lines'
      : 'No matches. Try another term or clear the filters.';
  }
  query.addEventListener('input', update);
  filter.addEventListener('change', update);
  reset.addEventListener('click', () => {
    query.value = '';
    filter.value = 'all';
    update();
    query.focus();
  });
  update();
}

if (typeof document$ !== 'undefined') document$.subscribe(enhanceStudioGuides);
else enhanceStudioGuides();
