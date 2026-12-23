// SPDX-License-Identifier: MPL-2.0
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useText } from '../shared/locale';
import type { SemanticProviderInfo } from '../types/semantic';
import {
  ask,
  DICTIONARIES,
  privateSource,
  projectSource,
  publicSource,
  publicSources,
  SemanticError,
  type Dictionary,
  type Project,
  type ReleaseState,
  type Source,
  type SourceState,
} from './api';
import type { Access } from './session';

export const dictionaryName = (id: Dictionary) => (id === 'eclass' ? 'ECLASS' : 'IEC CDD');

/** Every place a concept can come from, with the reason if it cannot be asked. */
export function useSources(project: Project | undefined, access: Access) {
  const t = useText();
  const { token, login, failed: unknown } = access;
  const [open, setOpen] = useState<SemanticProviderInfo[] | null>([]);
  const [releases, setReleases] = useState<{
    token: string;
    states?: ReleaseState[];
    failed?: number;
  } | null>(null);
  // Releases the server could not use for a lookup, as provider and release.
  const [refused, setRefused] = useState<{ token: string | null; names: string[] }>();
  const [round, setRound] = useState(0);

  useEffect(() => {
    const stop = new AbortController();
    publicSources(stop.signal)
      // The web service may charge for each request. It never answers while typing.
      .then((found) => setOpen(found.filter((p) => p.id !== 'eclass_online')))
      .catch(() => {
        if (!stop.signal.aborted) setOpen(null);
      });
    return () => stop.abort();
  }, []);

  useEffect(() => {
    if (!token) return;
    const stop = new AbortController();
    ask<{ providers: ReleaseState[] }>('/releases', token, stop.signal)
      .then((found) => setReleases({ token, states: found.providers }))
      .catch((error: unknown) => {
        if (stop.signal.aborted) return;
        setReleases({ token, failed: error instanceof SemanticError ? error.status : 0 });
      });
    return () => stop.abort();
  }, [token, round]);

  const again = useCallback(() => {
    setRefused(undefined);
    setRound((n) => n + 1);
  }, []);
  const mine = token && releases?.token === token ? releases : null;
  const sources = useMemo(() => {
    const found: Source[] = [];
    if (project)
      found.push(
        projectSource(
          project,
          'concepts' in project
            ? t('In this product', 'In diesem Produkt')
            : t('In this template', 'In dieser Vorlage')
        )
      );
    if (login || unknown || token)
      for (const id of DICTIONARIES) {
        const release = mine?.states?.find((r) => r.provider === id);
        let state: SourceState = 'unavailable';
        const name = id + ' ' + release?.active?.releaseId;
        if (!token) state = login ? 'signed-out' : 'unavailable';
        else if (mine?.failed === 403) state = 'forbidden';
        else if (refused?.token === token && refused.names.includes(name)) state = 'refused';
        else if (release) state = release.active ? 'ready' : (release.reason ?? 'unavailable');
        else if (!mine) continue; // still asking
        found.push(
          privateSource(
            id,
            dictionaryName(id) + (release?.active ? ' · ' + release.active.version : ''),
            state,
            token,
            release?.active ?? undefined,
            () => {
              // It is not asked again, so asking for the reason cannot go round in circles.
              setRefused((now) => ({
                token,
                names: [...(now?.token === token ? now.names : []), name],
              }));
              setRound((n) => n + 1);
            }
          )
        );
      }
    found.push(...(open ?? []).map(publicSource));
    return found;
  }, [project, login, unknown, token, mine, refused, open, t]);

  return {
    sources,
    releases: mine?.states,
    /** The list of public sources could not be read. */
    incomplete: open === null,
    /** Dictionaries that refused a lookup and cannot be asked now. */
    refused: DICTIONARIES.filter(
      (id) =>
        refused?.token === token &&
        refused.names.some((name) => name.startsWith(id + ' ')) &&
        sources.some((s) => s.id === id && s.state !== 'ready')
    ).map(dictionaryName),
    again,
  };
}
