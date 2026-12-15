import { readFileSync } from 'node:fs';
import { gunzipSync } from 'node:zlib';
import type { Catalogue, Plan, PublishedGuide, QuickCode, Template } from '../src/studio/types';

// Read exactly the plans that ship in the backend. The browser only downloads
// a single selection and cannot import these files from the frontend bundle.
const root = '../backend/app/services/studio/resources/guides/';
export const index: Record<string, PublishedGuide> = JSON.parse(
  readFileSync(root + 'index.json', 'utf8')
);
export const bytes = (key: string) => gunzipSync(readFileSync(root + key + '.json.gz'));
export const guide = (key: string) => ({
  ...index[key],
  plan: JSON.parse(bytes(key).toString()) as Plan,
});

// The catalogue contract also requires the five quick starts. Keep them
// distinct from the installed summaries under test.
function quick(number: QuickCode): Template {
  return {
    number,
    title: 'Test ' + number,
    version: '1.0',
    sha256: '0'.repeat(64),
    semanticId: 'urn:test:quick:' + number,
    environment: {},
  };
}

export const registry: Catalogue = {
  '02006': quick('02006'),
  '02003': quick('02003'),
  '02004': quick('02004'),
  '02034': quick('02034'),
  '02066': quick('02066'),
  ...index,
};
