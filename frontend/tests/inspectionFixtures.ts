import { payloadDigest, profile, reviewed } from './buyerFixtures';
import { quickStarts } from './studioFixtures';
import type { Buyer, Inspection } from '../src/studio/types';

export const original = (buyer: Buyer) => new File([JSON.stringify(buyer)], 'request.json');
export const product = new File(['{}'], 'valve.aasx');

export function sample(): Inspection {
  const buyer = profile();
  const base = reviewed();
  return {
    studioInspection: 1,
    checkedAt: '2026-03-16T13:00:00Z',
    scope: 'Local checks only.',
    buyer,
    buyerSha256: base.buyerSha256!,
    original: { size: original(buyer).size, sha256: base.buyerSha256! },
    reader: {
      status: 'passed',
      engine: 'test reader',
      identifiersMatch: true,
      attachmentsMatch: true,
      modelMatches: true,
      firstDifference: null,
      identifiables: 2,
      attachments: 0,
    },
    input: { kind: 'product', size: 2, sha256: payloadDigest },
    size: 2,
    sha256: payloadDigest,
    engine: 'test model',
    format: 'aasx-json',
    target: '3.1',
    targetBasis: 'buyer-request',
    passed: true,
    issues: [],
    omittedIssues: 0,
    requirements: base.requirements,
    requestMatch: 'bare',
    enclosed: null,
    parts: [],
    ids: ['shell', 'asset', 'submodel'],
    templates: ['02006'],
    definitions: 0,
    legacyIec61360: 0,
    materialIdDifferences: [],
    templateSources: [
      {
        number: '02006',
        title: 'Digital Nameplate',
        version: '4.0',
        semanticId: 'urn:nameplate',
        sha256: 'c'.repeat(64),
        submodel: 0,
      },
    ],
  };
}
export const catalogue = {
  ...quickStarts,
  '02006': {
    ...quickStarts['02006'],
    version: '4.0',
    sha256: 'c'.repeat(64),
    semanticId: 'urn:nameplate',
  },
};
