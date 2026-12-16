import { readFileSync } from 'node:fs';
import { gunzipSync } from 'node:zlib';
import { quickStarts } from './studioFixtures';
import type { Catalogue, Plan, PublishedGuide } from '../src/studio/types';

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

export const registry: Catalogue = { ...quickStarts, ...index };
