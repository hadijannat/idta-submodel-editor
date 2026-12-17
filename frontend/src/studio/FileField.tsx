import { useEffect, useId, useRef, useState } from 'react';
import { attachment } from './api';
import { bytes, size } from './fileData';
import { download } from './downloads';
import { useText } from './locale';
import { partPath, textOf } from './model';
import { ExternalLink } from './ExternalLink';
import { validProjectMedia } from './plant';
import type { Draft, Element, FilePart, GuideField } from './types';
import { Control, Drop, Feedback, FilePicker, Icon } from './ui';

interface FileProps {
  id?: string;
  el: Element;
  draft: Draft;
  title: string;
  field?: GuideField;
  onChange: (part?: FilePart, external?: { value: string; media: string }) => boolean;
  message?: string;
}

export function FileField(props: FileProps) {
  const { draft, el, field } = props;
  const value = textOf(el);
  const attached = draft.files.find((f) => f.path === partPath(value));
  // A draft revision also changes on unrelated edits. Reset pending links and
  // uploads only when the file itself changes, including a same-name replacement.
  const key = JSON.stringify([
    draft.id,
    el.idShort,
    value,
    el.contentType,
    attached?.sha256,
    field?.plantFile,
    field?.requiredMedia,
  ]);
  return <FileControl key={key} {...props} attached={attached} value={value} />;
}

function FileControl({
  id,
  el,
  field,
  title,
  onChange,
  message: warning,
  attached,
  value,
}: FileProps & { attached?: FilePart; value: string }) {
  const t = useText();
  const calendar = field?.requiredMedia === 'text/calendar';
  const plant = !!field?.plantFile;
  const kind = plant ? 'plant' : calendar ? 'calendar' : 'document';
  const message =
    warning ??
    (plant && value.trim() && !validProjectMedia(el.contentType)
      ? t(
          'Check the declared media type of this AutomationML project.',
          'Angegebenen Medientyp dieses AutomationML-Projekts prüfen.'
        )
      : undefined);
  const [editing, setEditing] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const feedbackId = useId();
  const warningId = message ? feedbackId + '-media' : undefined;
  const errorId = error ? feedbackId + '-error' : undefined;
  const selection = useRef(0);
  useEffect(
    () => () => {
      selection.current++;
    },
    []
  );
  async function select(files: File[]) {
    if (loading) return;
    const version = ++selection.current;
    setLoading(true);
    setError('');
    try {
      const item = await attachment(files[0]);
      if (selection.current !== version) return;
      if (calendar !== (item.media === 'text/calendar') || plant !== /\.aml$/i.test(item.path)) {
        setError(
          calendar
            ? t('Select an iCalendar file (.ics).', 'Eine iCalendar-Datei (.ics) auswählen.')
            : plant
              ? t(
                  'Choose an AutomationML file (.aml).',
                  'Eine AutomationML-Datei (.aml) auswählen.'
                )
              : t(
                  'Select a PNG, JPEG, static SVG or PDF.',
                  'PNG, JPEG, statisches SVG oder PDF auswählen.'
                )
        );
        return;
      }
      if (!onChange(item)) {
        setError(
          t(
            'The draft did not accept this file. Check the current product and try again.',
            'Die Datei konnte nicht übernommen werden. Produkt prüfen und erneut versuchen.'
          )
        );
        return;
      }
      setEditing(false);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }
  return (
    <div className="field" data-key={el.idShort}>
      <span className="fieldHead">
        <strong>{title}</strong>
      </span>
      <Drop onFiles={(files) => void select(files)}>
        <div className="attachment">
          <span className="fileTile">
            {attached &&
            ['image/png', 'image/jpeg', 'image/svg+xml'].includes(attached.media) &&
            /\.(png|jpe?g|svg)$/i.test(attached.path) ? (
              <img src={'data:' + attached.media + ';base64,' + attached.data} alt="" />
            ) : (
              <Icon name={value && !attached ? 'link' : 'image'} size={22} />
            )}
          </span>
          <div className="flex">
            <strong>
              {attached
                ? attached.path.split('/').pop()
                : value ||
                  (calendar
                    ? t('Drop an iCalendar file here', 'iCalendar-Datei hier ablegen')
                    : plant
                      ? t('Drop an AutomationML project here', 'AutomationML-Projekt hier ablegen')
                      : t('Drop a file here', 'Datei hier ablegen'))}
            </strong>
            <small>
              {attached
                ? attached.media + ' · ' + size(attached.size)
                : value.startsWith('/')
                  ? t('Missing from package', 'Fehlt im Paket')
                  : value
                    ? t('External link · not fetched', 'Externer Link · nicht geladen')
                    : calendar
                      ? 'iCalendar 2.0 · .ics · 8 MiB'
                      : plant
                        ? 'CAEX 2.15 / 3.0 · .aml · 8 MiB'
                        : t(
                            'PNG, JPEG, static SVG or PDF · 8 MiB',
                            'PNG, JPEG, statisches SVG oder PDF · 8 MiB'
                          )}
            </small>
          </div>
          <div className="row gap-xs">
            <FilePicker
              id={id}
              errorId={[warningId, errorId].filter(Boolean).join(' ') || undefined}
              accept={calendar ? '.ics' : plant ? '.aml' : '.jpg,.jpeg,.svg,.png,.pdf'}
              label={
                loading
                  ? t('Checking…', 'Prüfen…')
                  : value
                    ? t('Replace', 'Ersetzen')
                    : t('Choose file', 'Datei wählen')
              }
              disabled={loading}
              onFiles={(files) => void select(files)}
            />
            {attached && (
              <Control
                icon="download"
                title={t('Download ', 'Herunterladen ') + title}
                onClick={() => download(attached.path.split('/').pop()!, bytes(attached.data))}
              />
            )}
            {value && (
              <Control
                icon="close"
                title={t('Remove ', 'Entfernen ') + title}
                disabled={loading}
                onClick={() => {
                  if (!onChange()) return;
                  setError('');
                  setEditing(false);
                }}
              />
            )}
          </div>
        </div>
      </Drop>
      {message && (
        <small id={warningId} className="errorText" role="alert">
          {message}
        </small>
      )}
      {!editing ? (
        <button
          className="textButton small"
          aria-describedby={warningId}
          disabled={loading}
          onClick={() => {
            setEditing(true);
            setError('');
          }}
        >
          <Icon name="link" size={14} />
          {value && !attached
            ? t('Edit link', 'Link bearbeiten')
            : t('Use an external link', 'Externen Link verwenden')}
        </button>
      ) : (
        <ExternalLink
          initialUrl={attached ? '' : value}
          initialMedia={attached ? '' : el.contentType || ''}
          kind={kind}
          warningId={warningId}
          disabled={loading}
          close={() => setEditing(false)}
          apply={(value, media) => {
            if (!onChange(undefined, { value, media })) return false;
            setError('');
            return true;
          }}
        />
      )}
      <Feedback id={errorId} message={error} />
    </div>
  );
}
