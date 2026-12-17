import { useEffect, useMemo, useRef, useState } from 'react';
import { filename } from './fileData';
import { getPlan, rejectedSourceGuide, upload } from './api';
import { saveJson } from './downloads';
import { standalone } from './runtime';
import { buyerFeedback } from './buyerRequest';
import BuyerSummary from './BuyerSummary';
import { restoreDraft } from './backup';
import { CompareReceipt, InputReport } from './InputReport';
import { titles } from './language';
import { useGuide } from './useGuide';
import { useText } from './locale';
import { codeOf, createDraft, diff, identities, importDraft, shellOf, snapshot } from './model';
import { ChangeList } from './ChangeList';
import { Drop, Feedback, FilePicker, Icon, Loading, Modal } from './ui';
import type { Catalogue, Delivery, Draft, Guide, PublishedGuide } from './types';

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
      const data = await upload(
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
      setError(buyerFeedback(e, t));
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
          {candidate.buyer?.schemaVersion === 2 && (
            <BuyerSummary buyer={candidate.buyer} catalogue={catalogue} />
          )}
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
            <InputReport
              candidate={candidate}
              source={original}
              onChoose={() => setCandidate(undefined)}
            />
            {delivery ? (
              <div className="stack gap-sm">
                <Feedback
                  kind="ok"
                  message={t(
                    'Buyer ZIP matched. The file agrees with checks.json and was inspected again. Sender identity is unverified.',
                    'Kunden-ZIP stimmt überein. Datei passt zu checks.json und wurde erneut geprüft. Identität des Absenders ungeprüft.'
                  )}
                />
                {delivery.buyer?.schemaVersion === 2 && (
                  <BuyerSummary buyer={delivery.buyer} catalogue={catalogue} />
                )}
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
