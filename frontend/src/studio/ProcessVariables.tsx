import { useContext, useEffect, useRef, useState } from 'react';
import { addVariable, variableIssue, variableKey } from './guided';
import { label } from './language';
import { matches, searchText } from './libraryIndex';
import { Language, useText } from './locale';
import { children, lookup } from './model';
import type { Element, Mutate, Submodel } from './types';
import { Icon } from './ui';

export default function ProcessVariables({
  model,
  spec,
  index,
  mutate,
  clearFilter,
}: {
  model: Submodel;
  spec: Submodel;
  index: number;
  mutate: Mutate;
  clearFilter: () => void;
}) {
  const t = useText();
  const locale = useContext(Language);
  const [query, setQuery] = useState('');
  const [kind, setKind] = useState('all');
  const picker = useRef<HTMLDetailsElement>(null);
  const pending = useRef('');
  const variables = children(spec);
  const available = variables.filter((group) => !lookup(model, group.idShort!));
  const selected = variables.length - available.length;
  const complete = variables.filter((group) => {
    const actual = lookup(model, group.idShort!);
    return (
      actual && children(group).every((child) => !variableIssue(actual, group, child.idShort!))
    );
  }).length;
  const filtered = available.filter((group) => {
    const name = group.idShort!;
    if (kind !== 'all' && lookup(group, 'currentValue')?.valueType !== kind) return false;
    return matches(
      searchText(variableKey(group), name, label(name, 'en'), label(name, 'de')),
      query
    );
  });
  useEffect(() => {
    if (!pending.current) return;
    const element = document.getElementById(pending.current);
    pending.current = '';
    if (element) {
      if (picker.current) picker.current.open = false;
      element.focus({ preventScroll: true });
      element.scrollIntoView({ block: 'center' });
    }
  }, [model]);
  function add(group: Element) {
    const i = children(model).length;
    const j = children(group).findIndex((child) => child.idShort === 'currentValue');
    if (
      mutate(
        (next) => addVariable(next.environment.submodels![index], group),
        t('Added process variable ', 'Prozessvariable ergänzt ') + variableKey(group)
      )
    ) {
      pending.current = 'element-' + index + '-' + i + '-' + j + '-en';
      clearFilter();
      setQuery('');
      setKind('all');
    }
  }
  return (
    <section className="guidedPanel">
      <div className="guidedHeading">
        <h3>{t('Process variables', 'Prozessvariablen')}</h3>
        <span>
          {selected ? (
            <>
              {complete} / {selected} {t('complete', 'vollständig')}
            </>
          ) : (
            t('None selected', 'Keine ausgewählt')
          )}
        </span>
      </div>
      <p>
        {t(
          'Choose the variables you measure. Each needs its standard key, a current value and a comment. Use an ISO 8601 duration for time and a decimal for quantity.',
          'Wählen Sie gemessene Variablen aus. Jede benötigt ihr Kürzel, den aktuellen Wert und einen Kommentar. Zeiten als ISO-8601-Dauer und Mengen als Dezimalzahl angeben.'
        )}
      </p>
      {available.length > 0 && (
        <details ref={picker} open={selected === 0} className="variablePicker">
          <summary>
            <Icon name="plus" size={16} />
            {t('Add process variable', 'Prozessvariable hinzufügen')}{' '}
            <small>
              {available.length} {t('available', 'verfügbar')}
            </small>
          </summary>
          <div className="variableFilters">
            <label className="search">
              <Icon name="search" size={16} />
              <input
                type="search"
                aria-label={t('Find a process variable', 'Prozessvariable suchen')}
                placeholder={t('Name or key, e.g. APWT', 'Name oder Kürzel, z. B. APWT')}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </label>
            <select
              aria-label={t('Value type', 'Werttyp')}
              value={kind}
              onChange={(e) => setKind(e.target.value)}
            >
              <option value="all">{t('All types', 'Alle Typen')}</option>
              <option value="xs:duration">{t('Duration', 'Dauer')}</option>
              <option value="xs:decimal">{t('Quantity', 'Menge')}</option>
            </select>
          </div>
          <div className="variableOptions">
            {filtered.map((group) => (
              <button key={group.idShort} type="button" onClick={() => add(group)}>
                <span className="variableCode">{variableKey(group)}</span>
                <span>
                  {label(group.idShort!, locale)}
                  <small>
                    {lookup(group, 'currentValue')?.valueType === 'xs:duration'
                      ? t('Duration', 'Dauer')
                      : t('Quantity', 'Menge')}
                  </small>
                </span>
                <Icon name="plus" size={16} />
              </button>
            ))}
            {!filtered.length && (
              <p>
                {t(
                  'No available variable matches this search.',
                  'Keine verfügbare Variable gefunden.'
                )}
              </p>
            )}
          </div>
        </details>
      )}
    </section>
  );
}
