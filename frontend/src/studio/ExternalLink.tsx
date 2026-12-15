import { useId, useState } from 'react';
import { useText } from './locale';
import { validProjectMedia } from './plant';
import { Feedback } from './ui';

// Check the authority as written before URL parsing can turn e.g. http:///file
// into a different address. Keep the supplier's exact string and never fetch it.
function isWebAddress(value: string) {
  const authority = /^https?:\/\/([^/?#]+)/i.exec(value)?.[1];
  if (!authority || authority.includes('@') || authority.endsWith(':') || /[\s\\\x7f]/.test(value))
    return false;
  for (const char of value) if (char.charCodeAt(0) < 32) return false;
  try {
    const url = new URL(value);
    return !!url.hostname && url.port !== '0';
  } catch {
    return false;
  }
}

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
  const [error, setProblem] = useState<{ text: string; control: ControlName | 'save' }>();
  const errorId = useId();
  function description(control: ControlName) {
    return (
      [warningId, error?.control === control && errorId].filter(Boolean).join(' ') || undefined
    );
  }
  // A warning describes the stored file. Only mark an input invalid when
  // its current value is at fault, even if a draft write has been refused.
  const mediaConflict = plant && !!warningId && !validProjectMedia(media);

  function save() {
    if (!isWebAddress(url)) {
      setProblem({
        text: t(
          'Use an absolute web link with an HTTP or HTTPS host and no login details.',
          'Vollständigen HTTP- oder HTTPS-Link mit Hostnamen und ohne Anmeldedaten angeben.'
        ),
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
        control: 'save',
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
          aria-invalid={error?.control === 'url'}
          aria-describedby={description('url')}
          value={url}
          placeholder="https://"
          onChange={(e) => {
            if (error?.control !== 'media') setProblem(undefined);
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
          aria-invalid={mediaConflict || error?.control === 'media'}
          aria-describedby={description('media')}
          placeholder={calendar ? 'text/calendar' : plant ? 'application/xml' : 'image/png'}
          onChange={(e) => {
            if (error?.control !== 'url') setProblem(undefined);
            setMedia(e.target.value);
          }}
        />
      </label>
      <div className="row">
        <button type="button" className="button light" onClick={close}>
          {t('Cancel', 'Abbrechen')}
        </button>
        <button
          type="button"
          className="button teal"
          disabled={disabled}
          onClick={save}
          aria-describedby={error?.control === 'save' ? errorId : undefined}
        >
          {t('Apply link', 'Link übernehmen')}
        </button>
      </div>
      <Feedback id={errorId} message={error?.text ?? ''} />
    </div>
  );
}
