import { can } from './webSession';
import { nextRevision, packageProblem } from './designer';
import { useBuyerDesign, type DesignerProps } from './useBuyerDesign';
import { Feedback, FilePicker, Icon, Modal } from './ui';
import BuyerSummary from './BuyerSummary';
import PackageControls from './PackageControls';
import DesignerGuides from './DesignerGuides';
import DesignerFields from './DesignerFields';
import TermChanges from './TermChanges';
import './designer.css';

export default function BuyerDesigner(props: DesignerProps) {
  const {
    t,
    catalogue,
    leave,
    pending,
    confirm,
    busy,
    route,
    group,
    rejected,
    view,
    review,
    move,
    labels,
    stepHeading,
    buyer,
    change,
    source,
    guard,
    openCopy,
    options,
    load,
    base,
    originals,
    reject,
    setError,
    edit,
    select,
    selection,
    langs,
    setLangs,
    checked,
    issued,
    problem,
    invalid,
    badField,
    cancelRead,
    error,
    feedback,
    counts,
    sizeText,
    isStored,
    dirty,
    previous,
    next,
    revision,
    persist,
    recovery,
    recover,
  } = useBuyerDesign(props);
  return (
    <Modal
      title={t('Buyer Requirements Designer', 'Anforderungen gestalten')}
      eyebrow={t('Procurement · Request schema v2', 'Einkauf · Anfrageschema v2')}
      wide
      onClose={leave}
    >
      <div className="designer">
        {pending && (
          <Modal
            title={t('Discard unsaved request changes?', 'Ungespeicherte Änderungen verwerfen?')}
            onClose={() => confirm(undefined)}
          >
            <p className="intro">
              {t(
                'Your saved requests and downloaded files will stay unchanged.',
                'Gespeicherte Anfragen und heruntergeladene Dateien bleiben unverändert.'
              )}
            </p>
            <div className="actions">
              <button type="button" className="button light" onClick={() => confirm(undefined)}>
                {t('Keep editing', 'Weiter bearbeiten')}
              </button>
              <button
                type="button"
                className="button dangerButton"
                onClick={() => {
                  confirm(undefined);
                  pending();
                }}
              >
                {t('Discard changes', 'Änderungen verwerfen')}
              </button>
            </div>
          </Modal>
        )}
        <fieldset disabled={!!busy}>
          <nav className="designSteps" aria-label={t('Design steps', 'Entwurfsschritte')}>
            {route.map((step, i) => (
              <button
                type="button"
                key={step}
                disabled={(step === 'fields' && !group) || (rejected && step !== 'guides')}
                aria-current={view === step ? 'step' : undefined}
                onClick={() => (step === 'review' ? review() : move(step))}
              >
                <span>{i + 1}</span>
                {labels[step]}
              </button>
            ))}
          </nav>
          <h3 ref={stepHeading} tabIndex={-1} className="designStepTitle">
            {labels[view]}
          </h3>
          {view === 'guides' && (
            <>
              <div className="designIdentity">
                <label className="field">
                  <span>{t('Request name', 'Name der Anfrage')}</span>
                  <input
                    disabled={rejected}
                    value={buyer.name}
                    placeholder={t('e.g. Process pumps', 'z. B. Prozesspumpen')}
                    onChange={(e) => change({ name: e.target.value })}
                  />
                </label>
                <label className="field">
                  <span>{t('Revision', 'Version')}</span>
                  <input
                    disabled={rejected}
                    value={buyer.version}
                    onChange={(e) => change({ version: e.target.value })}
                  />
                </label>
                <label className="field">
                  <span>{t('Start from', 'Ausgangsbasis')}</span>
                  <select
                    value={source}
                    onChange={(e) => {
                      const choice = e.target.value;
                      guard(() =>
                        openCopy(choice === '' ? undefined : options[Number(choice)], choice)
                      );
                    }}
                  >
                    <option value="">{t('Blank request', 'Leere Anfrage')}</option>
                    {source === 'current' && (
                      <option value="current" disabled>
                        {t('Current request', 'Aktuelle Anfrage')}
                      </option>
                    )}
                    {source === 'file' && (
                      <option value="file" disabled>
                        {t('Imported request', 'Importierte Anfrage')}
                      </option>
                    )}
                    {options.map((p, i) => (
                      <option key={i} value={i}>
                        {p.name} · v{p.version}
                        {p.schemaVersion === 1 ? ' (v1)' : ''}
                      </option>
                    ))}
                  </select>
                </label>
                <FilePicker
                  accept=".json,.request-draft,application/json"
                  label={t('Import JSON', 'JSON importieren')}
                  onFiles={(files) => load(files[0])}
                />
              </div>
              {base && (
                <div className="designBase">
                  <span>
                    {base.schemaVersion === 1
                      ? t(
                          'Copied the original v1 terms into a separate v2 request.',
                          'Die v1-Vorgaben wurden in eine eigene v2-Anfrage kopiert.'
                        )
                      : t('Based on', 'Ausgangsbasis')}{' '}
                    <b>
                      {base.name} · v{base.version}
                    </b>
                  </span>
                  {base.schemaVersion === 2 && (
                    <button
                      type="button"
                      className="textButton"
                      onClick={() => change({ version: nextRevision(base, originals) })}
                    >
                      {t('Suggest next revision', 'Nächste Version vorschlagen')}
                    </button>
                  )}
                </div>
              )}
              {rejected ? (
                <button
                  type="button"
                  className="button light"
                  onClick={() => {
                    reject(false);
                    setError('');
                  }}
                >
                  {t('Return to previous request', 'Zur bisherigen Anfrage zurückkehren')}
                </button>
              ) : (
                <DesignerGuides buyer={buyer} catalogue={catalogue} change={change} edit={edit} />
              )}
            </>
          )}
          {view === 'fields' && group && (
            <DesignerFields
              count={counts}
              buyer={buyer}
              group={group}
              catalogue={catalogue}
              change={change}
              choose={(code) => select({ code })}
              initialField={selection?.code === group.guide ? selection?.field : undefined}
            />
          )}
          {view === 'delivery' && (
            <div className="designColumns">
              <section className="designPane">
                <h3>{t('Delivery conditions', 'Lieferbedingungen')}</h3>
                <PackageControls
                  buyer={buyer}
                  patch={change}
                  langs={langs}
                  setLangs={(value) => {
                    setLangs(value);
                    change({
                      languages: value.split(/[,\s]+/).filter(Boolean),
                    });
                  }}
                />
                <Feedback message={packageProblem(buyer, t)} />
              </section>
              <aside className="designPane designExplanation">
                <Icon name="shield" size={27} />
                <h3>{t('What the supplier must meet', 'Was der Lieferant erfüllen muss')}</h3>
                <p>
                  {t(
                    'Each selected guide and its template checks apply. Required rules block a delivery. Recommendations remain visible as advice.',
                    'Alle gewählten Vorlagen und deren Prüfungen gelten. Pflichtregeln blockieren die Lieferung. Empfehlungen erscheinen als Hinweise.'
                  )}
                </p>
                <p>
                  {t(
                    'The product name languages, serial number, product link, logo and marking options require exactly one Digital Nameplate 4.0.',
                    'Sprachen für Produktnamen, Seriennummer, Produktlink, Logo und Kennzeichnung verlangen genau ein digitales Typenschild 4.0.'
                  )}
                </p>
                <p>
                  {t(
                    'Use AASX to include attachments or require a second reading with BaSyx. The checks apply to the exported product.',
                    'AASX für eingebettete Dateien oder eine zweite Prüfung mit BaSyx verwenden. Geprüft wird das exportierte Produkt.'
                  )}
                </p>
              </aside>
            </div>
          )}
          {view === 'review' && (
            <>
              {base && <TermChanges source={base} current={buyer} />}
              <BuyerSummary
                buyer={buyer}
                catalogue={catalogue}
                digest={checked?.digest}
                edit={edit}
              />
              {issued && !problem && (
                <Feedback
                  kind="ok"
                  message={t(
                    'Request checked. Keep the original file for incoming inspection. Product checks run separately.',
                    'Anfrage geprüft. Originaldatei für die Wareneingangsprüfung aufbewahren. Die Produktprüfung erfolgt separat.'
                  )}
                />
              )}
              {problem && <Feedback message={problem} />}
              {invalid && badField && (
                <button className="textButton" onClick={() => edit(invalid.guide, badField)}>
                  {t('Edit field', 'Feld bearbeiten')} · {badField}
                </button>
              )}
            </>
          )}
        </fieldset>
        {busy && (
          <div className="designProgress" role="status">
            {t('Working…', 'In Bearbeitung…')}
            {(busy === 'import' || busy === 'validate') && (
              <button type="button" className="textButton" onClick={cancelRead}>
                {t('Cancel', 'Abbrechen')}
              </button>
            )}
          </div>
        )}
        <Feedback message={error} />
        {recovery && issued && !problem && view === 'review' && (
          <button type="button" className="button light" disabled={!!busy} onClick={recover}>
            {t('Save recovery copy', 'Sicherungskopie speichern')}
          </button>
        )}
        <Feedback message={feedback} kind="ok" />
        <div className="designFoot">
          <div className="designStats">
            <strong>
              {buyer.guides.length}{' '}
              {buyer.guides.length === 1 ? t('guide', 'Vorlage') : t('guides', 'Vorlagen')} ·{' '}
              {counts} {counts === 1 ? t('rule', 'Regel') : t('rules', 'Regeln')}
            </strong>
            <small>
              {sizeText}
              {isStored
                ? ' · ' + t('Saved', 'Gespeichert')
                : dirty
                  ? ' · ' + t('Unsaved', 'Ungespeichert')
                  : ''}
            </small>
          </div>
          {previous && (
            <button className="button light" disabled={!!busy} onClick={() => move(previous)}>
              {t('Back', 'Zurück')}
            </button>
          )}
          {next ? (
            <button
              className="button primary"
              disabled={!!busy || rejected || (!group && next === 'fields')}
              onClick={() => (next === 'review' ? review() : move(next))}
            >
              {next === 'review' ? t('Check request', 'Anfrage prüfen') : labels[next]}
              <Icon name="arrow" size={16} />
            </button>
          ) : issued && !problem ? (
            <>
              <button className="button light" disabled={!!busy} onClick={revision}>
                {t('New revision', 'Neue Version')}
              </button>
              <button
                className="button light"
                disabled={!!busy || isStored}
                onClick={() => persist('save')}
              >
                {isStored
                  ? t('Saved locally', 'Lokal gespeichert')
                  : t('Save locally', 'Lokal speichern')}
              </button>
              {can('author') && (
                <button className="button light" disabled={!!busy} onClick={() => persist('start')}>
                  {t('Start product', 'Produkt anlegen')}
                </button>
              )}
              <button className="button teal" disabled={!!busy} onClick={() => persist('download')}>
                <Icon name="download" />
                {t('Download request', 'Anfrage herunterladen')}
              </button>
            </>
          ) : (
            <button
              className="button primary"
              disabled={!!busy}
              onClick={() =>
                problem ? move(packageProblem(buyer, t) ? 'delivery' : 'guides') : review()
              }
            >
              {problem
                ? t('Edit request', 'Anfrage bearbeiten')
                : t('Check again', 'Erneut prüfen')}
            </button>
          )}
        </div>
      </div>
    </Modal>
  );
}
