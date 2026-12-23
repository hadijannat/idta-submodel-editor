// SPDX-License-Identifier: MPL-2.0
/** Where a concept can be looked up. Every source answers for itself. */
import { API_BASE_URL } from '../services/apiBase';
import { send } from '../shared/http';
import type { Login } from '../shared/signIn';
import type { SemanticEntry, SemanticProviderInfo } from '../types/semantic';
import { refuse } from './held';

export type Dictionary = 'eclass' | 'iec_cdd';
export const DICTIONARIES: Dictionary[] = ['eclass', 'iec_cdd'];

/** `ready` sources are asked. The others say why they are not. */
export type SourceState =
  | 'ready'
  | 'signed-out'
  | 'forbidden'
  | 'missing'
  | 'expired'
  | 'invalid'
  /** Listed as active, but the server could not use it for a lookup. */
  | 'refused'
  | 'unavailable'
  | 'disabled';

export interface Release {
  provider: Dictionary;
  releaseId: string;
  version: string;
  expiresAt: string;
  sourceSha256: string;
  status: 'active' | 'readonly';
}
/** Its files cannot be read, so only its name is known. */
export interface DamagedRelease {
  provider: Dictionary;
  releaseId: string;
  status: 'damaged';
}
export interface Change {
  at?: number;
  by?: string;
  from?: string | null;
  to?: string;
  reason?: string | null;
  /** Null if nobody can tell. */
  done?: boolean | null;
  unreadable?: boolean;
}
export interface ReleaseState {
  provider: Dictionary;
  health: 'ready' | 'unavailable';
  reason?: 'missing' | 'expired' | 'invalid';
  active: Release | null;
  /** What was made active, also if it cannot be used any more. */
  selected?: string | null;
  history?: (Release | DamagedRelease)[];
  /** Null if there may be some, but the log cannot be read. */
  changes?: Change[] | null;
}
export interface OnlineState {
  provider: Dictionary;
  health: 'ready' | 'unavailable';
  release?: string;
  remainingDaily?: number;
  remainingMinute?: number;
}

export interface AllowedValue {
  value: string;
  id?: string;
  label?: string;
}
export interface Concept extends SemanticEntry {
  unit?: string;
  values: AllowedValue[];
  deprecated?: boolean;
  replacement?: string;
  digest?: string;
  notes: string[];
}
export interface Preview {
  semanticId: string;
  elementType?: string | null;
  valueType?: string | null;
  warnings: string[];
  notes: string[];
}
export interface Match {
  concept: Concept;
  preview: Preview | null;
  release?: Pick<Release, 'releaseId' | 'version' | 'expiresAt' | 'sourceSha256'>;
}
/** What a product or template brings along: its concepts, or the file that has them. */
export type Project = { concepts: object[] } | { file: string };

export interface Field {
  elementType?: string | null;
  valueType?: string | null;
}

export class SemanticError extends Error {
  constructor(
    readonly status: number,
    message = 'The dictionary service could not answer.'
  ) {
    super(message);
  }
}

async function call(path: string, init: RequestInit = {}): Promise<Response> {
  let response: Response;
  try {
    response = await send(API_BASE_URL + '/api/semantic' + path, init);
  } catch {
    init.signal?.throwIfAborted();
    throw new SemanticError(0);
  }
  if (response.ok) return response;
  const problem = await response.json().catch(() => ({}));
  throw new SemanticError(response.status, String(problem.message || '') || undefined);
}
const post = (body: object, token?: string): RequestInit => ({
  method: 'POST',
  headers: {
    'Content-Type': 'application/json',
    ...(token ? { Authorization: 'Bearer ' + token } : {}),
  },
  body: JSON.stringify(body),
});

/** Null if no licensed dictionary is set up. Fails if the server cannot tell. */
export async function findLogin(signal: AbortSignal): Promise<Login | null> {
  const found = await (await call('/private/login', { signal })).json();
  return found.configured === true ? found : null;
}

/**
 * A GET or POST to the routes of the signed-in person's organisation.
 * A refused token ends the sign-in, whatever was asked.
 */
export async function ask<T>(
  path: string,
  token: string,
  signal: AbortSignal,
  body?: object
): Promise<T> {
  const init = body ? post(body, token) : { headers: { Authorization: 'Bearer ' + token } };
  try {
    return await (await call('/private' + path, { ...init, signal })).json();
  } catch (error) {
    if (error instanceof SemanticError && error.status === 401) refuse(token);
    throw error;
  }
}

/** Something the check could decide (`SEM-`), or could not (`UNK-`). */
export interface Finding {
  code: string;
  severity?: string;
  path?: string;
  submodelId?: string;
  shellId?: string;
  conceptId?: string;
  semanticId?: { keys: { value: string }[] };
  actual?: string | { keys: { value: string }[] };
}
export interface MeaningReport {
  verified: boolean;
  findings: Finding[];
  unknowns: Finding[];
  stats: { references: number; resolved: number; released?: number; omitted: number };
  releases?: { provider: Dictionary; releaseId: string; version?: string }[];
  unavailable?: Dictionary[];
  mappings?: { used: string[]; unused: { mappingId: string; reason: string }[] };
}
/** Against the licensed releases if signed in, or else against the product's own concepts. */
export async function checkMeaning(
  environment: object,
  token: string | null,
  signal: AbortSignal
): Promise<MeaningReport> {
  if (token) return ask('/validate', token, signal, { environment });
  return (await call('/project/validate', { ...post({ environment }), signal })).json();
}

export interface Pin {
  provider: Dictionary;
  releaseId: string;
}
export interface Mapping {
  mappingId: string;
  from: string;
  to: string;
  relation: 'exact' | 'broader' | 'narrower';
  fromRelease: Pin | null;
  toRelease: Pin;
  justification: string;
  state: 'proposed' | 'approved' | 'rejected' | 'revoked';
  proposedBy: string;
  proposedAt: number;
  approvals: { by: string; at: number; reason: string }[];
  closed?: { by: string; at: number; reason: string };
}

export async function publicSources(signal: AbortSignal): Promise<SemanticProviderInfo[]> {
  return (await call('/providers', { signal })).json();
}

type Raw = SemanticEntry & {
  unitId?: { keys: { value: string }[] } | null;
  allowedValues?: { value: string; valueId?: { keys: { value: string }[] } | null }[] | null;
  conceptDigest?: string | null;
  warnings?: string[] | null;
};
interface Details {
  unitId?: string;
  allowedValues?: AllowedValue[];
  deprecated?: boolean;
  replacementId?: string;
}
const last = (ref?: { keys: { value: string }[] } | null) => ref?.keys[ref.keys.length - 1]?.value;

function concept(raw: Raw, details: Details = {}): Concept {
  return {
    ...raw,
    unit: details.unitId ?? last(raw.unitId),
    values:
      details.allowedValues ??
      (raw.allowedValues ?? []).map((v) => ({ value: v.value, id: last(v.valueId) })),
    deprecated: details.deprecated,
    replacement: details.replacementId,
    digest: raw.conceptDigest ?? undefined,
    notes: raw.warnings ?? [],
  };
}

/** As the web service names a concept: every text in all its languages. */
type OnlineEntry = Omit<SemanticEntry, 'preferredName' | 'definition'> &
  Details & {
    preferredName: Record<string, string>;
    definition?: Record<string, string> | null;
  };
export interface OnlineAnswer {
  entry: OnlineEntry;
  release: string;
  cached: boolean;
  /** Our own server compares the field. Without this, nothing was compared. */
  preview?: Preview | null;
}
export function onlineConcept(entry: OnlineEntry, lang: string): Concept {
  const { preferredName, definition, unitId, allowedValues, deprecated, ...rest } = entry;
  const text = (all?: Record<string, string> | null) =>
    all && (all[lang] ?? all.en ?? Object.values(all)[0]);
  return concept(
    {
      ...rest,
      preferredName: text(preferredName),
      definition: text(definition),
      labels: preferredName,
    },
    { unitId, allowedValues, deprecated }
  );
}

export interface Search {
  query: string;
  kind?: string;
  lang: string;
}
export interface Results {
  concepts: Concept[];
  total: number;
}

let kept: { url: string; blob: Promise<Blob> } | null = null;
/** The template file is asked for once. A failure is not remembered. */
function fileOf(url: string): Promise<Blob> {
  if (kept?.url !== url) {
    const blob = send(url).then((r) => {
      if (!r.ok) throw new SemanticError(r.status);
      return r.blob();
    });
    const mine = (kept = { url, blob });
    blob.catch(() => {
      if (kept === mine) kept = null;
    });
  }
  return kept.blob;
}

async function project(
  source: Project,
  wanted: Record<string, string | number>,
  signal: AbortSignal
) {
  if ('concepts' in source)
    return (
      await call('/project/lookup', {
        ...post({ conceptDescriptions: source.concepts, ...wanted }),
        signal,
      })
    ).json();
  const blob = await fileOf(source.file);
  signal.throwIfAborted();
  const query = new URLSearchParams({ fmt: 'aasx' });
  for (const [key, value] of Object.entries(wanted)) query.set(key, String(value));
  return (await call('/project/file?' + query, { method: 'POST', body: blob, signal })).json();
}

const defined = (o: object) =>
  Object.fromEntries(
    Object.entries(o).filter(([, v]) => v !== undefined && v !== null && v !== '')
  );

/** One place to search. `id` is also what a result says it came from. */
export interface Source {
  id: string;
  label: string;
  state: SourceState;
  /** Fictional examples. Never more than a demonstration. */
  demo?: boolean;
  release?: Release;
  search: (s: Search, signal: AbortSignal) => Promise<Results>;
  /** Null if this source does not have the identifier exactly as written. */
  find: (id: string, field: Field, lang: string, signal: AbortSignal) => Promise<Match | null>;
  /** The classes of a property, or the properties of a class. Only a licensed release knows. */
  related?: (of: Concept, lang: string, signal: AbortSignal) => Promise<Related[]>;
}
export interface Related {
  id: string;
  name: string;
}

const LIMIT = 25;
/** The licensed and the public routes take a language without a script or variant. */
const plain = (lang: string) => lang.slice(0, 2).toLowerCase();

export function projectSource(from: Project, label: string): Source {
  const empty = 'concepts' in from && !from.concepts.length;
  return {
    id: 'project',
    label,
    state: empty ? 'missing' : 'ready',
    async search({ query, kind, lang }, signal) {
      const out = await project(
        from,
        defined({ query, kind, lang, limit: LIMIT }) as never,
        signal
      );
      return { concepts: out.results.map((r: Raw) => concept(r)), total: out.total };
    },
    async find(identifier, field, lang, signal) {
      const out = await project(from, defined({ identifier, lang, ...field }) as never, signal);
      return out.entry && { concept: concept(out.entry), preview: out.preview };
    },
  };
}

export function privateSource(
  provider: Dictionary,
  label: string,
  state: SourceState,
  token: string | null,
  release?: Release,
  /** Called if the server cannot use the release, although it is listed as active. */
  unusable?: () => void
): Source {
  const lookup = (body: object, signal: AbortSignal) =>
    ask<{
      results: Raw[];
      total: number;
      semantic_details: Record<string, Details>;
      preview: Preview | null;
      classSuggestions: string[];
      releaseId: string;
      version: string;
      expiresAt: string;
      sourceSha256: string;
    }>('/lookup', token!, signal, { provider, ...body }).catch((error: unknown) => {
      if (error instanceof SemanticError && error.status === 409) unusable?.();
      throw error;
    });
  return {
    id: provider,
    label,
    state,
    release,
    async search({ query, kind, lang }, signal) {
      const out = await lookup(
        { op: 'search', limit: LIMIT, lang: plain(lang), ...defined({ query, kind }) },
        signal
      );
      return {
        concepts: out.results.map((r) => concept(r, out.semantic_details[r.canonicalId])),
        total: out.total,
      };
    },
    async find(identifier, field, lang, signal) {
      try {
        const out = await lookup(
          { op: 'preview', identifier, lang: plain(lang), ...defined(field) },
          signal
        );
        const [raw] = out.results;
        const { releaseId, version, expiresAt, sourceSha256 } = out;
        return {
          concept: concept(raw, out.semantic_details[raw.canonicalId]),
          preview: out.preview,
          release: { releaseId, version, expiresAt, sourceSha256 },
        };
      } catch (error) {
        if (error instanceof SemanticError && error.status === 404) return null;
        throw error;
      }
    },
    async related({ kind, canonicalId }, lang, signal) {
      try {
        const out = await lookup(
          { op: 'suggest', identifier: canonicalId, lang: plain(lang), limit: 100 },
          signal
        );
        return kind === 'class'
          ? out.results.map((r) => ({ id: r.canonicalId, name: r.preferredName ?? '' }))
          : out.classSuggestions.map((id) => ({ id, name: '' }));
      } catch (error) {
        if (error instanceof SemanticError && error.status === 404) return [];
        throw error;
      }
    },
  };
}

export function publicSource(info: SemanticProviderInfo & { demo?: boolean }): Source {
  const state = info.status === 'error' ? 'unavailable' : info.status;
  return {
    id: 'public:' + info.id,
    label: info.label,
    state,
    demo: info.demo,
    async search({ query, kind, lang }, signal) {
      const wanted = defined({ q: query, kind, lang: plain(lang), limit: LIMIT });
      const params = new URLSearchParams({ provider: info.id });
      for (const [key, value] of Object.entries(wanted)) params.set(key, String(value));
      const out = await (await call('/search?' + params, { signal })).json();
      return { concepts: out.results.map((r: Raw) => concept(r)), total: out.total };
    },
    async find(id, field, lang, signal) {
      const params = new URLSearchParams({ id, provider: info.id, lang: plain(lang) });
      let raw: Raw;
      try {
        raw = (await (await call('/resolve?' + params, { signal })).json()).entry;
      } catch (error) {
        if (error instanceof SemanticError && error.status === 404) return null;
        throw error;
      }
      // This route also accepts another spelling. That is no exact match.
      if (raw.canonicalId !== id && raw.canonicalIri !== id) return null;
      const preview = await (
        await call('/apply-preview', {
          ...post(
            defined({
              identifier: raw.canonicalId,
              provider: info.id,
              preferIri: false,
              ...field,
            })
          ),
          signal,
        })
      ).json();
      return { concept: concept(raw), preview };
    },
  };
}

const COMPLETE = {
  eclass: /^0173-1#02-[A-Z]{3}\d{3}#\d{3}$/,
  iec_cdd: /^0112\/{1,2}2\/\/\/\d+(?:_\d+)*#[A-Z]{3}\d{3}#\d{3}$/,
};
/** The dictionary whose web service takes this identifier, if it is a complete one. */
export const orderable = (identifier: string) =>
  DICTIONARIES.find((id) => COMPLETE[id].test(identifier));
