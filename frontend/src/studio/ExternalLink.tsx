import { useId, useState } from 'react';
import { useText } from './locale';
import { validProjectMedia } from './plant';
import { Feedback } from './ui';

export function ExternalLink({
  initialUrl,
  initialMedia,
  kind,
  warningId,
  disabled,
  close,
  apply,
}: {
  initialUrl: string;
  initialMedia: string;
  kind: 'calendar' | 'plant' | 'document';
  warningId?: string;
  disabled: boolean;
  close: () => void;
  apply: (url: string, media: string) => boolean;
}) {
  const t = useText();
  const calendar = kind === 'calendar';
  const plant = kind === 'plant';
  const [url, setUrl] = useState(initialUrl);
  const [media, setMedia] = useState(initialMedia);
  type ControlName = 'url' | 'media';
  const [error, setProblem] = useState<{ text: string; control: ControlName }>();
  const errorId = useId();
  function description(control: ControlName) {
    return (
      [warningId, error?.control === control && errorId].filter(Boolean).join(' ') || undefined
    );
  }
  const urlIssue = description('url');
  const mediaIssue = description('media');

  function save() {
    if (!/^https?:\/\/[^\s]+$/i.test(url)) {
      setProblem({
        text: t('Use an absolute web link.', 'Vollständigen Weblink angeben.'),
        control: 'url',
      });
      return;
    }
    if (calendar && media.split(';')[0].trim().toLowerCase() !== 'text/calendar') {
      setProblem({
        text: t(
          'Check the file and enter its media type. iCalendar requires text/calendar.',
          'Datei prüfen und den Medientyp eingeben. iCalendar erfordert text/calendar.'
        ),
        control: 'media',
      });
      return;
    }
    if (plant && !validProjectMedia(media)) {
      setProblem({
        text: t(
          'Check the AutomationML media type. Leave it empty if unknown.',
          'Medientyp der AutomationML-Datei prüfen. Falls unbekannt, leer lassen.'
        ),
        control: 'media',
      });
      return;
    }
    if (!apply(url, media)) {
      setProblem({
        text: t(
          'The link could not be saved. Check the current draft.',
          'Der Link konnte nicht gespeichert werden. Entwurf prüfen.'
        ),
        control: 'url',
      });
      return;
    }
    close();
  }

  return (
    <div className="soft stack gap-sm">
      <label className="field">
        <span>URL</span>
        <input
          type="url"
          aria-invalid={!!urlIssue}
          aria-describedby={urlIssue}
          value={url}
          placeholder="https://"
          onChange={(e) => {
            if (error?.control === 'url') setProblem(undefined);
            setUrl(e.target.value);
          }}
        />
      </label>
      <label className="field">
        <span>
          {calendar
            ? t('Media type', 'Medientyp')
            : t('Media type if known', 'Medientyp, falls bekannt')}
        </span>
        <input
          value={media}
          aria-invalid={!!mediaIssue}
          aria-describedby={mediaIssue}
          placeholder={calendar ? 'text/calendar' : plant ? 'application/xml' : 'image/png'}
          onChange={(e) => {
            if (error?.control === 'media') setProblem(undefined);
            setMedia(e.target.value);
          }}
        />
      </label>
      <div className="row">
        <button type="button" className="button light" onClick={close}>
          {t('Cancel', 'Abbrechen')}
        </button>
        <button type="button" className="button teal" disabled={disabled} onClick={save}>
          {t('Apply link', 'Link übernehmen')}
        </button>
      </div>
      <Feedback id={errorId} message={error?.text ?? ''} />
    </div>
  );
}
