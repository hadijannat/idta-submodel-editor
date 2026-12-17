// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { payloadDigest, profile } from '../../tests/buyerFixtures';
import { original, product, sample, catalogue } from '../../tests/inspectionFixtures';
import { BuyerProblem } from './buyerRequest';
import { hash } from './integrity';
import { verifyInspection } from './receipt';
import type { Inspection } from './types';

const sha = (text: string) => hash(new TextEncoder().encode(text));
const check = (r: Inspection, file = product, order = original(r.buyer)) =>
  verifyInspection(r, order, file, new AbortController().signal, catalogue);

describe('independent incoming report', () => {
  it('distinguishes the raw original file from the request fingerprint', async () => {
    const r = sample();
    await check(r);
    const json = JSON.stringify(r.buyer, null, 2);
    r.original = { sha256: await sha(json), size: new Blob([json]).size };
    await check(r, product, new File([json], 'explicit.json'));
    const stale = json.replace('Buyer A', 'Buyer B');
    r.original.sha256 = await sha(stale);
    await expect(check(r, product, new File([stale], 'explicit.json'))).rejects.toThrow(
      BuyerProblem
    );
    await expect(check(sample(), new File(['[]'], 'valve.aasx'))).rejects.toThrow(BuyerProblem);
  });

  const corruptions: [string, (r: Inspection) => void][] = [
    [
      'request hash',
      (r) => {
        r.buyerSha256 = payloadDigest;
      },
    ],
    [
      'raw hash',
      (r) => {
        r.original.sha256 = payloadDigest;
      },
    ],
    [
      'product hash',
      (r) => {
        r.sha256 = 'b'.repeat(64);
      },
    ],
    [
      'size',
      (r) => {
        r.input.size = 1;
      },
    ],
    [
      'reader',
      (r) => {
        r.reader.status = 'not-tested';
      },
    ],
    [
      'attachments',
      (r) => {
        r.reader.attachments = 1;
      },
    ],
    [
      'invented match',
      (r) => {
        r.reader.identifiables = 10;
      },
    ],
    [
      'unidentified template',
      (r) => {
        r.templates = [null];
        r.templateSources = [];
      },
    ],
    [
      'missing source',
      (r) => {
        r.templateSources = [];
      },
    ],
    [
      'duplicate source',
      (r) => {
        r.templateSources.push(r.templateSources[0]);
      },
    ],
    [
      'changed release',
      (r) => {
        r.templateSources[0].version = '3.0';
      },
    ],
    [
      'changed source hash',
      (r) => {
        r.templateSources[0].sha256 = 'd'.repeat(64);
      },
    ],
    [
      'changed reference',
      (r) => {
        r.templateSources[0].semanticId = 'urn:unknown';
      },
    ],
    [
      'unfamiliar group',
      (r) => {
        Object.assign(r, {
          issues: [{ severity: 'warning', group: 'constructor', path: '', message: 'Advice' }],
        });
      },
    ],
    [
      'missing result',
      (r) => {
        r.requirements = [];
      },
    ],
    [
      'missing guide',
      (r) => {
        r.requirements![0].matches = 0;
      },
    ],
    [
      'extra guide match',
      (r) => {
        r.requirements![0].matches = 3;
        Object.assign(r.requirements![0].rules[0], { checked: 3, satisfied: 3 });
      },
    ],
    [
      'failed rule',
      (r) => {
        r.requirements![0].rules[0].passed = false;
      },
    ],
    [
      'missing path',
      (r) => {
        r.requirements![0].rules[0].field = 'Different';
      },
    ],
    [
      'contradictory status',
      (r) => {
        r.passed = false;
      },
    ],
    [
      'malformed material identifiers',
      (r) => {
        Object.assign(r, { materialIdDifferences: [{}] });
      },
    ],
    [
      'unsolicited bytes',
      (r) => {
        Object.assign(r, { data: 'secret' });
      },
    ],
    [
      'omitted finding',
      (r) => {
        r.omittedIssues = 1;
      },
    ],
    [
      'wrong model basis',
      (r) => {
        r.targetBasis = 'xml-namespace';
      },
    ],
    [
      'wrong model',
      (r) => {
        r.target = '3.0';
      },
    ],
    [
      'inconsistent terms',
      (r) => {
        r.enclosed = r.buyer;
      },
    ],
    [
      'unfamiliar severity',
      (r) => {
        Object.assign(r, {
          issues: [{ severity: 'note', group: 'buyer', path: '', message: 'Check again' }],
        });
      },
    ],
  ];
  it.each(corruptions)('rejects a response with %s', async (_, change) => {
    const r = sample();
    change(r);
    await expect(check(r)).rejects.toThrow(BuyerProblem);
  });

  it('accounts for every instance of the same requested guide on a pass', async () => {
    const r = sample();
    r.templates.push('02006');
    r.ids.push('other');
    r.templateSources.push({ ...r.templateSources[0], submodel: 1 });
    r.reader.identifiables = 3;
    await expect(check(r)).rejects.toThrow(BuyerProblem);
    r.requirements![0].matches = 2;
    Object.assign(r.requirements![0].rules[0], { checked: 2, satisfied: 2 });
    await check(r);
    // A recognized candidate can fail its full reference check on a blocked product.
    r.passed = false;
    r.issues = [{ group: 'template', severity: 'error', path: '', message: 'Wrong reference.' }];
    r.reader = { status: 'not-tested' };
    r.requirements![0].matches = 1;
    await check(r);
  });

  it('accepts a warning only when the independent reader is optional and its finding is visible', async () => {
    const r = sample();
    r.reader = { status: 'unreadable', engine: 'test reader', reason: 'No match' };
    await expect(check(r)).rejects.toThrow(BuyerProblem);
    r.issues = [{ group: 'reader', path: '', severity: 'warning', message: 'No match' }];
    await check(r);
    r.buyer = { ...r.buyer, require: ['reader'] };
    r.original = { size: original(r.buyer).size, sha256: await sha(JSON.stringify(r.buyer)) };
    r.buyerSha256 = r.original.sha256;
    await expect(check(r)).rejects.toThrow(BuyerProblem);
    r.passed = false;
    r.issues = [{ group: 'buyer', path: '', severity: 'error', message: 'No match' }];
    await check(r);
  });

  it('blocks absent or different enclosed terms even with the same name and revision', async () => {
    const r = sample();
    const zip = new File(['zip'], 'buyer.zip');
    r.input = { kind: 'zip', sha256: await sha('zip'), size: 3 };
    r.targetBasis = 'delivery-report';
    r.enclosed = profile();
    r.requestMatch = 'matched';
    await check(r, zip);
    r.enclosed.guides[0].rules[0].note = 'Changed';
    await expect(check(r, zip)).rejects.toThrow(BuyerProblem);
    r.requestMatch = 'different';
    await expect(check(r, zip)).rejects.toThrow(BuyerProblem);
    r.passed = false;
    r.issues = [{ severity: 'error', group: 'buyer', path: 'request', message: 'Terms differ.' }];
    r.reader = { status: 'not-tested' };
    await check(r, zip);
    r.enclosed = null;
    r.requestMatch = 'missing';
    await check(r, zip);
    r.reader = sample().reader;
    r.passed = true;
    r.issues = [];
    await expect(check(r, zip)).rejects.toThrow(BuyerProblem);
  });
});
