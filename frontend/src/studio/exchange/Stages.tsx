// SPDX-License-Identifier: MPL-2.0
import { Icon, type IconName } from '../ui';
import { useText } from '../locale';
import { outsider, stageName, stateName } from './words';
import type { Stage, StageState } from './types';

const icons: Record<StageState, IconName> = {
  none: 'more',
  waiting: 'clock',
  reconciling: 'refresh',
  confirmed: 'check',
  failed: 'alert',
  lost: 'alert',
  replaced: 'history',
  ended: 'close',
};

/** Digests, identifiers and counts a step recorded. Nested values stay in the store. */
function facts(evidence: Stage['evidence']) {
  return Object.entries(evidence ?? {}).filter(([, v]) =>
    ['string', 'number', 'boolean'].includes(typeof v)
  );
}

/** The time belongs to the confirmed step, not to what has made it history since. */
const past = (s: Stage) => s.state !== 'confirmed' && !!s.evidence;

export function Stages({
  stages,
  when,
  disabled,
  again,
  until,
  over,
}: {
  stages: Stage[];
  until: string | null;
  /** Whether that time has passed. */
  over: boolean;
  when: (at: number) => string;
  disabled: boolean;
  /** Absent if this person may not ask again. */
  again?: (stage: Stage) => void;
}) {
  const t = useText();
  return (
    <ol className="exchangeStages">
      {stages
        .filter((s) => s.stage !== 'withdrawn' || s.state !== 'none')
        .map((s) => {
          const known = facts(s.evidence);
          const seen = outsider(s, t);
          const late = until !== null && s.at !== undefined && s.at * 1000 >= Date.parse(until);
          return (
            <li key={s.stage} className={s.state}>
              <Icon name={icons[s.state]} size={16} />
              <div>
                <strong>{stageName(s.stage, t)}</strong>
                <span>
                  {stateName(s.state, t)}
                  {s.at !== undefined &&
                    ' · ' + (past(s) ? t('was confirmed ', 'war bestätigt ') : '') + when(s.at)}
                  {!!s.attempt && ' · ' + t('attempt ', 'Versuch ') + (s.attempt + 1)}
                </span>
                {seen && <small>{seen}</small>}
                {known.length > 0 && (
                  <details>
                    <summary>{t('Evidence', 'Nachweis')}</summary>
                    <dl className="facts">
                      {known.map(([key, value]) => (
                        <div key={key}>
                          <dt>{key}</dt>
                          <dd className="mono">{String(value)}</dd>
                        </div>
                      ))}
                    </dl>
                  </details>
                )}
                {s.state === 'failed' && (
                  <small>
                    {s.retry
                      ? over
                        ? t(
                            'A connector ended this request. The approved access is over, so nobody can ask again.',
                            'Ein Konnektor hat diese Anfrage beendet. Der freigegebene Zugriff ist vorbei, daher kann niemand erneut anfragen.'
                          )
                        : t(
                            'A connector ended this request. An approver can ask again.',
                            'Ein Konnektor hat diese Anfrage beendet. Eine freigebende Person kann erneut anfragen.'
                          )
                      : late
                        ? s.stage === 'transferred'
                          ? t(
                              'The approved access ended before this step was recorded. If the transfer had begun, the recipient may have the file.',
                              'Der freigegebene Zugriff endete, bevor dieser Schritt festgehalten wurde. Hatte die Übertragung begonnen, hat der Empfänger die Datei möglicherweise.'
                            )
                          : t(
                              'The approved access ended before this step was done.',
                              'Der freigegebene Zugriff endete, bevor dieser Schritt erledigt war.'
                            )
                        : t(
                            'This step was refused and will not be repeated. The operator finds the reason in the log of the worker.',
                            'Dieser Schritt wurde abgelehnt und wird nicht wiederholt. Der Betreiber findet den Grund im Protokoll des Workers.'
                          )}
                  </small>
                )}
                {s.retry && again && !over && (
                  <button
                    type="button"
                    className="textButton small"
                    disabled={disabled}
                    onClick={() => again(s)}
                  >
                    {t('Ask again', 'Erneut anfragen')}
                  </button>
                )}
              </div>
            </li>
          );
        })}
    </ol>
  );
}
