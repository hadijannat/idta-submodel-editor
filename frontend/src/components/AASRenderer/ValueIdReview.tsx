// SPDX-License-Identifier: MPL-2.0
import { useRef } from 'react';
import { useFormContext, useWatch } from 'react-hook-form';
import type { UIElementSchema } from '../../types/ui-schema';

interface Props {
  path: string;
  schema: UIElementSchema;
  value: unknown;
  label: string;
}

/** Never silently replace a reference when a user types a new value. */
export default function ValueIdReview({ path, schema, value, label }: Props) {
  const { control, setValue } = useFormContext();
  const idPath = `${path}.valueId`;
  const submitted = useWatch({ control, name: idPath });
  const semantic = useWatch({ control, name: `${path}.semanticId` });
  const current = submitted === undefined ? schema.valueId : submitted;
  const originalConcept = semantic === undefined || semantic === schema.semanticId;
  const proposed = originalConcept
    ? schema.valueIdPairs?.find(pair => pair.value === value)?.valueId
    : undefined;
  const status = useRef<HTMLParagraphElement>(null);

  if (value === schema.value && current === schema.valueId) return null;
  if (value === undefined || value === null || value === '') return null;

  function choose(id: string | null) {
    // The chosen action disappears. Return focus to the edited field.
    const field = document.getElementById(`${path}.value`);
    setValue(idPath, id, { shouldDirty: true, shouldValidate: true });
    (field ?? status.current)?.focus({ preventScroll: true });
  }

  return (
    <div role="group" aria-label={`Value ID for ${label}`} style={{ overflowWrap: 'anywhere' }}>
      <p role="status" tabIndex={-1} ref={status}>
        {!current ? (
          <>No value ID will be included for {label}.</>
        ) : current === proposed ? (
          <>Value ID for {label} <code>{current}</code></>
        ) : (
          <>Check the value ID for {label}. The saved ID <code>{current}</code> does
            not match the edited value in the original dictionary.</>
        )}
      </p>
      {!schema.readOnly && proposed && proposed !== current && (
        <button type="button" className="aas-link-button" onClick={() => choose(proposed)}>
          Use template value ID <code>{proposed}</code>
        </button>
      )}
      {!schema.readOnly && current && (
        <button type="button" className="aas-link-button" onClick={() => choose(null)}>
          Remove value ID
        </button>
      )}
    </div>
  );
}
