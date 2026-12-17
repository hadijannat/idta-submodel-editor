import { useEffect, useRef, useState } from 'react';
import { bytes } from './fileData';
import { upload } from './api';
import { useText } from './locale';
import { linkPlant, plantLinks, type Project } from './plant';
import type { FilePart, Mutate, Submodel } from './types';
import { Feedback, Icon } from './ui';

export default function PlantLinks({
  file,
  sm,
  index,
  mutate,
}: {
  file: FilePart;
  sm: Submodel;
  index: number;
  mutate: Mutate;
}) {
  const t = useText();
  const [project, setProject] = useState<Project>();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [element, setElement] = useState('');
  const [ownerId, setOwner] = useState('');
  const [linked, setLinked] = useState(0);
  const request = useRef<AbortController | null>(null);
  useEffect(() => () => request.current?.abort(), []);
  async function inspect() {
    const controller = new AbortController();
    request.current = controller;
    setLoading(true);
    setError('');
    try {
      const result = await upload(
        new File([bytes(file.data)], 'project.aml'),
        'plant',
        undefined,
        controller.signal
      );
      if (controller.signal.aborted) return;
      if (!result.elements.some((e) => e.attributes.length)) {
        setError(
          t(
            'No matching direct attributes found. Enter the references manually.',
            'Keine passenden direkten Attribute gefunden. Verweise manuell eintragen.'
          )
        );
        return;
      }
      setProject(result);
    } catch (e) {
      if (!controller.signal.aborted) setError((e as Error).message);
    } finally {
      request.current = null;
      if (!controller.signal.aborted) setLoading(false);
    }
  }
  const owner = project?.elements.find((e) => e.id === ownerId);
  const change =
    owner && project && element ? plantLinks(sm, element, owner, project.version) : undefined;
  return (
    <section
      className="plantLinks stack gap-sm"
      aria-label={t('AutomationML linking', 'AutomationML-Verknüpfung')}
    >
      <strong>{t('Link the AutomationML project', 'AutomationML-Projekt verknüpfen')}</strong>
      <small>
        {t(
          'Use IDs from the attached file. The project owns the linked attributes. Enter the property values separately.',
          'IDs aus dem Anhang verwenden. Das Projekt ist die Quelle der verknüpften Attribute. Eigenschaftswerte separat eingeben.'
        )}
      </small>
      {!project ? (
        <button className="button light" type="button" disabled={loading} onClick={inspect}>
          <Icon name="search" size={15} />
          {loading
            ? t('Checking…', 'Prüfen…')
            : t('Find IDs in this file', 'IDs in dieser Datei suchen')}
        </button>
      ) : (
        <>
          <small>
            AutomationML {project.version} · CAEX {project.version === '1' ? '2.15' : '3.0'}
          </small>
          <label className="field">
            {t('Asset element', 'Asset-Element')}
            <select
              value={element}
              onChange={(e) => {
                setElement(e.target.value);
                setLinked(0);
              }}
            >
              <option value="">{t('Select an element', 'Element auswählen')}</option>
              {project.elements.map((e) => (
                <option key={e.id} value={e.id}>
                  {[e.label, e.id].filter(Boolean).join(' · ')}
                </option>
              ))}
            </select>
          </label>
          {element && <small className="mono">{element}</small>}
          <label className="field">
            {t('Attribute owner', 'Attributinhaber')}
            <select
              value={ownerId}
              onChange={(e) => {
                setOwner(e.target.value);
                setLinked(0);
              }}
            >
              <option value="">{t('Select an owner', 'Inhaber auswählen')}</option>
              {project.elements
                .filter((e) => e.attributes.length)
                .map((e) => (
                  <option key={e.id} value={e.id}>
                    {[e.label, e.id].filter(Boolean).join(' · ')}
                  </option>
                ))}
            </select>
          </label>
          {ownerId && <small className="mono">{ownerId}</small>}
          {element &&
            owner &&
            (!change ? (
              <Feedback
                message={t(
                  'Check the existing element reference and version. They must match your selection.',
                  'Vorhandenen Elementverweis und Version prüfen. Sie müssen zur Auswahl passen.'
                )}
              />
            ) : change.matches.length ? (
              <>
                <small>
                  {t(
                    'Only empty links with matching names will be filled. Existing links stay in place.',
                    'Nur leere Verweise mit gleichem Namen werden ergänzt. Bestehende Verweise bleiben erhalten.'
                  )}
                </small>
                <small>{change.matches.map((m) => m.name).join(' · ')}</small>
                <button
                  type="button"
                  className="button teal"
                  onClick={() => {
                    if (
                      mutate(
                        (d) => {
                          const next = d.environment.submodels?.[index];
                          if (!next || next.id !== sm.id)
                            throw new Error('Check the current submodel.');
                          linkPlant(next, element, owner, project.version);
                        },
                        t('Linked AutomationML attributes', 'AutomationML-Attribute verknüpft')
                      )
                    )
                      setLinked(change.matches.length);
                  }}
                >
                  {t('Link attributes', 'Attribute verknüpfen')} · {change.matches.length}
                </button>
              </>
            ) : (
              <small role="status">
                {linked
                  ? t('Linked attributes', 'Verknüpfte Attribute') + ' · ' + linked
                  : t(
                      'No empty links match this owner.',
                      'Keine leeren Verweise passen zu diesem Inhaber.'
                    )}
              </small>
            ))}
        </>
      )}
      {error && <Feedback message={error} />}
    </section>
  );
}
