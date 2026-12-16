import { aliases, companionKey, pea, queryFilter, templateText } from './release-search.js';

// Keep the generated table usable on GitHub and without JavaScript.
// Material replaces the article during instant navigation, including browser Back.
let scrollRegions;
function enhanceStudioGuides() {
  // Keep wide tables and code samples reachable with the keyboard. Leave
  // explicit author-defined tab stops alone.
  if (typeof ResizeObserver !== 'undefined') {
    scrollRegions?.disconnect();
    scrollRegions = new ResizeObserver((entries) => {
      for (const { target } of entries) {
        if (target.scrollWidth > target.clientWidth) {
          if (!target.hasAttribute('tabindex')) {
            target.tabIndex = 0;
            target.dataset.studioScroll = '';
          }
        } else if (target.hasAttribute('data-studio-scroll')) {
          target.removeAttribute('tabindex');
          delete target.dataset.studioScroll;
        }
      }
    });
    document
      .querySelectorAll('article .md-typeset__scrollwrap, article pre > code')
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
    const pdf = row.cells[1].querySelector('a');
    pdf?.setAttribute('aria-label', title + ' · IDTA ' + number + ' ' + version + ' PDF');
    const specification = pdf?.title || '';
    // Match the catalogue's repository-relative path, including cover revisions.
    const path = decodeURIComponent(pdf?.pathname || '').replace(/^.*\/published\//, 'published/');
    row.cells[2]
      .querySelector('a')
      ?.setAttribute('aria-label', version + ' · IDTA ' + number + ' source files');
    // The two guides bundled in this release share a single source row.
    const secondary = companionKey(number, version);
    const text = templateText(
      'IDTA',
      number,
      title,
      specification,
      aliases[number],
      version,
      secondary && pea.terms
    );
    return { row, values, number, version, text, path, secondary };
  });
  table.setAttribute('data-studio-releases', '');
  table.setAttribute('aria-labelledby', section.id);

  const controls = document.createElement('div');
  controls.className = 'studio-filters';
  const query = document.createElement('input');
  query.type = 'search';
  query.placeholder = 'e.g. DPP or 02017 v1.2';
  const filter = document.createElement('select');
  filter.add(new Option('All results', 'all'));
  const checks = new Map([
    ['original', { label: 'Original opens', column: 3, result: 'opens' }],
    ['unopened', { label: 'Original blocked', column: 3, result: 'blocked' }],
    ['classic', { label: 'Classic checks passed', column: 4, result: 'passed' }],
    ['check', { label: 'Classic checks need attention', column: 4, result: 'check' }],
    ['buyer', { label: 'Buyer ZIP passed', column: 5, result: 'passed' }],
    ['blocked', { label: 'Buyer ZIP blocked', column: 5, result: 'blocked' }],
    ['ineligible', { label: 'Buyer ZIP ineligible', column: 5, result: 'n/a' }],
  ]);
  for (const [value, check] of checks) filter.add(new Option(check.label, value));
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
    const search = queryFilter(query.value);
    const check = checks.get(filter.value);
    let shown = 0;
    for (const { row, values, number, version, text, path, secondary } of rows) {
      const match = !check || values[check.column] === check.result;
      const found = search.accepts(number, version, text, path || text, secondary, path);
      row.hidden = !match || !found;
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
