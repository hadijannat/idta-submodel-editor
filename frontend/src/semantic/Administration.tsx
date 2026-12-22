// SPDX-License-Identifier: MPL-2.0
/** Which licensed release is used, and which links between dictionaries are approved. */
import { useCallback, useContext, useEffect, useId, useState, type FormEvent } from 'react';
import { Language, useText, type Text } from '../shared/locale';
import {
  ask,
  DICTIONARIES,
  SemanticError,
  type DamagedRelease,
  type Dictionary,
  type Mapping,
  type OnlineState,
  type Pin,
  type Release,
  type ReleaseState,
} from './api';
import { useHeading, useOpener } from './focus';
import { dictionaryName } from './useSources';

interface Releases {
  providers: ReleaseState[];
  maySwitch: boolean;
}
interface Mappings {
  mappings: Mapping[];
  person: string;
  may: { propose: boolean; review: boolean };
}

function explain(problem: unknown, t: Text) {
  const { status, message } =
    problem instanceof SemanticError ? problem : { status: 0, message: '' };
  const known: Record<string, string> = {
    'Another release was activated in the meantime.': t(
      'Another release was activated in the meantime. Check it and decide again.',
      'Inzwischen wurde eine andere Ausgabe aktiviert. Bitte prüfen und erneut entscheiden.'
    ),
    'The release has expired.': t(
      'The licence period of this release has ended.',
      'Die Lizenz dieser Ausgabe ist abgelaufen.'
    ),
    'The release cannot be used.': t(
      'This release is damaged and was not activated.',
      'Diese Ausgabe ist beschädigt und wurde nicht aktiviert.'
    ),
    'The record of releases is damaged. An operator has to repair it.': t(
      'The record of releases is damaged. The operator has to repair it.',
      'Das Verzeichnis der Ausgaben ist beschädigt. Der Betreiber muss es reparieren.'
    ),
    'Refused: own proposal.': t(
      'Someone else has to approve what you proposed.',
      'Ihren Vorschlag muss eine andere Person freigeben.'
    ),
    'Refused: already approved.': t(
      'You have already approved this. A second person has to.',
      'Sie haben dies bereits freigegeben. Eine zweite Person muss zustimmen.'
    ),
    'Refused: already proposed.': t(
      'The same mapping is already proposed or approved.',
      'Dieselbe Zuordnung ist bereits vorgeschlagen oder freigegeben.'
    ),
    'Refused: not open.': t(
      'Someone has already decided this.',
      'Darüber wurde bereits entschieden.'
    ),
    'Refused: release not active.': t(
      'The mapping names a release that is not active.',
      'Die Zuordnung nennt eine Ausgabe, die nicht aktiv ist.'
    ),
    'Refused: concept not in release.': t(
      'A release does not contain one of the identifiers exactly as written.',
      'Eine Ausgabe enthält eine der Kennungen nicht genau so.'
    ),
    'Refused: same identifier.': t(
      'Both identifiers are the same.',
      'Beide Kennungen sind gleich.'
    ),
  };
  return (
    known[message] ??
    (status === 401 || status === 403
      ? t('Your account may not do this.', 'Ihr Konto darf das nicht.')
      : status === 422
        ? t('Check the entries.', 'Bitte die Eingaben prüfen.')
        : t('The dictionary service could not do this.', 'Der Wörterbuchdienst konnte das nicht.'))
  );
}

/** A decision with its reason. Nothing happens before the second step. */
function Decision({
  label,
  note,
  submit,
}: {
  label: string;
  note?: string;
  submit: (reason: string) => Promise<void>;
}) {
  const t = useText();
  const id = useId();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState('');
  const opener = useOpener(open);
  const [busy, setBusy] = useState(false);
  if (!open)
    return (
      <button ref={opener} type="button" onClick={() => setOpen(true)}>
        {label}…
      </button>
    );
  return (
    <form
      className="conceptForm"
      onSubmit={(e) => {
        e.preventDefault();
        if (busy || !reason.trim()) return;
        setBusy(true);
        void submit(reason.trim()).finally(() => setBusy(false));
      }}
    >
      {note && <p>{note}</p>}
      <label htmlFor={id}>{t('Reason', 'Begründung')}</label>
      <textarea
        id={id}
        autoFocus
        required
        maxLength={2000}
        value={reason}
        onChange={(e) => setReason(e.target.value)}
      />
      <p className="conceptAccount">
        <button type="submit" className="conceptPrimary" disabled={busy || !reason.trim()}>
          {label}
        </button>
        <button type="button" disabled={busy} onClick={() => setOpen(false)}>
          {t('Cancel', 'Abbrechen')}
        </button>
      </p>
    </form>
  );
}

export default function Administration({ token, changed }: { token: string; changed: () => void }) {
  const t = useText();
  const locale = useContext(Language);
  const [releases, setReleases] = useState<Releases>();
  const [mappings, setMappings] = useState<Mappings | null>();
  const [online, setOnline] = useState<OnlineState[]>([]);
  const [error, setError] = useState('');
  const [done, setDone] = useState('');
  const [round, setRound] = useState(0);
  const heading = useHeading(String(round), true);
  const when = (seconds?: number) =>
    seconds ? new Date(seconds * 1000).toLocaleString(locale) : '';

  useEffect(() => {
    const stop = new AbortController();
    const failed = (problem: unknown) => {
      if (!stop.signal.aborted) setError(explain(problem, t));
    };
    ask<Releases>('/releases', token, stop.signal).then(setReleases).catch(failed);
    ask<Mappings>('/mappings', token, stop.signal)
      .then(setMappings)
      .catch((problem) =>
        // Not set up is an answer, not a fault.
        problem instanceof SemanticError && problem.status === 404
          ? setMappings(null)
          : failed(problem)
      );
    // Only our own server is asked. It refuses without the permission.
    ask<{ providers: OnlineState[] }>('/online/status', token, stop.signal)
      .then((found) => setOnline(found.providers))
      .catch(() => {});
    return () => stop.abort();
  }, [token, round, t]);

  const send = useCallback(
    async (path: string, body: object, said: string) => {
      setError('');
      setDone('');
      try {
        // Not tied to this view: a decision that was sent has to be recorded.
        await ask(path, token, new AbortController().signal, body);
        setDone(said);
        changed();
      } catch (problem) {
        setError(explain(problem, t));
      }
      setRound((n) => n + 1);
    },
    [token, changed, t]
  );

  return (
    <div className="conceptAdmin">
      <p role="status">{done}</p>
      {error && <p role="alert">{error}</p>}
      <h3 ref={heading} tabIndex={-1}>
        {t('Licensed releases', 'Lizenzierte Ausgaben')}
      </h3>
      <p>
        {t(
          'The operator imports releases on the server. Here you choose which one is used.',
          'Der Betreiber importiert Ausgaben auf dem Server. Hier wählen Sie, welche verwendet wird.'
        )}
      </p>
      {!releases && !error && <p role="status">{t('Loading…', 'Wird geladen…')}</p>}
      {releases?.providers.map((p) => (
        <section key={p.provider} aria-label={dictionaryName(p.provider)}>
          <h4>{dictionaryName(p.provider)}</h4>
          {p.active ? (
            <ReleaseLine release={p.active} t={t} label={t('In use: ', 'In Verwendung: ')} />
          ) : (
            <p role={p.selected ? 'alert' : undefined}>
              {p.reason === 'expired'
                ? t(
                    'The licence period has ended. No release is used.',
                    'Die Lizenz ist abgelaufen. Es wird keine Ausgabe verwendet.'
                  )
                : p.reason === 'invalid'
                  ? t(
                      'The chosen release is damaged and is not used.',
                      'Die gewählte Ausgabe ist beschädigt und wird nicht verwendet.'
                    )
                  : t('No release is in use.', 'Es wird keine Ausgabe verwendet.')}
            </p>
          )}
          {p.history?.map((release) => (
            <div key={release.releaseId}>
              <ReleaseLine release={release} t={t} label={t('Available: ', 'Verfügbar: ')} />
              {releases.maySwitch && release.status !== 'damaged' && (
                <Decision
                  key={round}
                  label={t('Use ', 'Verwenden: ') + release.version}
                  note={t(
                    'All lookups and checks then use this release. You can change back in the same way.',
                    'Alle Suchen und Prüfungen verwenden dann diese Ausgabe. Zurück geht es auf dieselbe Weise.'
                  )}
                  submit={(reason) =>
                    send(
                      '/releases/active',
                      {
                        provider: p.provider,
                        releaseId: release.releaseId,
                        expected: p.selected ?? null,
                        reason,
                      },
                      t('Now in use: ', 'Jetzt in Verwendung: ') + release.version
                    )
                  }
                />
              )}
            </div>
          ))}
          {p.changes === null && (
            <p>
              {t(
                'The log of changes cannot be read.',
                'Das Protokoll der Änderungen ist nicht lesbar.'
              )}
            </p>
          )}
          {!!p.changes?.length && (
            <details>
              <summary>
                {t('Changes', 'Änderungen')} ({p.changes.length})
              </summary>
              <ol className="conceptValues">
                {p.changes.map((c, i) => (
                  <li key={i}>
                    {c.unreadable
                      ? t('This entry cannot be read.', 'Dieser Eintrag ist nicht lesbar.')
                      : [
                          when(c.at),
                          c.by,
                          (c.from?.slice(0, 12) ?? '–') + ' → ' + c.to?.slice(0, 12),
                          c.reason,
                          c.done === false && t('did not take effect', 'nicht wirksam geworden'),
                        ]
                          .filter(Boolean)
                          .join(' · ')}
                  </li>
                ))}
              </ol>
            </details>
          )}
        </section>
      ))}
      {online.length > 0 && (
        <>
          <h3>{t('Web services', 'Webdienste')}</h3>
          <p>
            {t(
              'The operator sets them up. A request is only sent after a person confirms it.',
              'Der Betreiber richtet sie ein. Eine Anfrage wird nur nach Bestätigung gesendet.'
            )}
          </p>
          <ul>
            {online.map((o) => (
              <li key={o.provider}>
                {dictionaryName(o.provider)}:{' '}
                {o.health === 'ready'
                  ? `${o.release} · ` +
                    t('requests left today: ', 'heute übrige Anfragen: ') +
                    o.remainingDaily
                  : t('not set up', 'nicht eingerichtet')}
              </li>
            ))}
          </ul>
        </>
      )}
      <h3>{t('Mappings between dictionaries', 'Zuordnungen zwischen Wörterbüchern')}</h3>
      {mappings === null && (
        <p>
          {t(
            'Mapping review is not set up.',
            'Die Prüfung von Zuordnungen ist nicht eingerichtet.'
          )}
        </p>
      )}
      {mappings && (
        <>
          <p>
            {t(
              'A mapping lets a check use the facts of another concept. One person proposes it and two others approve it. It never changes a product, and nothing is suggested from similar names.',
              'Eine Zuordnung lässt eine Prüfung die Angaben eines anderen Konzepts verwenden. Eine Person schlägt sie vor, zwei andere geben sie frei. Sie ändert nie ein Produkt, und aus ähnlichen Namen wird nichts vorgeschlagen.'
            )}
          </p>
          {mappings.may.propose && releases && (
            <Propose key={round} releases={releases.providers} send={send} t={t} />
          )}
          {!mappings.mappings.length && (
            <p>{t('There are no mappings yet.', 'Es gibt noch keine Zuordnungen.')}</p>
          )}
          {/* Open ones first, then the newest. */}
          {[...mappings.mappings]
            .reverse()
            .sort((a, b) => Number(b.state === 'proposed') - Number(a.state === 'proposed'))
            .map((m) => (
              <MappingCard key={m.mappingId + round} m={m} all={mappings} send={send} when={when} />
            ))}
        </>
      )}
    </div>
  );
}

const ReleaseLine = ({
  release,
  label,
  t,
}: {
  release: Release | DamagedRelease;
  label: string;
  t: Text;
}) =>
  release.status === 'damaged' ? (
    <p>
      {t('Damaged, cannot be used: ', 'Beschädigt, nicht nutzbar: ')}
      <code>{release.releaseId.slice(0, 12)}</code>
    </p>
  ) : (
    <p>
      {label}
      <strong>{release.version}</strong> · {t('valid until ', 'gültig bis ')}
      {release.expiresAt.slice(0, 10)} · <code>{release.releaseId.slice(0, 12)}</code>
    </p>
  );

type Send = (path: string, body: object, said: string) => Promise<void>;

function MappingCard({
  m,
  all,
  send,
  when,
}: {
  m: Mapping;
  all: Mappings;
  send: Send;
  when: (seconds?: number) => string;
}) {
  const t = useText();
  const states = {
    proposed: t('Waiting for approval', 'Wartet auf Freigabe') + ` · ${m.approvals.length}/2`,
    approved: t('Approved', 'Freigegeben'),
    rejected: t('Rejected', 'Abgelehnt'),
    revoked: t('Revoked', 'Widerrufen'),
  };
  const relations = {
    exact: t('means the same as', 'bedeutet dasselbe wie'),
    broader: t('is covered by the broader', 'fällt unter das weitere'),
    narrower: t('covers the narrower', 'umfasst das engere'),
  };
  const pin = (p: Pin | null) =>
    p
      ? `${dictionaryName(p.provider)} ${p.releaseId.slice(0, 12)}`
      : t('own concept', 'eigenes Konzept');
  const mine = m.proposedBy === all.person || m.approvals.some((a) => a.by === all.person);
  const decide = (decision: string, said: string) => (reason: string) =>
    send(`/mappings/${m.mappingId}/decision`, { decision, reason }, said);
  return (
    <article className="conceptMapping">
      <p>
        <strong>{states[m.state]}</strong>
      </p>
      <p>
        <code>{m.from}</code> ({pin(m.fromRelease)}) {relations[m.relation]} <code>{m.to}</code> (
        {pin(m.toRelease)})
      </p>
      <p>{m.justification}</p>
      <ul>
        <li>
          {t('Proposed by ', 'Vorgeschlagen von ')}
          {m.proposedBy} · {when(m.proposedAt)}
        </li>
        {m.approvals.map((a) => (
          <li key={a.by}>
            {t('Approved by ', 'Freigegeben von ')}
            {a.by} · {when(a.at)} · {a.reason}
          </li>
        ))}
        {m.closed && (
          <li>
            {states[m.state]}: {m.closed.by} · {when(m.closed.at)} · {m.closed.reason}
          </li>
        )}
      </ul>
      {all.may.review && (
        <div className="conceptAccount">
          {m.state === 'proposed' && !mine && (
            <Decision
              label={t('Approve', 'Freigeben')}
              submit={decide(
                'approved',
                t('Your approval is recorded.', 'Ihre Freigabe ist gespeichert.')
              )}
            />
          )}
          {m.state === 'proposed' && (
            <Decision
              label={t('Reject', 'Ablehnen')}
              submit={decide(
                'rejected',
                t('The mapping is rejected.', 'Die Zuordnung ist abgelehnt.')
              )}
            />
          )}
          {m.state === 'approved' && (
            <Decision
              label={t('Revoke', 'Widerrufen')}
              submit={decide(
                'revoked',
                t('The mapping is revoked.', 'Die Zuordnung ist widerrufen.')
              )}
            />
          )}
        </div>
      )}
    </article>
  );
}

function Propose({ releases, send, t }: { releases: ReleaseState[]; send: Send; t: Text }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const opener = useOpener(open);
  const active = releases.flatMap((r) => (r.active ? [r.active] : []));
  const pin = (provider: string): Pin | null => {
    const found = active.find((r) => r.provider === provider);
    return found ? { provider: found.provider as Dictionary, releaseId: found.releaseId } : null;
  };
  if (!active.length)
    return (
      <p>
        {t('A mapping needs a release in use.', 'Eine Zuordnung braucht eine verwendete Ausgabe.')}
      </p>
    );
  if (!open)
    return (
      <button ref={opener} type="button" onClick={() => setOpen(true)}>
        {t('Propose a mapping…', 'Zuordnung vorschlagen…')}
      </button>
    );
  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (busy) return;
    const given = new FormData(e.currentTarget);
    const text = (name: string) => String(given.get(name) ?? '');
    setBusy(true);
    void send(
      '/mappings',
      {
        // Exactly as typed, apart from blanks around it that a copy brings along.
        from: text('from').trim(),
        to: text('to').trim(),
        relation: text('relation'),
        fromRelease: pin(text('fromRelease')),
        toRelease: pin(text('toRelease')),
        justification: text('justification').trim(),
      },
      t('The mapping waits for two approvals.', 'Die Zuordnung wartet auf zwei Freigaben.')
    ).finally(() => setBusy(false));
  };
  const choice = (name: string, own: boolean) => (
    <select id={id + name} name={name}>
      {own && <option value="">{t('Own concept', 'Eigenes Konzept')}</option>}
      {DICTIONARIES.filter(pin).map((d) => (
        <option key={d} value={d}>
          {dictionaryName(d)} · {active.find((r) => r.provider === d)!.version}
        </option>
      ))}
    </select>
  );
  return (
    <form className="conceptForm" onSubmit={submit}>
      <label htmlFor={id + 'from'}>{t('Identifier in the product', 'Kennung im Produkt')}</label>
      <input id={id + 'from'} name="from" autoFocus required maxLength={2048} />
      <label htmlFor={id + 'fromRelease'}>{t('It comes from', 'Sie stammt aus')}</label>
      {choice('fromRelease', true)}
      <label htmlFor={id + 'relation'}>{t('Relation', 'Beziehung')}</label>
      <select id={id + 'relation'} name="relation">
        <option value="exact">{t('means the same as', 'bedeutet dasselbe wie')}</option>
        <option value="broader">{t('is covered by the broader', 'fällt unter das weitere')}</option>
        <option value="narrower">{t('covers the narrower', 'umfasst das engere')}</option>
      </select>
      <label htmlFor={id + 'to'}>
        {t('Identifier in the dictionary', 'Kennung im Wörterbuch')}
      </label>
      <input id={id + 'to'} name="to" required maxLength={2048} />
      <label htmlFor={id + 'toRelease'}>{t('Dictionary', 'Wörterbuch')}</label>
      {choice('toRelease', false)}
      <label htmlFor={id + 'why'}>{t('Why, with your source', 'Begründung mit Quelle')}</label>
      <textarea id={id + 'why'} name="justification" required maxLength={2000} />
      <p className="conceptAccount">
        <button type="submit" className="conceptPrimary" disabled={busy}>
          {t('Propose', 'Vorschlagen')}
        </button>
        <button type="button" disabled={busy} onClick={() => setOpen(false)}>
          {t('Cancel', 'Abbrechen')}
        </button>
      </p>
    </form>
  );
}
