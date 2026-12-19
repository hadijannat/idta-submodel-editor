// SPDX-License-Identifier: MPL-2.0
import type { Library } from '../src/studio/libraryIndex';
import { pea } from '../src/studio/releaseSearch';
import type { Catalogue, PublishedCode, PublishedGuide } from '../src/studio/types';
import { quickStarts } from './studioFixtures';

// A single published file can contain both a module and its companion assembly.
const commit = 'a'.repeat(40);
const sha256 = 'f'.repeat(64);
const path = 'published/MTP/1/0/3';
const primary = 'mtp.aasx';
const version = '1.0.3';
const semanticId = 'urn:example:mtp';

function guide(key: PublishedCode, title: string, semantic: string): PublishedGuide {
  return {
    key,
    number: '02001',
    version,
    title,
    titleDe: title,
    start: [title, title],
    semanticId: semantic,
    reference: { type: 'ExternalReference', keys: [{ type: 'GlobalReference', value: semantic }] },
    source: path + '/' + primary,
    sourceId: 'urn:example:' + key,
    commit,
    sha256,
    planSha256: (key === pea.primary ? '1' : '2').repeat(64),
    templateId: null,
    pdf: null,
  };
}

export const sharedCatalogue: Catalogue = {
  ...quickStarts,
  [pea.primary]: guide(pea.primary, 'Example module', semanticId),
  [pea.key]: guide(pea.key, 'Example assembly', pea.semanticId),
};

export const sharedLibrary: Library = {
  commit,
  entries: [
    {
      number: '02001',
      name: 'MTP',
      title: 'Module Type Package',
      status: 'published',
      releases: [
        {
          version,
          path,
          primary,
          pdf: null,
          files: [{ name: primary, sha256, bytes: 9, opens: true, sample: false }],
          checks: {
            schema: true,
            semanticId,
            preserved: true,
            exported: true,
            reopened: true,
            reader: true,
            instance: true,
            model: true,
            transfer: 'ineligible',
            blockers: [],
          },
        },
      ],
    },
  ],
};
