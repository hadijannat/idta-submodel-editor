// SPDX-License-Identifier: MPL-2.0
import { useText } from './locale';
import { changeId, makeShell, shellOf, subRef, titleFor, uuid } from './model';
import { Icon } from './ui';
import type { Catalogue, Draft, Mutate } from './types';

interface Props {
  draft: Draft;
  catalogue: Catalogue;
  mutate: Mutate;
  /** The first problem for each field, keyed as the checks report it. */
  problems: ReadonlyMap<string, { message: string }>;
}

function IdField({
  name,
  title,
  value,
  part,
  mutate,
  problem,
}: {
  name: string;
  title: string;
  value: string | undefined;
  part: number | 'asset' | 'shell';
  mutate: Mutate;
  problem?: { message: string };
}) {
  const t = useText();
  return (
    <div className={'field' + (problem ? ' invalid' : '')}>
      <div className="fieldHead">
        <label htmlFor={'studio-' + name}>{title}</label>
        <span className="spacer" />
        <button
          className="textButton small"
          onClick={() =>
            mutate((next) => changeId(next, part, uuid()), t('Generated ', 'Erstellt ') + title)
          }
        >
          <Icon name="refresh" size={14} />
          {t('New ID', 'Neue ID')}
        </button>
      </div>
      <input
        id={'studio-' + name}
        className="mono"
        value={value ?? ''}
        onChange={(e) =>
          mutate((next) => changeId(next, part, e.target.value), t('Edited ', 'Geändert ') + title)
        }
      />
      {problem && <small className="errorText">{problem.message}</small>}
    </div>
  );
}

/** The draft label, the kind of asset and every identifier of one product. */
export function IdentitySection({ draft: d, catalogue, mutate, problems }: Props) {
  const t = useText();
  const shell = shellOf(d);
  return (
    <>
      <div>
        <h2>{t('Product identity', 'Produktidentität')}</h2>
        <p className="intro">
          {t(
            'Keep these IDs when updating a unit. Duplicate the product to create a different unit.',
            'Bei Änderungen IDs beibehalten. Für eine andere Einheit das Produkt duplizieren.'
          )}
        </p>
      </div>
      <label className="field">
        <span>{t('Draft label', 'Entwurfsname')}</span>
        <input
          maxLength={100}
          value={d.label}
          onChange={(e) =>
            mutate(
              (next) => {
                next.label = e.target.value;
              },
              t('Renamed draft', 'Entwurf umbenannt')
            )
          }
        />
      </label>
      {shell ? (
        <>
          <label className="field">
            <span>{t('Kind of asset', 'Art des Assets')}</span>
            <select
              id="studio-kind"
              value={shell.assetInformation.assetKind}
              onChange={(e) =>
                mutate(
                  (next) => {
                    shellOf(next)!.assetInformation.assetKind = e.target.value;
                  },
                  t('Changed asset kind', 'Asset-Art geändert')
                )
              }
            >
              <option value="Instance">{t('Individual unit', 'Einzelprodukt')} · Instance</option>
              <option value="Type">{t('Product type', 'Produkttyp')} · Type</option>
              {!['Instance', 'Type'].includes(shell.assetInformation.assetKind) && (
                <option>{shell.assetInformation.assetKind}</option>
              )}
            </select>
          </label>
          <IdField
            name="shell"
            title={t('Shell ID', 'Shell-ID')}
            value={shell.id}
            part="shell"
            mutate={mutate}
            problem={problems.get('shell')}
          />
          <IdField
            name="asset"
            title={t('Global asset ID', 'Globale Asset-ID')}
            value={shell.assetInformation.globalAssetId}
            part="asset"
            mutate={mutate}
            problem={problems.get('asset')}
          />
        </>
      ) : (
        <button
          className="button light"
          onClick={() =>
            mutate(
              (next) => {
                next.environment.assetAdministrationShells = [
                  makeShell(next.environment.submodels ?? []),
                ];
              },
              t('Created a shell', 'Shell erstellt')
            )
          }
        >
          <Icon name="plus" />
          {t('Create product shell', 'Produktshell erstellen')}
        </button>
      )}
      {(d.environment.submodels ?? []).map((item, i) => {
        const name = 'submodels[' + i + '].id';
        return (
          <IdField
            key={name}
            name={name}
            title={titleFor(catalogue, item) + ' ID'}
            value={item.id}
            part={i}
            mutate={mutate}
            problem={problems.get(name)}
          />
        );
      })}
      {shell && (
        <button
          className="textButton"
          onClick={() =>
            mutate(
              (next) => {
                shellOf(next)!.submodels = next.environment.submodels?.map((item) =>
                  subRef(item.id)
                );
              },
              t('Rebuilt shell links', 'Shell-Verknüpfungen erneuert')
            )
          }
        >
          <Icon name="link" size={15} />
          {t('Relink shell to these submodels', 'Shell mit diesen Teilmodellen verknüpfen')}
        </button>
      )}
    </>
  );
}
