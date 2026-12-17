import { useMemo, useState } from 'react';
import { bytes, filename, size } from './fileData';
import { download, saveJson } from './downloads';
import { saveDraft } from './backup';
import { useText } from './locale';
import {
  codeOf,
  compareDefinitions,
  diff,
  iec61360Id,
  legacyReferences,
  restorableReferences,
  restoreReferences,
  updateReferences,
  shellOf,
  snapshot,
} from './model';
import { ChangeList } from './ChangeList';
import { Control, Feedback, Icon, Modal } from './ui';
import type { Catalogue, Draft, Mutate } from './types';

export function BackupButton({ draft }: { draft: Draft }) {
  const t = useText();
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState<Pick<Draft, 'id' | 'rev'>>();
  async function backup() {
    setError('');
    setSaving(true);
    setSaved(undefined);
    try {
      if (await saveDraft(draft)) setSaved({ id: draft.id, rev: draft.rev });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }
  return (
    <div className="stack gap-sm">
      <button
        type="button"
        className="button light"
        disabled={saving}
        onClick={() => void backup()}
      >
        <Icon name="download" />
        {t('Back up draft', 'Entwurf sichern')}
      </button>
      {saved?.id === draft.id && saved.rev === draft.rev && (
        <small role="status">
          {t('Backup prepared · ', 'Sicherung erstellt · ') +
            filename(draft.label) +
            '.studio.json'}
        </small>
      )}
      <Feedback message={error} />
    </div>
  );
}

export function Inspector({
  draft: d,
  catalogue,
  mutate,
  showDefinitions,
  close,
}: {
  draft: Draft;
  catalogue: Catalogue;
  mutate: Mutate;
  showDefinitions: boolean;
  close: () => void;
}) {
  const t = useText();
  const [tab, setTab] = useState(showDefinitions ? 'definitions' : 'contents');
  const { missing, changed, ambiguous, omitted } = useMemo(
    () => compareDefinitions(d, catalogue),
    [d, catalogue]
  );
  const older = useMemo(() => legacyReferences(d), [d]);
  const reversible = useMemo(() => restorableReferences(d, catalogue), [d, catalogue]);
  const [updated, setUpdated] = useState(false);
  const shell = shellOf(d);
  const [search, setSearch] = useState('');
  const definitions = d.environment.conceptDescriptions ?? [];
  const subset = definitions.filter((cd) =>
    [cd.id, cd.idShort, cd.displayName?.[0]?.text]
      .join(' ')
      .toLowerCase()
      .includes(search.trim().toLowerCase())
  );
  return (
    <Modal
      title={t('Technical details', 'Technische Details')}
      eyebrow={d.label}
      onClose={close}
      wide
    >
      <div className="segmented">
        {[
          ['contents', t('Contents', 'Inhalt')],
          ['definitions', t('Definitions', 'Definitionen')],
          ['json', 'JSON'],
        ].map(([key, title]) => (
          <button key={key} aria-pressed={tab === key} onClick={() => setTab(key)}>
            {title}
          </button>
        ))}
      </div>
      {tab === 'contents' ? (
        <>
          <dl className="facts">
            {shell && (
              <>
                <div>
                  <dt>{t('Shell ID', 'Shell-ID')}</dt>
                  <dd className="mono">{shell.id || '—'}</dd>
                </div>
                <div>
                  <dt>{t('Global asset ID', 'Globale Asset-ID')}</dt>
                  <dd className="mono">{shell.assetInformation.globalAssetId || '—'}</dd>
                </div>
              </>
            )}
            {d.environment.submodels?.map((sm, i) => (
              <div key={i}>
                <dt>
                  {t('Submodel ID', 'Teilmodell-ID')} {i + 1}
                </dt>
                <dd className="mono">{sm.id || '—'}</dd>
              </div>
            ))}
          </dl>
          <div>
            <h3>{t('Submodels', 'Teilmodelle')}</h3>
            {d.environment.submodels?.map((sm, i) => {
              const code = codeOf(catalogue, sm);
              const current = code && catalogue[code];
              return (
                <div className="change" key={i}>
                  <strong>
                    {current
                      ? 'IDTA ' + current.number + ' · ' + current.title + ' v' + current.version
                      : sm.idShort || sm.id}
                  </strong>
                  <small>{sm.administration?.templateId}</small>
                  {current && (
                    <small className="mono">
                      {t('Template SHA-256', 'Vorlage SHA-256')} · {current.sha256}
                    </small>
                  )}
                </div>
              );
            })}
          </div>
          <div>
            <h3>
              {t('Included files', 'Enthaltene Dateien')} · {d.files.length}
            </h3>
            {d.files.map((file) => (
              <div key={file.path} className="row spread change">
                <div className="flex">
                  <strong>{file.path}</strong>
                  <small>
                    {size(file.size)} · {file.media}
                  </small>
                  <small className="mono">{file.sha256}</small>
                </div>
                <Control
                  title={t('Download ', 'Herunterladen ') + file.path}
                  icon="download"
                  onClick={() => download(file.path.split('/').pop()!, bytes(file.data))}
                />
              </div>
            ))}
          </div>
          {d.origin && (
            <div>
              <h3>{t('Original input', 'Originaldatei')}</h3>
              <small>
                {d.origin.name} · {d.origin.engine}
              </small>
              <small className="mono">SHA-256 · {d.origin.sha256}</small>
            </div>
          )}
        </>
      ) : tab === 'json' ? (
        <>
          <p className="caption">
            {t(
              'Current model before delivery checks. File bytes are listed separately.',
              'Aktuelles Modell vor der Prüfung. Dateiinhalte sind separat aufgeführt.'
            )}
          </p>
          <pre className="jsonViewer">{JSON.stringify(d.environment, null, 2)}</pre>
        </>
      ) : (
        <>
          {updated && !older.length && (
            <Feedback
              kind="ok"
              message={t(
                'Updated the IEC 61360 references in this draft. Review the package again or use Undo to restore the originals.',
                'IEC-61360-Verweise im Entwurf aktualisiert. Paket erneut prüfen oder die Änderung rückgängig machen.'
              )}
            />
          )}
          {older.length > 0 && (
            <div className="callout referenceUpdate">
              <Icon name="info" />
              <div className="flex">
                <strong>
                  {t('Older IEC 61360 references', 'Ältere IEC-61360-Verweise')} · {older.length}
                </strong>
                <p>
                  {t(
                    'Some readers flag the older IDs. Keeping them preserves the original definitions. Updating changes only the listed references in this draft.',
                    'Manche Anwendungen melden ältere IDs. Beibehalten schützt die Originaldefinitionen. Aktualisieren ändert nur die aufgeführten Verweise in diesem Entwurf.'
                  )}
                </p>
                <details className="referenceList">
                  <summary>
                    {t('Review affected definitions', 'Betroffene Definitionen prüfen')}
                  </summary>
                  <div className="scrollList">
                    {older.map(({ index, position, label, from }) => (
                      <div className="referenceEntry" key={index + '-' + position}>
                        <strong>{label}</strong>
                        <small className="mono">{from}</small>
                      </div>
                    ))}
                  </div>
                  <strong>{t('New reference', 'Neuer Verweis')}</strong>
                  <small className="mono">{iec61360Id}</small>
                </details>
                {d.buyer?.require.includes('definitions') ? (
                  <p>
                    {t(
                      'This buyer requires the original definitions. The references will be preserved.',
                      'Dieser Kunde verlangt die Originaldefinitionen. Die Verweise bleiben erhalten.'
                    )}
                  </p>
                ) : (
                  <button
                    className="textButton"
                    onClick={() => {
                      mutate(
                        updateReferences,
                        t('Updated IEC 61360 references', 'IEC-61360-Verweise aktualisiert')
                      );
                      setUpdated(true);
                    }}
                  >
                    {t('Update references', 'Verweise aktualisieren')}{' '}
                    <Icon name="arrow" size={15} />
                  </button>
                )}
                <a
                  className="textButton"
                  target="_blank"
                  rel="noreferrer"
                  href="https://industrialdigitaltwin.io/aas-specifications/IDTA-01003-a/v3.1.1/specification.html"
                >
                  IDTA 01003-a · v3.1.1 <Icon name="external" size={14} />
                </a>
              </div>
            </div>
          )}
          {reversible.length > 0 && (
            <div className="callout">
              <Icon name="undo" />
              <div className="flex">
                <strong>
                  {t(
                    'Original template references available',
                    'Ursprüngliche Vorlagenverweise verfügbar'
                  )}{' '}
                  · {reversible.length}
                </strong>
                <p>
                  {t(
                    'Only the IEC 61360 reference differs in these definitions. Restore it if your buyer needs the original IDs.',
                    'Bei diesen Definitionen weicht nur der IEC-61360-Verweis ab. Bei Bedarf die ursprünglichen IDs wiederherstellen.'
                  )}
                </p>
                <button
                  className="textButton"
                  onClick={() => {
                    mutate(
                      (next) => restoreReferences(next, catalogue),
                      t(
                        'Restored original IEC 61360 references',
                        'Ursprüngliche IEC-61360-Verweise wiederhergestellt'
                      )
                    );
                    setUpdated(false);
                  }}
                >
                  {t('Restore original references', 'Originalverweise wiederherstellen')}
                </button>
              </div>
            </div>
          )}
          {ambiguous.length > 0 && (
            <details className="changes">
              <summary>
                {t(
                  'Different originals for the same ID',
                  'Unterschiedliche Originale mit gleicher ID'
                )}{' '}
                · {ambiguous.length}
              </summary>
              <p>
                {t(
                  'The templates disagree. Studio cannot restore a single original for these IDs. Check the product definitions with your buyer.',
                  'Die Vorlagen widersprechen sich. Für diese IDs lässt sich kein eindeutiges Original wiederherstellen. Definitionen mit dem Kunden prüfen.'
                )}
              </p>
              {ambiguous.map((id) => (
                <small className="mono" key={id}>
                  {id}
                </small>
              ))}
            </details>
          )}
          {omitted.length > 0 && (
            <details className="changes">
              <summary>
                {t('Originals excluded from guides', 'Nicht übernommene Originaldefinitionen')} ·{' '}
                {omitted.length}
              </summary>
              <p>
                {t(
                  'These source definitions do not pass validation. See the guide for details.',
                  'Diese Quelldefinitionen erfüllen die Prüfregeln nicht. Details in der Vorlage.'
                )}
              </p>
              {omitted.map((id) => (
                <small className="mono" key={id}>
                  {id}
                </small>
              ))}
            </details>
          )}
          {missing.length > 0 && (
            <div className="callout">
              <Icon name="file" />
              <div>
                <strong>
                  {missing.length}{' '}
                  {t('missing template definitions', 'fehlende Vorlagendefinitionen')}
                </strong>
                <p>
                  {t(
                    'Add the original IDTA concept descriptions for offline use. Your existing definitions are kept.',
                    'IDTA-Begriffsdefinitionen zur Offline-Nutzung ergänzen. Vorhandene Einträge bleiben erhalten.'
                  )}
                </p>
                <button
                  className="textButton"
                  onClick={() =>
                    mutate(
                      (next) => {
                        next.environment.conceptDescriptions = [
                          ...(next.environment.conceptDescriptions ?? []),
                          ...structuredClone(missing),
                        ];
                      },
                      t('Added missing template definitions', 'Fehlende Definitionen ergänzt')
                    )
                  }
                >
                  <Icon name="plus" size={15} />
                  {t('Add missing definitions', 'Fehlende Definitionen ergänzen')}
                </button>
              </div>
            </div>
          )}
          {changed.length > 0 && (
            <details className="changes">
              <summary>
                <Icon name="right" size={15} />
                {changed.length}{' '}
                {changed.length === 1
                  ? t(
                      'definition differs from the template',
                      'Definition weicht von der Vorlage ab'
                    )
                  : t(
                      'definitions differ from the template',
                      'Definitionen weichen von der Vorlage ab'
                    )}
              </summary>
              <p>
                {t(
                  'Check that your buyer accepts these differences before delivery.',
                  'Vor der Lieferung prüfen, ob der Kunde diese Abweichungen akzeptiert.'
                )}
              </p>
              {changed.map((cd) => (
                <div key={cd.id} className="change">
                  <strong>{cd.idShort || cd.id}</strong>
                  <small className="mono">{cd.id}</small>
                </div>
              ))}
            </details>
          )}
          <label className="search">
            <Icon name="search" />
            <input
              type="search"
              aria-label={t('Search definitions', 'Definitionen suchen')}
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={t('Search names or semantic IDs', 'Namen oder semantische IDs suchen')}
            />
          </label>
          <strong>
            {subset.length} {t('concept descriptions', 'Begriffsdefinitionen')}
          </strong>
          <div className="scrollList">
            {subset.map((cd, i) => (
              <details key={i} className="changes">
                <summary>
                  <Icon name="right" size={15} />
                  {cd.idShort || cd.id}
                </summary>
                <small className="mono">{cd.id}</small>
                <pre className="jsonViewer">{JSON.stringify(cd, null, 2)}</pre>
              </details>
            ))}
          </div>
        </>
      )}
    </Modal>
  );
}

export function History({ draft: d, close }: { draft: Draft; close: () => void }) {
  const t = useText();
  const changes = useMemo(() => (d.baseline ? diff(d.baseline.fields, snapshot(d)) : []), [d]);
  return (
    <Modal title={t('Product history', 'Produktverlauf')} eyebrow={d.label} onClose={close} wide>
      <div className="backupBox">
        <div>
          <strong>{t('Keep a working copy', 'Arbeitskopie sichern')}</strong>
          <p>
            {t(
              'Private backup with attachments, buyer rules, source data and history. Use Open file to restore it as a new draft.',
              'Private Sicherung samt Anhängen, Kundenregeln, Quelldaten und Verlauf. Über „Datei öffnen“ als neuen Entwurf wiederherstellen.'
            )}
          </p>
        </div>
        <BackupButton draft={d} />
      </div>
      {d.restoredFrom && (
        <Feedback
          kind="hint"
          message={
            t(
              'Restored history and source notes were supplied by ',
              'Verlauf und Quellhinweise stammen aus '
            ) + d.restoredFrom.name
          }
        />
      )}
      {d.baseline && <ChangeList name={d.baseline.name} changes={changes} />}
      {d.citations.length > 0 && (
        <div>
          <h3>{t('Confirmed sources', 'Bestätigte Quellen')}</h3>
          <div className="scrollList">
            {d.citations.map((c, i) => (
              <details className="changes" key={i}>
                <summary>
                  <Icon name="right" size={15} />
                  {c.key} · {c.value}
                </summary>
                <p>
                  {c.restored && t('From backup · ', 'Aus Sicherung · ')}
                  {c.file} · {c.page ? t('Page ', 'Seite ') + c.page : t('Row ', 'Zeile ') + c.row}
                </p>
                <blockquote>{c.text}</blockquote>
                <small className="mono">SHA-256 · {c.sha256}</small>
              </details>
            ))}
          </div>
        </div>
      )}
      <div>
        <h3>{t('Recent activity', 'Letzte Änderungen')}</h3>
        <div className="scrollList">
          {[...d.history].reverse().map((entry, i) => (
            <div key={i} className="change row spread">
              <span>{entry.action}</span>
              <small>{new Date(entry.at).toLocaleString()}</small>
            </div>
          ))}
        </div>
      </div>
      <button
        className="button light"
        onClick={() =>
          saveJson(filename(d.label) + '-history.json', {
            history: d.history,
            confirmedSources: d.citations,
            changes,
          })
        }
      >
        <Icon name="download" />
        {t('Download history', 'Verlauf herunterladen')}
      </button>
    </Modal>
  );
}
