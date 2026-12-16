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
    const specification = pdf?.title.toLowerCase() || '';
    // A printed specification revision can cover several template patches.
    const path = decodeURIComponent(pdf?.pathname || '');
    const filename = path.split('/').pop().toLowerCase();
    const prefix = /^idta[ _-]*(02\d{3}(?:[-_]\d+)*)/.exec(filename)?.[1]?.replace(/_/g, '-');
    const printed = [prefix];
    if (path.endsWith('/Contact Information/1/0/2/IDTA 02002-1-0_Submodel_ContactInformation.pdf'))
      printed.push('02002-1-0-1');
    if (path.endsWith('/DEXPI/1/0/2/IDTA 02012-1-0-2_Submodel_DEXPI.pdf'))
      printed.push('02012-1-0');
    row.cells[2]
      .querySelector('a')
      ?.setAttribute('aria-label', version + ' · IDTA ' + number + ' source files');
    // The Content Hub assigns 02011-1 to the IEC extension alone. Its Git
    // folder and the general hierarchy template both use 02011.
    const alias = number === '02011' && title.includes('81346') ? '02011-1' : '';
    return {
      row,
      values,
      filename,
      printed,
      text: ['idta', values[0], alias, values[1], specification, 'v' + values[2]].join(' '),
    };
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
    const words = query.value
      .toLowerCase()
      .trim()
      .replace(/^idta[-_](?=02\d{3})/, 'idta ')
      .replace(/idta(?=\d)/g, 'idta ')
      // Sensor 4.0 names the series. Sensor v4.0 still requests a release.
      .replace(/\bsensor\s+4\.0\b(?!\.\d)/g, 'sensor4.0')
      .replace(/\bversion\s+(?=\d+\.\d+)/g, '')
      .split(/[\s@]+/)
      .filter(Boolean);
    // A version names a release line or an exact patch. A search for 2.2
    // must not match the last two components of 1.2.2.
    const versions = [];
    const terms = [];
    const codes = [];
    const name = query.value.trim().toLowerCase();
    for (const word of words) {
      if (/^v?\d+\.\d+(\.\d+)?$/.test(word)) versions.push(word.replace(/^v/, ''));
      else if (/^02\d{3}[-_]\d+-\d+(?:-\d+)?$/.test(word)) codes.push(word.replace(/_/g, '-'));
      else if (word !== '·') terms.push(word);
    }
    const check = checks.get(filter.value);
    let shown = 0;
    for (const { row, values, text, filename, printed } of rows) {
      const match = !check || values[check.column] === check.result;
      const release = versions.every(
        (version) => values[2] === version || values[2].startsWith(version + '.')
      );
      const found = name.endsWith('.pdf')
        ? filename === name
        : release &&
          codes.every((code) => printed.includes(code)) &&
          terms.every((word) => text.includes(word));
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
