import { useContext } from 'react';
import { quantityUnit, quantityUnits } from './guided';
import { countryName, label } from './language';
import { Language, useText } from './locale';
import { children, langValues, lookup, nameplate, partPath, shellOf, textOf } from './model';
import type { Draft, Element, Submodel } from './types';
import pump from './pump.svg';

export function GuidedPreview({
  sm,
  code,
  d,
}: {
  sm: Submodel;
  code: '02034' | '02066';
  d: Draft;
}) {
  const locale = useContext(Language);
  const t = useText();
  const read = (field?: Element) =>
    [textOf(field, locale), textOf(field), ...langValues(field).map((v) => v.text)].find((value) =>
      value.trim()
    ) ?? '';
  const measurement = (field?: Element) => {
    const value = read(field);
    if (!field || !value) return t('No value yet', 'Noch kein Wert');
    const unit = quantityUnits.find(([unit]) => unit === quantityUnit(field));
    return unit ? value + ' ' + t(unit[1], unit[2]) : value;
  };
  const materials = code === '02034';
  const group = lookup(sm, 'MaterialSystemProperties');
  const rows = materials
    ? (group ? children(group) : [])
        .map((field) => [label(field.idShort || '', locale), read(field)])
        .filter(([, value]) => value.trim())
    : children(sm)
        .filter((field) => field.modelType === 'SubmodelElementCollection')
        .map((field) => [
          read(lookup(field, 'key')) || label(field.idShort || '', locale),
          measurement(lookup(field, 'currentValue')),
        ]);
  return (
    <section className="preview guidedPreview">
      <div className="previewTop">
        <div className="overline">
          <span className="tealDot" />
          {t('Live preview', 'Vorschau')}
        </div>
        <span className="miniTag">IDTA {code}</span>
      </div>
      <h2>{d.label}</h2>
      {d.example && <span className="micro">{t('Example', 'Beispiel')}</span>}
      {rows.length ? (
        <dl>
          {rows.map(([name, value], i) => (
            <div key={i}>
              <dt>{name}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      ) : (
        <p>
          {materials
            ? t('Entered material values appear here.', 'Hier erscheinen Ihre Materialangaben.')
            : t(
                'Selected variables and readings appear here.',
                'Hier erscheinen ausgewählte Variablen und Messwerte.'
              )}
        </p>
      )}
    </section>
  );
}

export function Preview({ d }: { d: Draft }) {
  const locale = useContext(Language);
  const t = useText();
  const np = nameplate(d);
  const value = (key: string) =>
    textOf(lookup(np, key), locale) ||
    textOf(lookup(np, key)) ||
    langValues(lookup(np, key))[0]?.text;
  const title = value('TypeNameOfProduct') || d.label;
  const loc = [value('CityName'), countryName(value('CountryCode') || '', locale)]
    .filter(Boolean)
    .join(' · ');
  const logo = d.files.find(
    (p) =>
      p.path === partPath(value('CompanyLogo') || '') &&
      ['image/png', 'image/jpeg', 'image/svg+xml'].includes(p.media) &&
      /\.(png|jpe?g|svg)$/i.test(p.path)
  );
  const kind = shellOf(d)?.assetInformation.assetKind;
  return (
    <section className={'preview ' + (d.example ? 'samplePreview' : '')}>
      <div className="previewTop">
        <div className="overline">
          <span className="tealDot" />
          {t('Live preview', 'Vorschau')}
        </div>
        {d.example && <span className="micro">{t('Example', 'Beispiel')}</span>}
      </div>
      {d.example ? (
        <img className="pump" src={pump} alt={t('Example pump', 'Beispielpumpe')} />
      ) : (
        <div className="productDrawing">
          {logo ? (
            <img
              alt={t('Company logo', 'Firmenlogo')}
              src={'data:' + logo.media + ';base64,' + logo.data}
            />
          ) : (
            <svg
              viewBox="0 0 250 110"
              className="technicalDrawing"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.25"
              aria-hidden="true"
            >
              <path d="M66 41 125 9l59 32v30l-59 31-59-31z" fill="#d0e7e5" />
              <path d="m66 41 59 32 59-32-59-32z" fill="#f3fbfa" />
              <path d="M125 73v29l59-31V41Z" fill="#a8d1d1" />
              <path d="m96 25 59 32v15l-9 5V62L87 30z" fill="#8bbbbb" />
              <path d="m76 58 20 11v9L76 67z" fill="#fcffff" />
              <path
                d="m32 80 38-20M180 31l28-16M124 9v93M66 71l59-30 59 30"
                strokeDasharray="3 4"
                opacity=".55"
              />
            </svg>
          )}
        </div>
      )}
      <div className="previewBody">
        <div className="row spread">
          <h2>{title}</h2>
          {kind && <span className="miniTag">{kind}</span>}
        </div>
        <div className="mono productKey">
          {[d.label !== title ? d.label : null, value('SerialNumber')]
            .filter(Boolean)
            .join(' / ') ||
            shellOf(d)?.idShort ||
            t('Draft', 'Entwurf')}
        </div>
        {np && (
          <div className="makerLine">
            <strong>
              {value('ManufacturerName') || t('Manufacturer pending', 'Hersteller fehlt')}
            </strong>
            {loc && <small>{loc}</small>}
          </div>
        )}
      </div>
    </section>
  );
}
