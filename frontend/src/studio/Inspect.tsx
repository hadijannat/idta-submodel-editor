import { useEffect, useMemo, useRef, useState } from 'react';
import {
  bytes,
  download,
  filename,
  getPlan,
  rejectedSourceGuide,
  saveJson,
  size,
  standalone,
  upload,
} from './api';
import { matchesReceipt, restoreDraft, saveDraft } from './backup';
import { MaterialIdentifiers } from './MaterialIdentifiers';
import { formats, titles } from './language';
import { useGuide } from './useGuide';
import { useText } from './locale';
import {
  codeOf,
  compareDefinitions,
  createDraft,
  diff,
  identities,
  importDraft,
  iec61360Id,
  legacyReferences,
  restorableReferences,
  restoreReferences,
  updateReferences,
  shellOf,
  snapshot,
} from './model';
import { ChangeList } from './Review';
import { Control, Drop, Feedback, FilePicker, Icon, Loading, Modal } from './ui';
import type {
  Catalogue,
  Delivery,
  Draft,
  Mutate,
  Opened,
  SourceCheck,
  Guide,
  PublishedGuide,
} from './types';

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

function CompareReceipt({ source }: { source: SourceCheck }) {
  const t = useText();
  const [match, setMatch] = useState<boolean>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  async function compare(file: File) {
    setMatch(undefined);
    setError('');
    setBusy(true);
    try {
      setMatch(await matchesReceipt(file, source));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="stack gap-sm">
      <div className="row spread wrap">
        <FilePicker
          label={t('Compare with report', 'Mit Bericht vergleichen')}
          className="textButton"
          accept=".json"
          icon="shield"
          disabled={busy}
          onFiles={(files) => void compare(files[0])}
        />
        <small>
          {t(
            'Optional · choose a saved checks JSON',
            'Optional · gespeicherten Prüfbericht auswählen'
          )}
        </small>
      </div>
      {match !== undefined && (
        <Feedback
          kind={match ? 'ok' : 'error'}
          message={
            match
              ? t(
                  'Exact match. File size and SHA-256 agree with the report. The author of the report was not verified.',
                  'Exakte Übereinstimmung. Dateigröße und SHA-256 stimmen mit dem Bericht überein. Verfasser nicht geprüft.'
                )
              : t(
                  'This file differs from the checked download. Verify the source before using it.',
                  'Diese Datei weicht vom geprüften Download ab. Vor Verwendung die Quelle prüfen.'
                )
          }
        />
      )}
      <Feedback message={error} />
    </div>
  );
}

export function OpenDialog({
  catalogue,
  drafts,
  close,
  submit,
}: {
  catalogue: Catalogue;
  drafts: Draft[];
  close: () => void;
  submit: (draft: Draft, previous?: Draft, guide?: Guide) => void;
}) {
  const t = useText();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [candidate, setCandidate] = useState<Draft>();
  const [alternative, setAlternative] = useState<PublishedGuide>();
  const [delivery, setDelivery] = useState<Delivery>();
  const [selection, setSelection] = useState('');
  const [useRequest, setUseRequest] = useState(false);
  const [overwrite, setOverwrite] = useState(false);
  const pendingRequest = useRef<AbortController | null>(null);
  useEffect(() => () => pendingRequest.current?.abort(), []);
  async function startBlank(entry: PublishedGuide) {
    if (pendingRequest.current || loading) return;
    const controller = new AbortController();
    pendingRequest.current = controller;
    setLoading(true);
    try {
      const plan = await getPlan(entry, controller.signal);
      if (controller.signal.aborted) return;
      const verified = { ...entry, plan };
      submit(createDraft(verified, entry.title, 'Instance'), undefined, verified);
    } catch (e) {
      if (!controller.signal.aborted) setError((e as Error).message);
    } finally {
      pendingRequest.current = null;
      if (!controller.signal.aborted) setLoading(false);
    }
  }
  async function load(file: File) {
    if (pendingRequest.current || loading) return;
    const controller = new AbortController();
    const { signal } = controller;
    pendingRequest.current = controller;
    setLoading(true);
    setError('');
    setOverwrite(false);
    setAlternative(undefined);
    setDelivery(undefined);
    setSelection('');
    setUseRequest(false);
    try {
      if (/\.studio\.json$/i.test(file.name)) {
        const restored = await restoreDraft(file, signal);
        if (!signal.aborted) setCandidate(restored);
        return;
      }
      const data = await upload<Opened>(
        file,
        /\.zip$/i.test(file.name) ? 'delivery' : 'open',
        undefined,
        signal
      );
      if (signal.aborted) return;
      const opened = importDraft(data, file.name);
      if (data.delivery && opened.origin) {
        opened.origin.archiveSha256 = data.delivery.archiveSha256;
        opened.origin.name = data.delivery.file;
        opened.baseline = { ...opened.baseline!, name: data.delivery.file };
        setDelivery(data.delivery);
      }
      setCandidate(opened);
    } catch (e) {
      if (signal.aborted) return;
      // Preserve the reader error even if the browser cannot hash the source.
      const match = await rejectedSourceGuide(e, file, catalogue, signal).catch(() => undefined);
      if (signal.aborted) return;
      setAlternative(match);
      setError((e as Error).message);
    } finally {
      pendingRequest.current = null;
      if (!signal.aborted) setLoading(false);
    }
  }
  const original = candidate?.origin;
  const shells = candidate?.environment.assetAdministrationShells ?? [];
  const subs = candidate?.environment.submodels ?? [];
  const template = subs.some((sm) => sm.kind === 'Template');
  // A published source can contain both templates and sample instances.
  // Pin the bytes first and only offer the matching template submodels.
  const pinned = subs.flatMap((sm) => {
    if (sm.kind !== 'Template') return [];
    const key = codeOf(catalogue, sm);
    return key && catalogue[key].sha256 === original?.sha256 ? [key] : [];
  });
  const code = pinned.length === 1 ? pinned[0] : pinned.find((key) => key === selection);
  const isPinned = pinned.length > 0;
  const guide = useGuide(code ? catalogue[code] : undefined);
  const matches = candidate
    ? drafts.filter((row) => shellOf(row)?.id && shellOf(row)?.id === shells[0]?.id)
    : [];
  const existing =
    matches.length === 1 &&
    shellOf(matches[0])?.assetInformation.globalAssetId ===
      shells[0]?.assetInformation.globalAssetId &&
    shells[0]?.assetInformation.globalAssetId
      ? matches[0]
      : undefined;
  const conflicts = candidate
    ? drafts.filter(
        (o) => o !== existing && identities(o).some((id) => identities(candidate).includes(id))
      )
    : [];
  const errors = original?.issues.filter((p) => p.severity === 'error') ?? [];
  const changes = useMemo(
    () => (existing && candidate ? diff(snapshot(existing), snapshot(candidate)) : []),
    [existing, candidate]
  );
  function accept() {
    if (!candidate) return;
    if (existing && overwrite) {
      const updated = {
        ...candidate,
        id: existing.id,
        rev: existing.rev,
        label: existing.label,
        buyer: existing.buyer,
        history: existing.history,
        example: existing.example,
        sourceRow: existing.sourceRow,
        citations: existing.citations,
        restoredFrom: existing.restoredFrom,
      };
      submit(updated, existing);
    } else
      submit(useRequest && delivery?.buyer ? { ...candidate, buyer: delivery.buyer } : candidate);
  }
  return (
    <Modal
      title={t('Open and check a file', 'Datei öffnen und prüfen')}
      eyebrow={original?.name ?? candidate?.restoredFrom?.name}
      onClose={close}
      wide={!!candidate}
    >
      {!candidate ? (
        <>
          {!alternative && (
            <p className="intro">
              {t(
                'Inspect an existing product or template before creating a draft. The original file is never overwritten.',
                'Produkt oder Vorlage vor dem Import prüfen. Die Originaldatei bleibt unverändert.'
              )}
            </p>
          )}
          <Feedback message={error} />
          {alternative && (
            <section className="soft stack gap-sm">
              <strong>
                IDTA {alternative.number} · v{alternative.version} ·{' '}
                {t(alternative.title, alternative.titleDe)}
              </strong>
              <p>
                {t(
                  'Exact IDTA file match. The package stays closed. Start a blank product with new IDs, without importing values, files or links.',
                  'Exakte IDTA-Datei erkannt. Das Paket bleibt geschlossen. Ein leeres Produkt erhält neue IDs. Werte, Dateien und Links werden nicht importiert.'
                )}
              </p>
              {alternative.notes && <small>{t(...alternative.notes)}</small>}
              <button
                type="button"
                className="button primary"
                disabled={loading}
                onClick={() => void startBlank(alternative)}
              >
                {loading
                  ? t('Loading guide…', 'Vorlage laden…')
                  : t('Start blank guide', 'Mit leerer Vorlage starten')}
                <Icon name="arrow" />
              </button>
              <small className="mono digest">SHA-256 · {alternative.sha256}</small>
            </section>
          )}
          <Drop onFiles={(files) => void load(files[0])}>
            <div className={alternative ? 'row wrap' : 'uploadZone'}>
              {!alternative && (
                <>
                  <Icon name="folder" size={34} />
                  <h3>{t('Drop your file here', 'Datei hier ablegen')}</h3>
                  <p>AASX · JSON · XML · {t('Buyer ZIP', 'Kunden-ZIP')} · .studio.json</p>
                </>
              )}
              <FilePicker
                disabled={loading}
                label={
                  alternative
                    ? t('Choose another file', 'Andere Datei wählen')
                    : t('Choose file', 'Datei wählen')
                }
                accept=".aasx,.json,.xml,.zip"
                onFiles={(f) => void load(f[0])}
              />
            </div>
          </Drop>
          {loading && !alternative && (
            <Loading label={t('Reading the model and attachments…', 'Modell und Anhänge lesen…')} />
          )}
          {!alternative && (
            <p className="caption">
              {t(
                'One AAS environment per package. AAS 3.0 and 3.1 XML are detected by namespace. JSON is checked against 3.1 by default.',
                'Eine AAS-Umgebung je Paket. XML wird nach Namensraum erkannt. JSON wird standardmäßig gegen 3.1 geprüft.'
              )}
            </p>
          )}
        </>
      ) : candidate.restoredFrom ? (
        <>
          <div>
            <div className="overline">{t('Draft backup', 'Entwurfssicherung')}</div>
            <h3>{candidate.label}</h3>
            <p>
              {subs.length}{' '}
              {subs.length === 1 ? t('submodel', 'Teilmodell') : t('submodels', 'Teilmodelle')} ·{' '}
              {candidate.files.length}{' '}
              {candidate.files.length === 1 ? t('file', 'Datei') : t('files', 'Dateien')} ·{' '}
              {candidate.buyer?.name ?? t('No buyer request', 'Keine Kundenanfrage')}
            </p>
            <small className="mono digest">SHA-256 · {candidate.restoredFrom.sha256}</small>
          </div>
          <Feedback
            kind="hint"
            message={t(
              'Restoring creates a separate draft with the original product IDs. Source notes and history come from this backup. Run a fresh review before delivery.',
              'Wiederherstellung erstellt einen eigenen Entwurf mit den ursprünglichen Produktkennungen. Quellhinweise und Verlauf stammen aus der Sicherung. Vor der Lieferung erneut prüfen.'
            )}
          />
          {(matches.length > 0 || conflicts.length > 0) && (
            <Feedback
              kind="hint"
              message={t(
                'Another local product uses these IDs. Resolve duplicates before delivery.',
                'Ein anderes lokales Produkt verwendet diese Kennungen. Duplikate vor der Lieferung beheben.'
              )}
            />
          )}
          <div className="actions wrap">
            <button className="button light" onClick={() => setCandidate(undefined)}>
              {t('Choose another file', 'Andere Datei wählen')}
            </button>
            <button className="button primary" onClick={() => submit(candidate)}>
              {t('Restore as new draft', 'Als neuen Entwurf wiederherstellen')}
              <Icon name="arrow" />
            </button>
          </div>
        </>
      ) : (
        original && (
          <>
            <div className="row spread wrap">
              <span className="badge neutral">
                {formats[original.format]} · {size(original.size)}
              </span>
              <button className="textButton" onClick={() => setCandidate(undefined)}>
                {t('Choose another file', 'Andere Datei wählen')}
              </button>
            </div>
            <div className="stats">
              {[
                [shells.length, shells.length === 1 ? 'Shell' : 'Shells'],
                [
                  subs.length,
                  subs.length === 1 ? t('Submodel', 'Teilmodell') : t('Submodels', 'Teilmodelle'),
                ],
                [
                  candidate.environment.conceptDescriptions?.length ?? 0,
                  candidate.environment.conceptDescriptions?.length === 1
                    ? t('Definition', 'Definition')
                    : t('Definitions', 'Definitionen'),
                ],
                [
                  candidate.files.length,
                  candidate.files.length === 1 ? t('File', 'Datei') : t('Files', 'Dateien'),
                ],
              ].map(([n, caption]) => (
                <div key={caption}>
                  <strong>{n}</strong>
                  <small>{caption}</small>
                </div>
              ))}
            </div>
            <div>
              <h3>
                {original.engine} ·{' '}
                {original.issues.some((i) => i.group === 'model' && i.severity === 'error')
                  ? t('Model errors', 'Modellfehler')
                  : t('Model check passed', 'Modellprüfung bestanden')}
              </h3>
              {original.targetBasis === 'default' && (
                <p className="caption">
                  {t(
                    'JSON does not declare the source AAS version. The default check uses 3.1. Confirm the target with your buyer before delivery.',
                    'JSON nennt keine AAS-Version. Die Standardprüfung verwendet 3.1. Zielversion vor der Lieferung mit dem Kunden abstimmen.'
                  )}
                </p>
              )}
              <small>
                {t('Delivery findings', 'Lieferhinweise')} · {errors.length} {t('to fix', 'offen')}{' '}
                · {original.issues.length - errors.length}{' '}
                {original.issues.length - errors.length === 1
                  ? t('warning', 'Warnung')
                  : t('warnings', 'Warnungen')}
              </small>
            </div>
            {!!original.legacyIec61360 && (
              <small>
                {t('Older IEC 61360 references retained', 'Ältere IEC-61360-Verweise beibehalten')}{' '}
                · {original.legacyIec61360}.{' '}
                {t(
                  'Review them in Technical details → Definitions.',
                  'Unter Technische Details → Definitionen prüfen.'
                )}
              </small>
            )}
            <MaterialIdentifiers rows={original.materialIdDifferences} />
            {!!original.issues.length && (
              <div className="scrollList bordered">
                {original.issues.map((p, i) => (
                  <div className="problemRow" key={i}>
                    <span className={'badge ' + (p.severity === 'error' ? 'amber' : 'neutral')}>
                      {p.group}
                    </span>
                    <div className="flex">
                      {p.message}
                      <small className="mono">{p.path}</small>
                    </div>
                  </div>
                ))}
              </div>
            )}
            {candidate.files.length > 0 && (
              <details className="changes">
                <summary>
                  <Icon name="right" size={14} />
                  {t('Attachment inventory', 'Dateiliste')}
                </summary>
                {candidate.files.map((f) => (
                  <div key={f.path} className="change">
                    <strong>{f.path}</strong>
                    <small>
                      {f.media} · {size(f.size)}
                    </small>
                    <small className="mono">{f.sha256}</small>
                  </div>
                ))}
              </details>
            )}
            <div className="mono digest">SHA-256 · {original.sha256}</div>
            {delivery ? (
              <div className="stack gap-sm">
                <Feedback
                  kind="ok"
                  message={t(
                    'Buyer ZIP matched. The file agrees with checks.json and was inspected again. Sender identity is unverified.',
                    'Kunden-ZIP stimmt überein. Datei passt zu checks.json und wurde erneut geprüft. Identität des Absenders ungeprüft.'
                  )}
                />
                {delivery.buyer && !overwrite && (
                  <label className="check">
                    <input
                      type="checkbox"
                      checked={useRequest}
                      onChange={(event) => setUseRequest(event.target.checked)}
                    />
                    {t('Apply the enclosed request · ', 'Enthaltene Anfrage anwenden · ') +
                      delivery.buyer.name +
                      ' · v' +
                      delivery.buyer.version}
                  </label>
                )}
                <small className="mono digest">ZIP · SHA-256 · {delivery.archiveSha256}</small>
              </div>
            ) : (
              <CompareReceipt source={original} />
            )}
            {pinned.length > 1 ? (
              <label className="field">
                <span>{t('Template in this file', 'Vorlage in dieser Datei')}</span>
                <select value={selection} onChange={(e) => setSelection(e.target.value)}>
                  <option value="">{t('Choose a template', 'Vorlage wählen')}</option>
                  {pinned.map((key) => (
                    <option key={key} value={key}>
                      {t(titles(catalogue[key])[0], titles(catalogue[key])[1])}
                    </option>
                  ))}
                </select>
                <small>
                  {t(
                    'Start a blank product with new identifiers. Example instances stay in the original file.',
                    'Ein leeres Produkt mit neuen Kennungen erstellen. Beispiele bleiben in der Originaldatei.'
                  )}
                </small>
              </label>
            ) : template ? (
              <Feedback
                kind="hint"
                message={
                  isPinned
                    ? t(
                        'This is the pinned template. Create a blank product with new identifiers.',
                        'Diese Vorlage ist hinterlegt. Ein leeres Produkt mit neuen Kennungen erstellen.'
                      )
                    : t(
                        'This template is available for inspection only. Start a new product to use a built-in template.',
                        'Diese Vorlage kann nur geprüft werden. Neues Produkt mit einer integrierten Vorlage anlegen.'
                      )
                }
              />
            ) : shells.length > 1 ? (
              <Feedback
                kind="hint"
                message={t(
                  'This package has multiple shells. It can be inspected here. Edit one shell at a time in a separate package.',
                  'Das Paket hat mehrere Shells. Zur Bearbeitung bitte eine Shell pro Paket verwenden.'
                )}
              />
            ) : existing ? (
              <>
                <Feedback
                  kind="hint"
                  message={
                    t(
                      'A local product has the same shell ID · ',
                      'Lokales Produkt mit derselben Shell-ID · '
                    ) + existing.label
                  }
                />
                <ChangeList name={existing.label} changes={changes} />
                <label className="check">
                  <input
                    type="checkbox"
                    checked={overwrite}
                    onChange={(e) => setOverwrite(e.target.checked)}
                  />
                  {t(
                    'Replace this local draft with the inspected file and keep its buyer request',
                    'Lokalen Entwurf ersetzen und Kundenanfrage behalten'
                  )}
                </label>
              </>
            ) : null}
            {!!conflicts.length && !template && (
              <Feedback
                kind="hint"
                message={
                  t('IDs also appear in ', 'Kennungen auch in ') +
                  conflicts.map((d) => d.label).join(', ') +
                  t('. Resolve these conflicts before delivery.', '. Vor der Lieferung auflösen.')
                }
              />
            )}
            <div className="actions wrap">
              <button
                className="button light"
                onClick={() => saveJson(filename(candidate.label) + '-input-check.json', original)}
              >
                <Icon name="download" />
                {t('Save input report', 'Prüfbericht speichern')}
              </button>
              {template && isPinned ? (
                guide.error ? (
                  <>
                    <Feedback message={guide.error} />
                    <button className="button light" onClick={guide.retry}>
                      {t('Retry', 'Erneut versuchen')}
                    </button>
                  </>
                ) : (
                  <button
                    className="button primary"
                    disabled={!guide.ready}
                    onClick={() =>
                      guide.ready &&
                      submit(
                        createDraft(guide.ready, guide.ready.title, 'Instance'),
                        undefined,
                        guide.ready
                      )
                    }
                  >
                    {t('Create product', 'Produkt erstellen')}
                    <Icon name="arrow" />
                  </button>
                )
              ) : template || shells.length > 1 ? (
                standalone ? (
                  <button className="button primary" onClick={close}>
                    {t('Done', 'Fertig')}
                  </button>
                ) : (
                  <a className="button primary" href="/" target="_blank" rel="noreferrer">
                    {t('Full editor', 'Vollständiger Editor')}
                    <Icon name="external" />
                  </a>
                )
              ) : (
                <button className="button primary" onClick={accept}>
                  {overwrite
                    ? t('Replace draft', 'Entwurf ersetzen')
                    : t('Open as new draft', 'Als neuen Entwurf öffnen')}
                  <Icon name="arrow" />
                </button>
              )}
            </div>
          </>
        )
      )}
    </Modal>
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
