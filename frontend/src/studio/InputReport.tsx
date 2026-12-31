import { useState } from 'react';
import { size } from './fileData';
import { matchesReceipt } from './backup';
import { formats } from './language';
import { useText } from './locale';
import { MaterialIdentifiers } from './MaterialIdentifiers';
import { OmittedFindings } from './Problems';
import type { Draft, SourceCheck } from './types';
import { Feedback, FilePicker, Icon } from './ui';

export function InputReport({
  candidate,
  source: original,
  onChoose,
}: {
  candidate: Draft;
  source: SourceCheck;
  onChoose: () => void;
}) {
  const t = useText();
  const shells = candidate.environment.assetAdministrationShells?.length ?? 0;
  const subs = candidate.environment.submodels?.length ?? 0;
  const errors = original.issues.filter((p) => p.severity === 'error').length;
  return (
    <>
      <div className="row spread wrap">
        <span className="badge neutral">
          {formats[original.format]} · {size(original.size)}
        </span>
        <button className="textButton" onClick={onChoose}>
          {t('Choose another file', 'Andere Datei wählen')}
        </button>
      </div>
      <div className="stats">
        {[
          [shells, shells === 1 ? 'Shell' : 'Shells'],
          [subs, subs === 1 ? t('Submodel', 'Teilmodell') : t('Submodels', 'Teilmodelle')],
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
          {t('Delivery findings', 'Lieferhinweise')} · {errors} {t('to fix', 'offen')} ·{' '}
          {original.issues.length - errors}{' '}
          {original.issues.length - errors === 1
            ? t('warning', 'Warnung')
            : t('warnings', 'Warnungen')}
        </small>
      </div>
      <OmittedFindings count={original.omittedIssues} />
      {!!original.legacyIec61360 && (
        <small>
          {t('Older IEC 61360 references retained', 'Ältere IEC-61360-Verweise beibehalten')} ·{' '}
          {original.legacyIec61360}.{' '}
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
    </>
  );
}

export function CompareReceipt({ source }: { source: SourceCheck }) {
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
