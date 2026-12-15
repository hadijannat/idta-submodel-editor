import { useContext } from 'react';
import { Input, FieldInfo } from './GuideInput';
import { caption, type Slot } from './guideTree';
import { Language, useText } from './locale';
import { isGroup } from './model';
import type { Draft, Element } from './types';
import { Control, Feedback, Icon } from './ui';

interface RowProps {
  draft: Draft;
  slot: Slot;
  entered: (count: number) => string;
  update: (fn: (item: Element, draft: Draft) => void) => boolean;
  enter: () => void;
  open: (target: Slot) => void;
  repeat: () => void;
  remove: () => void;
}

export default function GuideRow({
  draft,
  slot,
  entered,
  update,
  enter,
  open,
  repeat,
  remove,
}: RowProps) {
  const locale = useContext(Language);
  const t = useText();
  const name = caption(slot, locale);
  const group = isGroup(slot.field.element);
  const id = 'guide-' + slot.key.split('/').join('-');
  const kind = slot.field.element.modelType;
  const compound = !group && kind !== 'Property';
  const required = !slot.required
    ? t('Optional', 'Optional')
    : kind === 'MultiLanguageProperty'
      ? t('Required · at least one language', 'Pflicht · mindestens eine Sprache')
      : kind === 'Range'
        ? t('Required · at least one bound', 'Pflicht · mindestens eine Grenze')
        : t('Required', 'Pflicht');
  return (
    <div
      className="guideRow"
      role={compound ? 'group' : undefined}
      aria-label={compound ? name : undefined}
      aria-describedby={compound ? id + '-requirement' : undefined}
      data-guide-key={slot.key}
      data-field={slot.field.element.idShort || slot.parent?.field.element.idShort}
    >
      {slot.item?.modelType === 'SubmodelElementList' &&
        (slot.item.orderRelevant ?? true) !== (slot.field.element.orderRelevant ?? true) && (
          <Feedback
            message={t(
              'List ordering differs from the template. Check the original file before changing the data.',
              'Die Listenreihenfolge weicht von der Vorlage ab. Vor Änderungen die Originaldatei prüfen.'
            )}
          />
        )}
      {slot.protocolIssue && (
        <Feedback
          message={t(
            'Check the type and protocol identifier of this interface.',
            'Typ und Protokollkennung der Schnittstelle prüfen.'
          )}
        />
      )}
      {slot.alternative && slot.item && (
        <Feedback
          message={
            t(
              'Keep only one alternative. Also present · ',
              'Nur eine Alternative behalten. Auch vorhanden · '
            ) + caption(slot.alternative, locale)
          }
        />
      )}
      {slot.alternative && !slot.item ? (
        <div className="stack gap-sm">
          <strong>{name}</strong>
          <small>
            {t(
              'Remove the selected alternative before using this field.',
              'Vor der Eingabe die gewählte Alternative entfernen.'
            )}
          </small>
          <button
            className="textButton small"
            type="button"
            onClick={() => slot.alternative && open(slot.alternative)}
          >
            {t('Go to ', 'Zu ') + caption(slot.alternative, locale)}
          </button>
        </div>
      ) : group ? (
        <button className="guideJump" type="button" onClick={enter}>
          <Icon name={slot.item ? 'layers' : 'plus'} size={18} />
          <span className="flex">
            {name}
            <small>
              {(slot.parent?.field.schemes || slot.field.protocol) &&
                slot.item?.idShort &&
                slot.item.idShort + ' · '}
              {slot.item
                ? entered(slot.filled)
                : required + t(' · Add group', ' · Gruppe hinzufügen')}
            </small>
          </span>
          {!!slot.total && (
            <span className="badge neutral">
              {slot.done} / {slot.total}
            </span>
          )}
          <Icon name="right" size={17} />
        </button>
      ) : (
        <Input title={name} id={id} slot={slot} draft={draft} update={update} />
      )}
      <div className="guideTools">
        {!group && <small id={id + '-requirement'}>{required}</small>}
        <FieldInfo field={slot.field} />
        {slot.canAdd && (
          <button className="textButton small" onClick={repeat}>
            <Icon name="plus" size={15} />
            {t('Add another', 'Weitere hinzufügen')}
          </button>
        )}
        {slot.canRemove && (
          <Control icon="delete" title={t('Remove ', 'Entfernen ') + name} onClick={remove} />
        )}
      </div>
    </div>
  );
}
