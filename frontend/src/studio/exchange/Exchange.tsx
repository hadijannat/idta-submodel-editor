// SPDX-License-Identifier: MPL-2.0
import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { download } from '../downloads';
import { size } from '../fileData';
import { useText } from '../locale';
import { Feedback, FilePicker, Icon, Loading, Modal } from '../ui';
import { ask, material } from './api';
import { Stages } from './Stages';
import { useOverview, type Access } from './useExchange';
import { proposalName, refusal, stageName, stateName } from './words';
import type { Overview, Proposal, Revision, Stage } from './types';
import './exchange.css';

/** The exact file that Review has just checked. */
export interface Candidate {
  name: string;
  sha256: string;
  data: Uint8Array<ArrayBuffer>;
}
const REQUEST_LIMIT = 64 * 1024;
const short = (digest: string) => digest.slice(0, 12);

/** A decision with a reason. Nothing is sent before the person confirms it. */
function Reason({
  label,
  confirm,
  danger = false,
  disabled,
  children,
  send,
  cancel,
}: {
  label: string;
  confirm: string;
  danger?: boolean;
  disabled: boolean;
  children?: ReactNode;
  send: (reason: string) => void;
  cancel: () => void;
}) {
  const t = useText();
  const id = useId();
  const [reason, setReason] = useState('');
  function submit(e: FormEvent) {
    e.preventDefault();
    if (reason.trim()) send(reason.trim());
  }
  return (
    <form className="exchangeReason" onSubmit={submit}>
      {children}
      <label className="field" htmlFor={id}>
        <span>{label}</span>
        <textarea
          id={id}
          rows={2}
          maxLength={2000}
          required
          autoFocus
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
      </label>
      <div className="actions wrap">
        <button type="button" className="button light" disabled={disabled} onClick={cancel}>
          {t('Cancel', 'Abbrechen')}
        </button>
        <button
          className={'button ' + (danger ? 'dangerButton' : 'primary')}
          disabled={disabled || !reason.trim()}
        >
          {confirm}
        </button>
      </div>
    </form>
  );
}

/** What has changed since the last answer, for people who do not see the screen. */
function useNews(overview: Overview | null) {
  const t = useText();
  const before = useRef<Map<string, string> | null>(null);
  const [news, setNews] = useState('');
  useEffect(() => {
    const now = new Map(
      overview?.revisions.flatMap((r) =>
        r.stages.map((s) => [r.revision + s.stage, s.state] as const)
      )
    );
    const old = before.current;
    before.current = overview && now;
    if (!overview || !old) return;
    const changed = overview.revisions.flatMap((r) =>
      r.stages
        .filter((s) => old.has(r.revision + s.stage) && old.get(r.revision + s.stage) !== s.state)
        .map((s) => `${short(r.revision)}: ${stageName(s.stage, t)}, ${stateName(s.state, t)}`)
    );
    if (changed.length) setNews(changed.join('. '));
  }, [overview, t]);
  return news;
}

export default function Exchange({
  access,
  candidate,
  close,
}: {
  access: Access;
  candidate?: Candidate;
  close: () => void;
}) {
  const t = useText();
  const { overview, error, stale, working, act, enter, leave, giveUp, refresh, setSkip } =
    useOverview(access, t);
  const news = useNews(overview);
  const [asking, setAsking] = useState<{
    what: string;
    id: string;
    stage?: Stage;
  }>();
  const [order, setOrder] = useState<File>();
  const [orderError, setOrderError] = useState('');
  const [limited, setLimited] = useState(false);
  const [end, setEnd] = useState('');
  const [sent, setSent] = useState(false);
  const [owner, setOwner] = useState(access.session);
  if (owner !== access.session) {
    setOwner(access.session);
    setAsking(undefined);
    setSent(false);
    setOrder(undefined);
    setOrderError('');
    setLimited(false);
    setEnd('');
  }
  // A form that closes takes the focus with it. Give it back to where the person was.
  const body = useRef<HTMLDivElement>(null);
  const left = useRef('');
  const at = sent ? 'sent' : asking ? asking.what + ' ' + asking.id : '';
  useEffect(() => {
    const from = left.current;
    left.current = at;
    if (from === at || !(from || sent) || document.activeElement !== document.body) return;
    const find = (selector: string) => body.current?.querySelector<HTMLElement>(selector);
    const [, id] = from.split(' ');
    (
      find(`[data-asks="${from}"]`) ??
      (id ? find(`[data-card="${id}"]`) : null) ??
      find('#exchange-waiting')
    )?.focus();
  }, [at, sent]);
  const when = (at: number) => new Date(at * 1000).toLocaleString(t('en-GB', 'de-DE'));
  const ends = (until: string) =>
    new Date(until).toLocaleString(t('en-GB', 'de-DE'), {
      dateStyle: 'medium',
      timeStyle: 'long',
    });
  // The field has the time of this computer. Everybody else gets the exact UTC time.
  // While someone types, it can hold a year with too many digits, which is no date.
  const chosen = limited ? new Date(end).getTime() : NaN;
  const until = isNaN(chosen) ? '' : new Date(chosen).toISOString().slice(0, 19) + 'Z';
  const open = (what: string, id: string) => asking?.what === what && asking.id === id;

  /** What the clock of this computer says. The connectors decide by theirs. */
  const over = (until?: string | null) => !!until && Date.parse(until) <= Date.now();

  function chooseOrder([file]: File[]) {
    const large = file.size > REQUEST_LIMIT;
    setOrder(large ? undefined : file);
    setOrderError(
      large
        ? t('A buyer request has at most 64 KB.', 'Eine Kundenanfrage hat höchstens 64 KB.')
        : ''
    );
  }
  async function propose() {
    if (!candidate || !order) return;
    const form = new FormData();
    form.set('original', order, 'request.json');
    form.set('file', new Blob([candidate.data]), candidate.name);
    // In the form of the Policy Builder. The recipient is the one the server is set up for.
    const policy = { access_type: 'restricted', ...(limited && { valid_until: until }) };
    form.set('policy', new Blob([JSON.stringify(policy)]), 'policy.json');
    if (await act((token, signal) => ask('/proposals', token, signal, form))) setSent(true);
  }
  async function post(path: string, body: object = {}) {
    if (await act((token, signal) => ask(path, token, signal, body))) setAsking(undefined);
  }
  const save = (p: Proposal, part: 'product' | 'order') =>
    act(async (token, signal) => {
      const raw = await material(p.id, part, token, signal);
      const ending =
        part === 'order' ? 'request.json' : 'product.' + p.product.format.split('-')[0];
      await download(short(p.revision) + '-' + ending, raw);
    });

  function terms(p: Pick<Proposal, 'terms'>) {
    return (
      <>
        <div>
          <dt>{t('Provider', 'Anbieter')}</dt>
          <dd>{p.terms.provider}</dd>
        </div>
        <div>
          <dt>{t('Recipient', 'Empfänger')}</dt>
          <dd>{p.terms.recipient}</dd>
        </div>
        <div>
          <dt>{t('Access and use', 'Zugriff und Nutzung')}</dt>
          <dd>
            {t(
              'Only this recipient can see the offer and get the file. The connectors enforce that.',
              'Nur dieser Empfänger sieht das Angebot und erhält die Datei. Das setzen die Konnektoren durch.'
            )}
            <small>
              {t(
                'What the recipient does with the file afterwards needs an agreement between you.',
                'Was der Empfänger danach mit der Datei macht, müssen Sie mit ihm vereinbaren.'
              )}{' '}
              <span className="mono">{p.terms.policy}</span>
            </small>
          </dd>
        </div>
        <div>
          <dt>{t('End of access', 'Ende des Zugriffs')}</dt>
          <dd>
            {p.terms.until ? (
              <>
                {ends(p.terms.until)}
                <small>
                  <span className="mono">{p.terms.until}</span>{' '}
                  {t(
                    'From then on the connectors refuse new contracts, transfers and downloads. Copies the recipient has by then stay with them.',
                    'Danach verweigern die Konnektoren neue Verträge, Übertragungen und Abrufe. Kopien, die der Empfänger bis dahin hat, bleiben bei ihm.'
                  )}
                </small>
              </>
            ) : p.terms.until === '' ? (
              t('Choose a time below.', 'Bitte unten einen Zeitpunkt wählen.')
            ) : (
              t(
                'No fixed end. Access ends when you withdraw.',
                'Kein festes Ende. Der Zugriff endet mit Ihrem Rückzug.'
              )
            )}
          </dd>
        </div>
      </>
    );
  }

  function proposal(p: Proposal, o: Overview) {
    const own = p.by === o.person;
    return (
      <article
        key={p.id}
        className="exchangeCard"
        aria-label={t('Proposal ', 'Vorschlag ') + short(p.revision)}
      >
        <header className="row spread">
          <h4>{t('Revision ', 'Version ') + short(p.revision)}</h4>
          <span className="badge amber">{proposalName(p.state, t)}</span>
        </header>
        <dl className="facts">
          <div>
            <dt>{t('Shell ID', 'Shell-ID')}</dt>
            <dd className="mono">{p.shell}</dd>
          </div>
          <div>
            <dt>{t('Replaces', 'Ersetzt')}</dt>
            <dd>
              {p.replaces
                ? short(p.replaces)
                : t('Nothing. First revision', 'Nichts. Erste Version')}
            </dd>
          </div>
          {terms(p)}
          <div>
            <dt>{t('Product file', 'Produktdatei')}</dt>
            <dd className="mono">
              AAS {p.product.target} · {p.product.format} · {size(p.product.size)}
              <small>SHA-256 · {p.product.sha256}</small>
            </dd>
          </div>
          <div>
            <dt>{t('Buyer request', 'Kundenanfrage')}</dt>
            <dd className="mono">
              <small>SHA-256 · {p.order.sha256}</small>
            </dd>
          </div>
          <div>
            <dt>{t('Accepted exceptions', 'Akzeptierte Ausnahmen')}</dt>
            <dd>
              {p.product.exceptions.length
                ? p.product.exceptions.map((x, i) => (
                    <small key={i} className="mono">
                      {typeof x === 'string' ? x : JSON.stringify(x)}
                    </small>
                  ))
                : t('None', 'Keine')}
            </dd>
          </div>
          <div>
            <dt>{t('Proposed by', 'Vorgeschlagen von')}</dt>
            <dd>
              {p.by} · {when(p.at)}
            </dd>
          </div>
        </dl>
        <div className="actions wrap">
          <button
            className="button light"
            disabled={working}
            onClick={() => void save(p, 'product')}
          >
            <Icon name="download" />
            {t('Product file', 'Produktdatei')}
          </button>
          <button className="button light" disabled={working} onClick={() => void save(p, 'order')}>
            <Icon name="download" />
            {t('Buyer request', 'Kundenanfrage')}
          </button>
        </div>
        {over(p.terms.until) && <Feedback kind="hint" message={refusal('access has ended', t)} />}
        {!o.may.approve || own ? (
          <Feedback
            kind="hint"
            message={
              own
                ? refusal('own proposal', t)
                : t('Your account may not approve.', 'Ihr Konto darf nicht freigeben.')
            }
          />
        ) : open('approved', p.id) || open('rejected', p.id) ? (
          <Reason
            key={asking!.what}
            label={t('Reason', 'Begründung')}
            confirm={
              asking!.what === 'approved'
                ? t('Approve this revision', 'Diese Version freigeben')
                : t('Reject this revision', 'Diese Version ablehnen')
            }
            danger={asking!.what === 'rejected'}
            disabled={working}
            cancel={() => setAsking(undefined)}
            send={(reason) =>
              void post(`/proposals/${p.id}/decision`, {
                decision: asking!.what,
                reason,
                terms: p.terms,
              })
            }
          />
        ) : (
          <div className="actions wrap">
            <button
              className="button light"
              data-asks={'rejected ' + p.id}
              disabled={working}
              onClick={() => setAsking({ what: 'rejected', id: p.id })}
            >
              {t('Reject…', 'Ablehnen…')}
            </button>
            {!over(p.terms.until) && (
              <button
                className="button primary"
                data-asks={'approved ' + p.id}
                disabled={working}
                onClick={() => setAsking({ what: 'approved', id: p.id })}
              >
                <Icon name="shield" />
                {t('Approve…', 'Freigeben…')}
              </button>
            )}
          </div>
        )}
      </article>
    );
  }

  /** A decision that has not become a published revision. */
  function decision(p: Proposal, o: Overview) {
    const last = p.events[p.events.length - 1];
    return (
      <article
        key={p.id}
        className="exchangeCard"
        aria-label={t('Proposal ', 'Vorschlag ') + short(p.revision)}
      >
        <header className="row spread">
          <h4>{t('Revision ', 'Version ') + short(p.revision)}</h4>
          <span className="badge neutral">
            {proposalName(p.state === 'approved' && over(p.terms.until) ? 'refused' : p.state, t)}
          </span>
        </header>
        <p className="caption">
          {last.by} · {when(last.at)}
          {last.reason && ' · ' + refusal(last.reason, t)}
        </p>
        {p.state === 'approved' &&
          (over(p.terms.until) ? (
            <Feedback kind="hint" message={refusal('access has ended', t)} />
          ) : (
            publishAgain(p, o)
          ))}
      </article>
    );
  }
  const publishAgain = (p: Proposal, o: Overview) => (
    <div className="actions wrap">
      <button
        className="button primary"
        disabled={working || !o.may.approve || !o.connected}
        onClick={() => void post(`/proposals/${p.id}/publish`)}
      >
        <Icon name="upload" />
        {t('Publish approved revision', 'Freigegebene Version veröffentlichen')}
      </button>
      {!o.connected && <Feedback kind="hint" message={refusal('no connector registered', t)} />}
    </div>
  );

  function revision(r: Revision, o: Overview) {
    const from = o.proposals.find((p) => p.revision === r.revision && p.state === 'carried out');
    const approved = from?.events.find((e) => e.event === 'approved');
    // Asking twice while an outcome is unknown could publish twice.
    const pending = r.stages.some((s) => s.state === 'waiting' || s.state === 'reconciling');
    const lost = r.stages.some((s) => s.state === 'lost');
    const ended = r.stages.find((s) => s.stage === 'withdrawn')!.state;
    const confirmed = (stage: string) =>
      r.stages.some((s) => s.stage === stage && s.state === 'confirmed');
    return (
      <article
        key={r.revision}
        className="exchangeCard"
        data-card={r.revision}
        tabIndex={-1}
        aria-label={t('Revision ', 'Version ') + short(r.revision)}
      >
        <header className="row spread">
          <h4>{t('Revision ', 'Version ') + short(r.revision)}</h4>
          <span className={'badge ' + (r.current && ended === 'none' ? '' : 'neutral')}>
            {ended === 'confirmed'
              ? stageName('withdrawn', t)
              : ended !== 'none'
                ? t('Withdrawal under way', 'Rückzug läuft')
                : r.current
                  ? t('Current', 'Aktuell')
                  : t('Earlier revision', 'Frühere Version')}
          </span>
        </header>
        {from && (
          <p className="caption">
            <span className="mono">{from.shell}</span>
            <br />
            {t('Proposed by ', 'Vorgeschlagen von ') + from.by + ' · ' + when(from.at)}
            {approved && (
              <>
                <br />
                {t('Approved by ', 'Freigegeben von ') + approved.by + ' · ' + when(approved.at)}
                {approved.reason && ' · ' + approved.reason}
              </>
            )}
          </p>
        )}
        {r.until && ended === 'none' && (
          <Feedback
            kind="hint"
            message={
              over(r.until)
                ? [
                    t(
                      `The approved access ended on ${ends(r.until)}.`,
                      `Der freigegebene Zugriff endete am ${ends(r.until)}.`
                    ),
                    confirmed('discoverable') &&
                      t(
                        'The product stays listed until you withdraw it.',
                        'Das Produkt bleibt verzeichnet, bis Sie es zurückziehen.'
                      ),
                    r.current &&
                      t(
                        'Publish a new revision to give access again.',
                        'Für neuen Zugriff bitte eine neue Version veröffentlichen.'
                      ),
                  ]
                    .filter(Boolean)
                    .join(' ')
                : confirmed('offered')
                  ? t(
                      `The recipient can get the file until ${ends(r.until)}.`,
                      `Der Empfänger kann die Datei bis ${ends(r.until)} abrufen.`
                    )
                  : t(
                      `Access is approved until ${ends(r.until)}.`,
                      `Der Zugriff ist bis ${ends(r.until)} freigegeben.`
                    )
            }
          />
        )}
        <Stages
          until={r.until}
          over={over(r.until)}
          stages={r.stages}
          when={when}
          disabled={working}
          again={
            o.may.approve
              ? (stage) => setAsking({ what: 'again', id: r.revision, stage })
              : undefined
          }
        />
        {pending && (
          <Feedback
            kind="hint"
            message={t(
              'A step is under way or its result is being checked. This page updates by itself.',
              'Ein Schritt läuft, oder sein Ergebnis wird geprüft. Diese Seite aktualisiert sich selbst.'
            )}
          />
        )}
        {from &&
          r.current &&
          lost &&
          !pending &&
          !over(r.until) &&
          ended === 'none' &&
          publishAgain(from, o)}
        {open('again', r.revision) && (
          <Reason
            label={t('Why ask again?', 'Warum erneut anfragen?')}
            confirm={t('Ask again', 'Erneut anfragen')}
            disabled={working}
            cancel={() => setAsking(undefined)}
            send={(reason) =>
              void post(`/revisions/${r.revision}/again`, {
                reason,
                operation: asking!.stage!.retry,
              })
            }
          />
        )}
        {open('withdraw', r.revision) ? (
          <Reason
            label={t('Reason', 'Begründung')}
            confirm={t('Withdraw this revision', 'Diese Version zurückziehen')}
            danger
            disabled={working}
            cancel={() => setAsking(undefined)}
            send={(reason) => void post(`/revisions/${r.revision}/withdraw`, { reason })}
          >
            <p>
              {t(
                'This ends the offer, open negotiations and transfers, and later downloads under existing agreements. It cannot be undone. Copies the buyer already has stay with the buyer.',
                'Das beendet das Angebot, offene Verhandlungen und Übertragungen sowie spätere Abrufe aus bestehenden Verträgen. Es kann nicht rückgängig gemacht werden. Kopien, die der Kunde bereits hat, bleiben beim Kunden.'
              )}
            </p>
          </Reason>
        ) : (
          r.canWithdraw &&
          o.may.approve && (
            <div className="actions wrap">
              <button
                className="button light"
                data-asks={'withdraw ' + r.revision}
                disabled={working}
                onClick={() => setAsking({ what: 'withdraw', id: r.revision })}
              >
                {t('Withdraw…', 'Zurückziehen…')}
              </button>
            </div>
          )
        )}
      </article>
    );
  }

  const waiting = overview?.proposals.filter((p) => p.state === 'proposed') ?? [];
  const decided =
    overview?.proposals.filter((p) => p.state !== 'proposed' && p.state !== 'carried out') ?? [];
  return (
    <Modal title={t('Exchange with a buyer', 'Austausch mit einem Kunden')} onClose={close} wide>
      <Feedback
        kind="hint"
        message={t(
          'Test exchange. The participants are fictional and no partner is connected.',
          'Testaustausch. Die Teilnehmer sind fiktiv, es ist kein Partner verbunden.'
        )}
      />
      <Feedback message={error && refusal(error, t)} />
      <Feedback message={stale !== error ? stale && refusal(stale, t) : ''} />
      {!access.session ? (
        <div className="exchangeCard">
          <p>
            {t(
              'Sign in to propose a revision, approve one or see its state. Your drafts stay on this device.',
              'Melden Sie sich an, um eine Version vorzuschlagen, freizugeben oder ihren Stand zu sehen. Ihre Entwürfe bleiben auf diesem Gerät.'
            )}
          </p>
          <button className="button primary" disabled={working} onClick={() => void enter()}>
            <Icon name="lock" />
            {working
              ? t('Waiting for the sign-in window…', 'Warten auf das Anmeldefenster…')
              : t('Sign in', 'Anmelden')}
          </button>
          {working && (
            <button className="button light" onClick={giveUp}>
              {t('Cancel', 'Abbrechen')}
            </button>
          )}
        </div>
      ) : !overview ? (
        error || stale ? (
          <button className="button light" onClick={() => void refresh()}>
            <Icon name="refresh" />
            {t('Try again', 'Erneut versuchen')}
          </button>
        ) : (
          <Loading label={t('Loading the exchange…', 'Austausch laden…')} />
        )
      ) : (
        <div ref={body}>
          <p className="exchangeNews" role="status">
            {news}
          </p>
          {candidate && !sent && (
            <section aria-labelledby="exchange-propose">
              <h3 id="exchange-propose">{t('Propose this file', 'Diese Datei vorschlagen')}</h3>
              <div className="exchangeCard">
                <dl className="facts">
                  <div>
                    <dt>{t('Product file', 'Produktdatei')}</dt>
                    <dd>
                      {candidate.name}
                      <small className="mono">SHA-256 · {candidate.sha256}</small>
                    </dd>
                  </div>
                  {terms({
                    terms: limited
                      ? {
                          ...overview.terms,
                          policy: 'recipient-until/1',
                          until,
                        }
                      : overview.terms,
                  })}
                </dl>
                <fieldset className="exchangeEnd">
                  <legend>
                    {t(
                      'How long may the recipient get the file?',
                      'Wie lange darf der Empfänger die Datei abrufen?'
                    )}
                  </legend>
                  <label>
                    <input
                      type="radio"
                      name="exchange-end"
                      checked={!limited}
                      onChange={() => setLimited(false)}
                    />
                    {t('Until you withdraw it', 'Bis Sie sie zurückziehen')}
                  </label>
                  <label>
                    <input
                      type="radio"
                      name="exchange-end"
                      checked={limited}
                      onChange={() => setLimited(true)}
                    />
                    {t('Until a fixed time', 'Bis zu einem festen Zeitpunkt')}
                  </label>
                  {limited && (
                    <label className="field">
                      <span>
                        {t('Access ends (your local time)', 'Zugriff endet (Ihre Ortszeit)')}
                      </span>
                      <input
                        type="datetime-local"
                        required
                        max="9999-12-31T23:59"
                        value={end}
                        onChange={(e) => setEnd(e.target.value)}
                      />
                    </label>
                  )}
                  {over(until) && (
                    <Feedback
                      message={t(
                        'Choose a time in the future.',
                        'Bitte einen Zeitpunkt in der Zukunft wählen.'
                      )}
                    />
                  )}
                </fieldset>
                <p className="caption">
                  {t(
                    'Choose the original request file you received from the buyer. The receipt is bound to its exact bytes.',
                    'Wählen Sie die Originaldatei der Kundenanfrage. Der Empfangsnachweis ist an genau diese Datei gebunden.'
                  )}
                </p>
                <Feedback message={orderError} />
                <div className="actions wrap">
                  <FilePicker
                    accept=".json,application/json"
                    disabled={working}
                    label={
                      order ? order.name : t('Original buyer request…', 'Originale Kundenanfrage…')
                    }
                    onFiles={chooseOrder}
                  />
                  <button
                    className="button primary"
                    disabled={
                      working ||
                      !order ||
                      (limited && (!until || over(until))) ||
                      !overview.may.propose
                    }
                    onClick={() => void propose()}
                  >
                    <Icon name="arrow" />
                    {t('Propose for approval', 'Zur Freigabe vorschlagen')}
                  </button>
                </div>
                {!overview.may.propose && (
                  <Feedback
                    kind="hint"
                    message={t(
                      'Your account may not propose.',
                      'Ihr Konto darf nichts vorschlagen.'
                    )}
                  />
                )}
              </div>
            </section>
          )}
          {sent && (
            <Feedback
              kind="ok"
              message={t(
                'Proposed. Another person can approve it now.',
                'Vorgeschlagen. Eine andere Person kann nun freigeben.'
              )}
            />
          )}
          <section aria-labelledby="exchange-waiting">
            <h3 id="exchange-waiting" tabIndex={-1}>
              {t('Waiting for approval', 'Warten auf Freigabe')}
            </h3>
            {waiting.length ? (
              waiting.map((p) => proposal(p, overview))
            ) : (
              <p className="caption">{t('Nothing is waiting.', 'Nichts wartet.')}</p>
            )}
          </section>
          <section aria-labelledby="exchange-revisions">
            <h3 id="exchange-revisions">{t('Published revisions', 'Veröffentlichte Versionen')}</h3>
            {overview.revisions.length ? (
              overview.revisions.map((r) => revision(r, overview))
            ) : (
              <p className="caption">
                {t('Nothing published yet.', 'Noch nichts veröffentlicht.')}
              </p>
            )}
            {(overview.more > 0 || overview.skipped > 0) && (
              <div className="actions wrap">
                {overview.skipped > 0 && (
                  <button className="button light" disabled={working} onClick={() => setSkip(0)}>
                    {t('Newest revisions', 'Neueste Versionen')}
                  </button>
                )}
                {overview.more > 0 && (
                  <button
                    className="button light"
                    disabled={working}
                    onClick={() => setSkip(overview.skipped + overview.revisions.length)}
                  >
                    {t('Older revisions: ', 'Ältere Versionen: ') + overview.more}
                  </button>
                )}
              </div>
            )}
          </section>
          {decided.length > 0 && (
            <section aria-labelledby="exchange-decided">
              <h3 id="exchange-decided">{t('Not published', 'Nicht veröffentlicht')}</h3>
              {decided.map((p) => decision(p, overview))}
            </section>
          )}
          <p className="caption">
            {t('Signed in as ', 'Angemeldet als ') + overview.person + ' '}
            <button className="textButton small" onClick={leave}>
              {t('Forget sign-in', 'Anmeldung vergessen')}
            </button>
          </p>
        </div>
      )}
    </Modal>
  );
}
