import type { Catalogue, Draft, FilePart, QuickCode, Template } from '../src/studio/types';

export const draft = (id: string, files: FilePart[] = []): Draft => ({
  id,
  files,
  rev: 1,
  label: id,
  environment: {},
  format: 'aasx-json',
  buyer: null,
  target: '3.1',
  history: [],
  citations: [],
  updated: 1,
});

// The catalogue contract also requires the five quick starts. Keep them
// distinct from any installed guide summaries.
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

export const quickStarts: Catalogue = {
  '02006': quick('02006'),
  '02003': quick('02003'),
  '02004': quick('02004'),
  '02034': quick('02034'),
  '02066': quick('02066'),
};
