import { assertOutcomes, assertSupported, BuyerProblem, sameRequest } from './buyerRequest';
import { hash } from './integrity';
import { formats } from './language';
import type { Buyer, Catalogue, Guide, Inspection } from './types';

const count = (n: number) => Number.isSafeInteger(n) && n >= 0;
const digest = (v: string) => typeof v === 'string' && /^[a-f0-9]{64}$/.test(v);

function reject(): never {
  throw new BuyerProblem(
    'The inspection does not match these files or contains incomplete results. Select both originals and inspect again.',
    'Die Prüfung passt nicht zu diesen Dateien oder ist unvollständig. Beide Originale auswählen und erneut prüfen.'
  );
}

function checkReader(receipt: Inspection) {
  const { reader, buyer, passed, format, parts, definitions, templates } = receipt;
  const packaged = format.startsWith('aasx-');
  if (!reader || !['passed', 'not-tested', 'different', 'unreadable'].includes(reader.status))
    reject();
  if (!packaged && (parts.length || reader.status !== 'not-tested')) reject();
  if (reader.status === 'not-tested') {
    if (passed && (packaged || buyer.require.includes('reader'))) reject();
    return;
  }
  if (typeof reader.engine !== 'string' || !reader.engine) reject();
  if (reader.status === 'passed') {
    if (
      !passed ||
      reader.modelMatches !== true ||
      reader.identifiersMatch !== true ||
      reader.attachmentsMatch !== true ||
      reader.firstDifference !== null ||
      reader.identifiables !== 1 + templates.length + definitions ||
      reader.attachments !== parts.filter((p) => p.role === 'file').length
    )
      reject();
    return;
  }
  // An optional reader failure must still be visible as advice.
  const required = buyer.require.includes('reader');
  if (
    passed === required ||
    !receipt.issues.some(
      (i) =>
        i.group === (required ? 'buyer' : 'reader') &&
        i.severity === (required ? 'error' : 'warning')
    )
  )
    reject();
}

function checkProduct(r: Inspection) {
  if (
    !count(r.size) ||
    !r.size ||
    r.size > 20 * 1024 * 1024 ||
    !digest(r.sha256) ||
    !count(r.definitions) ||
    !count(r.legacyIec61360) ||
    !Array.isArray(r.parts) ||
    r.parts.length > 128 ||
    !r.parts.every(
      (p) =>
        p &&
        typeof p.path === 'string' &&
        typeof p.media === 'string' &&
        ['file', 'metadata', 'thumbnail'].includes(p.role) &&
        count(p.size) &&
        digest(p.sha256) &&
        !('data' in p)
    ) ||
    !Array.isArray(r.ids) ||
    !r.ids.every((s) => typeof s === 'string') ||
    !Array.isArray(r.templates) ||
    !r.templates.every((v) => v === null || typeof v === 'string') ||
    !Array.isArray(r.materialIdDifferences) ||
    !r.materialIdDifferences.every(
      (m) => m && [m.element, m.template, m.pdf].every((v) => typeof v === 'string')
    ) ||
    !Array.isArray(r.templateSources) ||
    !r.templateSources.every(
      (source) =>
        source &&
        source.submodel !== undefined &&
        count(source.submodel) &&
        r.templates[source.submodel] === source.number &&
        digest(source.sha256) &&
        [source.number, source.title, source.version, source.semanticId].every(
          (v) => typeof v === 'string'
        )
    )
  )
    reject();
  if (
    r.passed &&
    (!r.templates.length ||
      r.ids.length !== 2 + r.templates.length ||
      r.ids.some((id) => !id.trim()) ||
      new Set(r.ids).size !== r.ids.length)
  )
    reject();
}

// A guide number alone cannot distinguish a patch or companion template.
// Each reported source must describe a distinct recognized submodel.
function checkMatches(receipt: Inspection, catalogue: Catalogue) {
  const { templates, templateSources, requirements, passed } = receipt;
  const key = (source: Pick<Guide, 'number' | 'version' | 'sha256' | 'semanticId'>) =>
    JSON.stringify([source.number, source.version, source.sha256, source.semanticId]);
  const counts = new Map<string, number>();
  const seen = new Set<number>();
  for (const source of templateSources) {
    const pos = source.submodel;
    if (pos === undefined || seen.has(pos)) reject();
    seen.add(pos);
    const id = key(source);
    counts.set(id, (counts.get(id) ?? 0) + 1);
  }
  if (seen.size !== templates.filter((v) => v !== null).length) reject();
  if (!requirements) return;

  // A candidate with the wrong full semantic reference may have been
  // excluded from the count. The service blocks those deliveries.
  for (const result of requirements) {
    const guide = catalogue[result.guide];
    if (!guide) reject();
    const available = counts.get(key(guide)) ?? 0;
    if (result.matches > available || (passed && result.matches !== available)) reject();
  }
}

function checkDecision(receipt: Inspection, kind: 'product' | 'zip') {
  const { buyer, enclosed, format, target, passed, issues, requirements } = receipt;
  const match =
    kind === 'product'
      ? 'bare'
      : !enclosed
        ? 'missing'
        : sameRequest(buyer, enclosed)
          ? 'matched'
          : 'different';
  if (receipt.requestMatch !== match || (kind === 'product' && enclosed !== null)) reject();
  const basis = format.endsWith('xml')
    ? 'xml-namespace'
    : kind === 'zip'
      ? 'delivery-report'
      : 'buyer-request';
  if (receipt.targetBasis !== basis || (basis === 'buyer-request' && target !== buyer.target))
    reject();
  if (enclosed && (enclosed.target !== target || enclosed.format !== format)) reject();
  if (
    !Array.isArray(issues) ||
    issues.length > 151 ||
    (receipt.omittedIssues > 0 && issues.length < 150) ||
    !issues.every(
      (i) =>
        i &&
        ['error', 'warning'].includes(i.severity) &&
        typeof i.message === 'string' &&
        typeof i.path === 'string' &&
        ['identity', 'files', 'buyer', 'model', 'template', 'reader', 'input'].includes(i.group)
    ) ||
    typeof passed !== 'boolean' ||
    passed === issues.some((i) => i.severity === 'error')
  )
    reject();
  if (
    passed &&
    (buyer.format !== format ||
      buyer.target !== target ||
      match === 'different' ||
      match === 'missing')
  )
    reject();
  if (buyer.schemaVersion === 2) {
    assertOutcomes(buyer, requirements, passed);
    if (requirements.reduce((sum, group) => sum + group.matches, 0) > receipt.templates.length)
      reject();
    if (
      passed &&
      requirements.some((group) => group.rules.some((rule) => !rule.passed)) &&
      !issues.some((issue) => issue.group === 'buyer')
    )
      reject();
  } else if (requirements !== undefined) reject();
  checkReader(receipt);
}

// The browser binds the report to both selected files. The service alone
// unpacks OPC and ZIP contents and evaluates the model on the received bytes.
export async function verifyInspection(
  r: Inspection,
  original: File,
  file: File,
  signal: AbortSignal,
  catalogue: Catalogue
) {
  const suffix = file.name.split('.').pop()!.toLowerCase();
  const kind = suffix === 'zip' ? 'zip' : 'product';
  if (
    !r ||
    r.studioInspection !== 1 ||
    !r.buyer ||
    !r.input ||
    !r.original ||
    r.input.kind !== kind ||
    typeof r.checkedAt !== 'string' ||
    !Number.isFinite(Date.parse(r.checkedAt)) ||
    typeof r.scope !== 'string' ||
    !r.engine ||
    typeof r.engine !== 'string' ||
    !['3.0', '3.1'].includes(r.target) ||
    typeof r.format !== 'string' ||
    !Object.prototype.hasOwnProperty.call(formats, r.format) ||
    !count(r.omittedIssues) ||
    'studioQuantityInspection' in r ||
    'quantity' in r ||
    'data' in r ||
    'ready' in r ||
    'roundtrip' in r ||
    'environment' in r
  )
    reject();
  if (
    r.input.size !== file.size ||
    r.original.size !== original.size ||
    (kind === 'product' &&
      (r.size !== file.size || r.sha256 !== r.input.sha256 || r.format.split('-')[0] !== suffix))
  )
    reject();
  checkProduct(r);
  assertSupported(r.buyer);
  if (r.enclosed !== null) {
    if (!r.enclosed) reject();
    assertSupported(r.enclosed);
  }
  signal.throwIfAborted();
  const raw = new Uint8Array(await original.arrayBuffer());
  signal.throwIfAborted();
  let selected: Buyer;
  try {
    selected = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(raw));
  } catch {
    reject();
  }
  assertSupported(selected);
  if (!selected || !sameRequest(r.buyer, selected)) reject();
  if ((await hash(raw)) !== r.original.sha256) reject();
  signal.throwIfAborted();
  if ((await hash(new TextEncoder().encode(JSON.stringify(r.buyer)))) !== r.buyerSha256) reject();
  signal.throwIfAborted();
  checkDecision(r, kind);
  checkMatches(r, catalogue);
  signal.throwIfAborted();
  const uploaded = new Uint8Array(await file.arrayBuffer());
  signal.throwIfAborted();
  if ((await hash(uploaded)) !== r.input.sha256) reject();
  signal.throwIfAborted();
}
