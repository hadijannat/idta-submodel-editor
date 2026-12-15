// Read a saved English Content Hub page. JSDOM does not run scripts or fetch subresources.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';
import { JSDOM, VirtualConsole } from 'jsdom';

const [, , file, date, mode] = process.argv;
assert(
  file && /^\d{4}-\d{2}-\d{2}$/.test(date) && (!mode || mode === '--check'),
  'node scripts/build-idta-hub.mjs saved-page.html YYYY-MM-DD [--check]'
);
assert.equal(new Date(date).toISOString().slice(0, 10), date);
const source = readFileSync(file);
const sourceUrl = 'https://industrialdigitaltwin.org/en/content-hub/submodels';
const sha256 = createHash('sha256').update(source).digest('hex');
const { document } = new JSDOM(source.toString('utf8'), {
  url: sourceUrl,
  virtualConsole: new VirtualConsole(),
}).window;
const unique = new Set();
const rows = Array.from(document.querySelectorAll('[data-sort-status]'), (entry) => {
  const values = [
    ...entry.querySelectorAll(':scope > div:nth-of-type(2) > div:first-child > *'),
  ].map((cell) => cell.textContent.trim().replace(/\s+/g, ' '));
  const [title, number, version, status] = values;
  assert(
    title &&
      title === entry.dataset.sortName &&
      number === entry.dataset.sort &&
      status === entry.dataset.sortStatus,
    'The Hub row layout changed. Review the saved source.'
  );
  assert(
    /^02\d{3}(-\d+)?$/.test(number) && /^\d+\.\d+(\.\d+)?$/.test(version),
    'Unexpected number or version for ' + title
  );
  const key = number + '/' + version;
  assert(!unique.has(key), 'Duplicate Hub row ' + key);
  unique.add(key);
  return { number, title, version, status: status || 'No status shown' };
});
assert(rows.length, 'No Hub entries found.');
rows.sort(
  (a, b) =>
    a.number.localeCompare(b.number, 'en') ||
    a.version.localeCompare(b.version, 'en', { numeric: true })
);
const target = new URL('../src/studio/idta-hub.json', import.meta.url);
const result = { url: sourceUrl, sha256, retrieved: date, rows };
if (mode === '--check') {
  assert.deepEqual(JSON.parse(readFileSync(target, 'utf8')), result);
} else {
  const header = JSON.stringify({ url: sourceUrl, sha256, retrieved: date }, null, 2).slice(0, -2);
  const body = rows
    .map(
      (row) =>
        '    {' +
        Object.entries(row)
          .map(([k, v]) => JSON.stringify(k) + ': ' + JSON.stringify(v))
          .join(', ') +
        '}'
    )
    .join(',\n');
  writeFileSync(target, header + ',\n  "rows": [\n' + body + '\n  ]\n}\n');
}
console.log(rows.length + ' IDTA Content Hub entries · ' + sha256);
