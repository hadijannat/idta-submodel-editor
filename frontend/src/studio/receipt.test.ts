// @vitest-environment node
import { hash } from './integrity';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { payloadDigest, profile, reviewed } from '../../tests/buyerFixtures';
import { inspectDelivery } from './api';
import { BuyerProblem } from './buyerRequest';
import { verifyInspection } from './receipt';
import type { Buyer, Inspection } from './types';

const sha = (text: string) => hash(new TextEncoder().encode(text));
const original = (buyer: Buyer) => new File([JSON.stringify(buyer)], 'request.json');
const product = new File(['{}'], 'valve.aasx');

function sample(): Inspection {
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
const check = (r: Inspection, file = product, order = original(r.buyer)) =>
  verifyInspection(r, order, file, new AbortController().signal);

afterEach(() => vi.unstubAllGlobals());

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
        r.requirements![0].rules = [];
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
        Object.assign(r, { issues: [{ severity: 'note' }] });
      },
    ],
  ];
  it.each(corruptions)('rejects a response with %s', async (_, change) => {
    const r = sample();
    change(r);
    await expect(check(r)).rejects.toThrow(BuyerProblem);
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
    r.passed = true;
    r.issues = [];
    await expect(check(r, zip)).rejects.toThrow(BuyerProblem);
  });

  it('rejects oversized or malformed choices before uploading anything', async () => {
    const send = vi.fn();
    vi.stubGlobal('fetch', send);
    const signal = new AbortController().signal;
    for (const request of [
      new File(['{}'], 'order.txt'),
      new File(['x'.repeat(65537)], 'order.json'),
    ]) {
      await expect(inspectDelivery(request, product, signal)).rejects.toThrow(BuyerProblem);
    }
    await expect(
      inspectDelivery(original(profile()), new File(['x'], 'bad.exe'), signal)
    ).rejects.toThrow(BuyerProblem);
    expect(send).not.toHaveBeenCalled();
  });

  it('a delayed response after cancellation cannot return a verdict', async () => {
    const controller = new AbortController();
    vi.stubGlobal('fetch', async () => {
      controller.abort();
      return Response.json(sample());
    });
    await expect(
      inspectDelivery(original(profile()), product, controller.signal)
    ).rejects.toMatchObject({ name: 'AbortError' });
  });
});
