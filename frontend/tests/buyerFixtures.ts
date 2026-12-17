import clientRelease from '../src/studio/clientRelease.json';
import { examples } from '../src/studio/model';
import type { BuyerRequest, Report } from '../src/studio/types';

export function profile(): BuyerRequest {
  return {
    ...examples[0],
    schemaVersion: 2,
    guides: [
      {
        guide: '02006',
        version: '4.0',
        releaseHash: clientRelease.buyerReleases['02006'],
        rules: [
          {
            field: 'TypeNameOfProduct',
            operator: 'languages',
            scope: 'every',
            severity: 'required',
            values: ['en', 'de-DE'],
            note: 'Use the OEM name.',
          },
        ],
      },
    ],
  };
}
// Independent SHA-256 values for the exact JSON fixtures.
export const payloadDigest = '44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a';
const buyerDigest = '626d02cf5e464dc0476ef2842d6c2216885f3e784c7bcb448a7145297af75029';
export function reviewed(): Report {
  const buyer = profile();
  return {
    ready: true,
    format: buyer.format,
    target: buyer.target,
    buyer,
    engine: 'test',
    parts: [],
    reader: { status: 'passed' },
    issues: [],
    roundtrip: true,
    buyerSha256: buyerDigest,
    templates: ['02006'],
    requirements: [
      {
        guide: '02006',
        matches: 1,
        rules: [
          {
            field: 'TypeNameOfProduct',
            passed: true,
            checked: 1,
            satisfied: 1,
            missing: 0,
            path: '',
          },
        ],
      },
    ],
    data: 'e30=',
    sha256: payloadDigest,
  };
}
