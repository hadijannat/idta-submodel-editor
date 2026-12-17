import { buyerContract, requestBytes, requestSize } from './buyerContract';
import clientRelease from './clientRelease.json';
import guidePins from './guidePins.json';
import embeddedSources from './embeddedSources.json';
import { API_BASE_URL } from '../services/api';
import {
  guideCodes,
  type BatchReport,
  type Buyer,
  type BuyerRequest,
  type Catalogue,
  type Code,
  type FieldCatalogue,
  type Opened,
  type RestoredDraft,
  type Sheet,
  type TextSource,
  type Draft,
  type FilePart,
  type Inspection,
  type Plan,
  type PublishedGuide,
  type Report,
} from './types';
import { identities } from './model';
import { hash } from './integrity';
import { verifyInspection } from './receipt';
import {
  assertSupported,
  assertEvaluation,
  BuyerProblem,
  matchesRelease,
  sameRequest,
} from './buyerRequest';
import { companionKey, pea } from './releaseSearch';
import type { Project } from './plant';
import type { Library } from './libraryIndex';

export const standalone = import.meta.env.VITE_STUDIO_STANDALONE === '1';
const api = (standalone ? '' : API_BASE_URL) + '/api/studio';

class RejectedFile extends Error {}

async function request<T>(path: string, init?: RequestInit, sha256?: string): Promise<T> {
  const controller = new AbortController();
  const cancel = () => controller.abort();
  if (init?.signal?.aborted) cancel();
  init?.signal?.addEventListener('abort', cancel, { once: true });
  const timer = setTimeout(
    () => controller.abort(new DOMException('Request timed out', 'TimeoutError')),
    90000
  );
  try {
    const response = await fetch(api + path, {
      ...init,
      credentials: standalone ? 'same-origin' : 'omit',
      signal: controller.signal,
    });
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      const message =
        error.message ||
        error.detail ||
        'The editor could not complete this request. Try a smaller file.';
      if (response.status === 422 && path === '/open?purpose=open') throw new RejectedFile(message);
      throw new Error(message);
    }
    if (sha256) {
      const raw = new Uint8Array(await response.arrayBuffer());
      if ((await hash(raw)) !== sha256) throw new Error('The downloaded guide has changed.');
      return JSON.parse(new TextDecoder().decode(raw));
    }
    return await response.json();
  } catch (error) {
    if (controller.signal.reason?.name === 'TimeoutError')
      throw Object.assign(
        new Error('Request timed out. Try fewer products or check the connection.'),
        { cause: error }
      );
    if (controller.signal.aborted || !(error instanceof TypeError)) throw error;
    throw Object.assign(
      new Error(
        'The editor service is unavailable. Check your connection and try again. Your draft is unchanged.'
      ),
      { cause: error }
    );
  } finally {
    clearTimeout(timer);
    init?.signal?.removeEventListener('abort', cancel);
  }
}

function bilingual(text: unknown) {
  return (
    Array.isArray(text) && text.length === 2 && text.every((s) => typeof s === 'string' && s.trim())
  );
}

function isSummary(code: string, entry: PublishedGuide) {
  return (
    !!entry &&
    code === entry.key &&
    (code === entry.number + '@' + entry.version ||
      (code === companionKey(entry.number, entry.version) &&
        entry.semanticId === pea.semanticId)) &&
    /^02\d{3}(?:-\d+)?@\d+\.\d+(?:\.\d+)?(?:~pea)?$/.test(code) &&
    typeof entry.title === 'string' &&
    typeof entry.titleDe === 'string' &&
    typeof entry.source === 'string' &&
    entry.source.startsWith('published/') &&
    (entry.pdf === null || typeof entry.pdf === 'string') &&
    /^[a-f0-9]{40}$/.test(entry.commit) &&
    /^[a-f0-9]{64}$/.test(entry.sha256) &&
    /^[a-f0-9]{64}$/.test(entry.planSha256) &&
    typeof entry.semanticId === 'string' &&
    entry.semanticId &&
    entry.semanticId === entry.reference?.keys?.[0]?.value &&
    (entry.templateId === null || typeof entry.templateId === 'string') &&
    (entry.embeddedModel === undefined || entry.embeddedModel === true) &&
    (entry.omittedDefinitions === undefined ||
      (Array.isArray(entry.omittedDefinitions) &&
        entry.omittedDefinitions.every((id) => typeof id === 'string' && id) &&
        !!entry.notes)) &&
    (entry.notes === undefined || bilingual(entry.notes)) &&
    bilingual(entry.start) &&
    !('plan' in entry)
  );
}

export async function getCatalogue(signal?: AbortSignal) {
  const catalogue = await request<Catalogue>('/templates?guides=' + clientRelease.version, {
    signal,
  });
  const extra = Object.entries(catalogue ?? {}).filter(
    ([key]) => !guideCodes.some((k) => k === key)
  );
  // Older servers can ignore the version parameter. Do not silently open a saved
  // product with different rules or accept an unrecognised client contract.
  if (
    extra.length !== Object.keys(guidePins).length ||
    !extra.every(
      ([key, entry]) =>
        isSummary(key, entry as PublishedGuide) &&
        guidePins[key as keyof typeof guidePins] === (entry as PublishedGuide).planSha256
    ) ||
    !guideCodes.every((key) => {
      const t = catalogue[key];
      const source = clientRelease.quickStarts[key];
      return (
        t?.number === key &&
        t.version === source.version &&
        t.sha256 === source.sha256 &&
        t.environment?.submodels?.[0]?.submodelElements?.length
      );
    })
  ) {
    throw new Error(
      'Supplier Studio needs matching editor services. Update the service and reload the workspace.'
    );
  }
  return catalogue;
}
export async function getPlan(entry: PublishedGuide, signal: AbortSignal) {
  const plan = await request<Plan>(
    '/guides/' + encodeURIComponent(entry.key),
    { signal },
    entry.planSha256
  );
  if (
    plan.root?.element?.modelType !== 'Submodel' ||
    plan.root.element.semanticId?.keys[0]?.value !== entry.semanticId ||
    (plan.root.element.administration as { templateId?: string } | undefined)?.templateId !==
      (entry.templateId ?? undefined) ||
    !Array.isArray(plan.root.children) ||
    !Array.isArray(plan.conceptDescriptions)
  )
    throw new Error('This guide does not match the selected release.');
  return plan;
}

export async function getBuyerFields(guide: Code, catalogue: Catalogue, signal: AbortSignal) {
  const pins: Record<string, string> = clientRelease.buyerFields;
  const entry = catalogue[guide];
  const pin = pins[guide];
  if (!entry || !pin)
    throw new BuyerProblem('Choose an installed guide.', 'Eine installierte Vorlage wählen.');
  const result = await request<FieldCatalogue>(
    '/requirements/fields/' + encodeURIComponent(guide),
    { signal },
    pin
  );
  if (
    result.guide !== guide ||
    !matchesRelease(result) ||
    result.version !== entry.version ||
    result.sourceSha256 !== entry.sha256 ||
    !result.fields.length
  )
    throw new BuyerProblem(
      'The field catalogue differs from the selected guide. Update and try again.',
      'Der Feldkatalog weicht von der gewählten Vorlage ab. Aktualisieren und erneut versuchen.'
    );
  return result;
}

export async function validateBuyer(buyer: BuyerRequest, signal: AbortSignal) {
  assertSupported(buyer);
  const body = JSON.stringify(buyer);
  if (requestBytes(body) > buyerContract.requestBytes)
    throw new BuyerProblem(
      `Keep the request within ${requestSize}.`,
      `Die Anfrage darf höchstens ${requestSize} groß sein.`
    );
  const result = await request<BuyerRequest>('/requirements/validate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body,
    signal,
  });
  assertSupported(result);
  if (!sameRequest(buyer, result))
    throw new BuyerProblem(
      'The service returned different terms. No request was issued.',
      'Der Dienst hat andere Vorgaben geliefert. Es wurde keine Anfrage erstellt.'
    );
  const data = JSON.stringify(result);
  return { buyer: result, data, digest: await hash(new TextEncoder().encode(data)) };
}

export const getTemplateLibrary = (signal: AbortSignal) =>
  request<Library>('/catalogue', { signal });

export type Separator = 'comma' | 'semicolon' | 'tab';

type UploadResults = {
  source: Sheet | TextSource;
  request: Buyer;
  attachment: FilePart;
  open: Opened;
  draft: RestoredDraft;
  delivery: Opened;
  plant: Project;
};

export async function upload<P extends keyof UploadResults>(
  file: File,
  purpose: P,
  separator?: Separator,
  signal?: AbortSignal
): Promise<UploadResults[P]> {
  const maxMiB =
    purpose === 'delivery' ? 22 : purpose === 'draft' ? 35 : purpose === 'open' ? 20 : 8;
  const isRequest = purpose === 'request';
  const maxBytes = isRequest ? buyerContract.requestBytes : maxMiB * 1024 * 1024;
  if (!file.size || file.size > maxBytes) {
    const limit = isRequest ? requestSize : maxMiB + ' MiB';
    throw new Error('Choose a non-empty file up to ' + limit + '.');
  }
  const body = new FormData();
  body.set('file', file);
  const transfer = ['request', 'draft', 'delivery'].includes(purpose);
  const query = transfer
    ? '&buyerSchema=' + buyerContract.schemaVersion
    : separator
      ? '&separator=' + separator
      : '';
  const path = '/open?purpose=' + purpose + query;
  const init = { method: 'POST', body, signal };
  const result = await request<UploadResults[P]>(path, init);
  // A purpose fixes both the server projection and the caller's return type.
  if (transfer) {
    if (purpose === 'request' && 'schemaVersion' in result) assertSupported(result);
    else if (purpose === 'draft' && 'buyer' in result) assertSupported(result.buyer);
    else if (purpose === 'delivery' && 'delivery' in result && result.delivery)
      assertSupported(result.delivery?.buyer);
    else
      throw new BuyerProblem(
        'The service did not return the requested file.',
        'Der Dienst hat die angeforderte Datei nicht geliefert.'
      );
  }
  return result;
}

export async function inspectDelivery(
  original: File,
  file: File,
  signal: AbortSignal,
  catalogue: Catalogue
) {
  const zip = /\.zip$/i.test(file.name);
  if (
    !original.size ||
    original.size > buyerContract.requestBytes ||
    !/\.json$/i.test(original.name)
  )
    throw new BuyerProblem(
      `Choose an original JSON request up to ${requestSize}.`,
      `Eine JSON-Originalanfrage bis ${requestSize} wählen.`
    );
  if (
    !file.size ||
    file.size > (zip ? 22 : 20) * 1024 * 1024 ||
    !/\.(?:aasx|json|xml|zip)$/i.test(file.name)
  )
    throw new BuyerProblem(
      'Choose an AASX, JSON or XML up to 20 MiB or a buyer ZIP up to 22 MiB.',
      'AASX, JSON oder XML bis 20 MiB oder ein Kunden-ZIP bis 22 MiB wählen.'
    );
  const body = new FormData();
  body.set('file', file);
  body.set('original', original);
  const report = await request<Inspection>('/inspect', { method: 'POST', body, signal });
  signal.throwIfAborted();
  await verifyInspection(report, original, file, signal, catalogue);
  return report;
}

export async function exampleFile(name: string) {
  const r = await fetch('/studio-assets/' + name);
  if (!r.ok) throw new Error('Could not load the example file.');
  return new File([await r.blob()], name);
}

export const attachment = (file: File) => upload(file, 'attachment');

function payload(d: Draft) {
  return {
    label: d.label,
    sourceRow: d.sourceRow?.row,
    unresolvedInput: !!d.importIssues?.length,
    environment: d.environment,
    files: d.files,
    buyer: d.buyer,
    format: d.format,
    target: d.target,
  };
}

// The server checks identities within the selection. Only exact matches
// outside it can add a collision, irrespective of the size of the catalogue.
function collisions(selected: Draft[], all: Draft[]) {
  const local = new Set(selected.map((d) => d.id));
  const checked = new Set(selected.flatMap(identities));
  const matches = new Set<string>();
  for (const draft of all) {
    if (local.has(draft.id)) continue;
    for (const id of identities(draft)) if (checked.has(id)) matches.add(id);
  }
  return [...matches];
}

async function checkRequest(buyer: BuyerRequest, report: Report) {
  assertEvaluation(buyer, report);
  const bytes = new TextEncoder().encode(JSON.stringify(report.buyer));
  if ((await hash(bytes)) !== report.buyerSha256)
    throw new BuyerProblem(
      'The buyer request digest differs from the checked request. Run the checks again.',
      'Die Prüfsumme der Kundenanfrage weicht von der geprüften Anfrage ab. Erneut prüfen.'
    );
}

export async function check(d: Draft, others: Draft[], signal?: AbortSignal): Promise<Report> {
  const report = await request<Report>('/review', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      ...payload(d),
      otherIds: collisions([d], others),
    }),
    signal,
  });
  if (d.buyer?.schemaVersion === 2) await checkRequest(d.buyer, report);
  if (report.ready && (!report.data || (await hash(bytes(report.data))) !== report.sha256)) {
    throw new Error('The downloaded bytes differ from the checked file. Run the checks again.');
  }
  return report;
}

export async function buyerArchive(
  d: Draft,
  drafts: Draft[],
  expectedSha256: string,
  signal?: AbortSignal,
  expectedBuyerSha256?: string
) {
  if (d.buyer?.schemaVersion === 2 && !expectedBuyerSha256)
    throw new Error('Review this buyer request before creating a ZIP.');
  const archive = await request<{ sha256: string; fileSha256: string; data: string }>(
    '/review?kind=delivery',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        ...payload(d),
        otherIds: collisions([d], drafts),
        expectedSha256,
        expectedBuyerSha256,
      }),
      signal,
    }
  );
  const content = bytes(archive.data);
  if (archive.fileSha256 !== expectedSha256 || (await hash(content)) !== archive.sha256)
    throw new Error('The ZIP differs from the checked file. Reopen the review.');
  return content;
}

function batchBody(selected: Draft[], all: Draft[]) {
  const limit = 36 * 1024 * 1024;
  const message =
    'This selection exceeds the 36 MiB review limit. Select fewer products or smaller files.';
  if (!selected.length || selected.length > 100)
    throw new Error('Select between one and 100 products.');

  // A shared attachment is transmitted once per row. Reject oversized selections
  // before serializing any models or duplicating large base64 strings.
  let attachments = 0;
  for (const draft of selected)
    for (const file of draft.files) {
      attachments += file.data.length;
      if (attachments > limit) throw new Error(message);
    }

  const otherIds = collisions(selected, all);
  const parts = ['{"otherIds":', JSON.stringify(otherIds), ',"rows":['];
  const encoder = new TextEncoder();
  let total = encoder.encode(parts.join('')).byteLength + 2;
  for (const draft of selected) {
    const row = JSON.stringify(payload(draft));
    const comma = parts.length > 3 ? ',' : '';
    total += comma.length + encoder.encode(row).byteLength;
    if (total > limit) throw new Error(message);
    parts.push(comma, row);
  }
  parts.push(']}');
  return parts.join('');
}

export async function checkBatch(selected: Draft[], all: Draft[], signal?: AbortSignal) {
  const result = await request<BatchReport>('/review?kind=batch', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: batchBody(selected, all),
    signal,
  });
  if (
    selected.some((d) => d.buyer?.schemaVersion === 2) &&
    (!Array.isArray(result.products) ||
      result.products.length !== selected.length ||
      result.count !== result.products.filter((r) => r?.file).length)
  )
    throw new BuyerProblem(
      'The catalogue review does not match the selected rows.',
      'Die Katalogprüfung stimmt nicht mit der Zeilenauswahl überein.'
    );
  for (const [i, draft] of selected.entries()) {
    if (draft.buyer?.schemaVersion !== 2) continue;
    const row = result.products?.[i];
    if (!row || row.index !== i + 1 || !row.report || row.report.ready !== !!row.file)
      throw new BuyerProblem(
        'The catalogue review does not match the selected rows.',
        'Die Katalogprüfung stimmt nicht mit der Zeilenauswahl überein.'
      );
    // Invalid inputs and unavailable plans can be withheld before evaluation.
    if (row.report.ready || row.report.buyer) await checkRequest(draft.buyer, row.report);
  }
  if ((await hash(bytes(result.data))) !== result.sha256)
    throw new Error('The catalogue download changed in transit.');
  return result;
}

export function bytes(data: string): Uint8Array<ArrayBuffer> {
  const decoded = atob(data);
  const buffer = new Uint8Array(decoded.length);
  for (let i = 0; i < decoded.length; i++) buffer[i] = decoded.charCodeAt(i);
  return buffer;
}

// Reject unrelated sizes before reading. Only the digest is compared, entirely on-device.
export async function matchSources<T extends { bytes: number; sha256: string }>(
  file: Blob,
  files: T[],
  signal?: AbortSignal
) {
  const candidates = files.filter((f) => f.bytes === file.size);
  if (!candidates.length || signal?.aborted) return [];
  const data = await file.arrayBuffer();
  if (signal?.aborted) return [];
  const sha256 = await hash(new Uint8Array(data));
  if (signal?.aborted) return [];
  return candidates.filter((f) => f.sha256 === sha256);
}

// This only identifies a separate blank guide. Never reinterpret a failed
// upload as a product, read a rejected archive or use an unpinned server hash.
export async function rejectedSourceGuide(
  error: unknown,
  file: File,
  catalogue: Catalogue,
  signal?: AbortSignal
) {
  if (!(error instanceof RejectedFile) || !/\.aasx$/i.test(file.name)) return;
  const matches = await matchSources(file, embeddedSources, signal);
  if (matches.length !== 1) return;
  const pin = matches[0];
  const entry = catalogue[pin.key as keyof typeof guidePins];
  if (
    entry?.embeddedModel &&
    entry.key === pin.key &&
    entry.sha256 === pin.sha256 &&
    entry.planSha256 === guidePins[pin.key as keyof typeof guidePins]
  )
    return entry;
}

export function filename(label: string) {
  return (
    label
      .replace(/[^A-Za-z0-9._-]+/g, '-')
      .replace(/^[.-]+|[.-]+$/g, '')
      .slice(0, 100) || 'product'
  );
}

interface NativeShell {
  webkit?: {
    messageHandlers?: {
      saveFile?: { postMessage: (body: { name: string; data: string }) => Promise<boolean> };
      persistence?: { postMessage: (body: string) => void };
      printReport?: { postMessage: (body: string) => void };
    };
  };
}
const native = standalone ? (window as Window & NativeShell).webkit?.messageHandlers : undefined;
// Only the desktop bridge confirms a successful file write. A browser can
// still cancel the download after the anchor's click handler returns.
export const confirmsFileSave = !!native?.saveFile;

export function designPending(dirty: boolean) {
  native?.persistence?.postMessage(dirty ? 'buyer-edit' : 'buyer-clean');
}
export function persistenceStatus(state: 'saved' | 'saving' | 'error') {
  native?.persistence?.postMessage(state);
}
export function printReport() {
  if (native?.printReport) native.printReport.postMessage('report');
  else window.print();
}

export async function download(
  name: string,
  content: BlobPart,
  type = 'application/octet-stream'
): Promise<boolean> {
  if (native?.saveFile) {
    const reader = new FileReader();
    const data = await new Promise<string>((resolve, reject) => {
      reader.onload = () => resolve(String(reader.result).split(',')[1]);
      reader.onerror = () => reject(reader.error);
      reader.readAsDataURL(new Blob([content], { type }));
    });
    try {
      return await native.saveFile.postMessage({ name, data });
    } catch {
      return false;
    }
  }
  const url = URL.createObjectURL(new Blob([content], { type }));
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = name;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
  return true;
}
export const saveJson = (name: string, data: unknown) =>
  download(name, JSON.stringify(data, null, 2), 'application/json');

export function size(bytes: number) {
  return bytes < 1024
    ? bytes + ' B'
    : bytes < 1048576
      ? (bytes / 1024).toFixed(1) + ' KB'
      : (bytes / 1048576).toFixed(1) + ' MB';
}
