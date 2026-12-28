/**
 * ReferenceField component for rendering ReferenceElement elements.
 *
 * Allows users to enter reference identifiers (IRIs, IRDIs, etc.).
 */

import React from 'react';
import { useFormContext, Controller } from 'react-hook-form';
import type { UIElementSchema } from '../../types/ui-schema';
import DescriptionText from './DescriptionText';
import { useFormOptions } from './FormOptionsContext';
import SemanticField from '../semantic/SemanticField';

interface ReferenceFieldProps {
  /** Form path for the reference value */
  path: string;
  /** Element schema */
  schema: UIElementSchema;
  /** Display label */
  label: string;
  /** Whether the field is required */
  required: boolean;
  /** Show semantic lookup controls */
  showSemantic?: boolean;
}

/**
 * Validates reference format (IRI or IRDI).
 */
function isValidReference(value: string): boolean {
  if (!value) return true; // Empty is valid (handled by required)

  // URI/IRI pattern aligned with backend validation, including urn:...
  const uriPattern = /^[a-zA-Z][a-zA-Z0-9+.-]*:\S+$/;

  // IRDI pattern (e.g., 0173-1#01-AFZ615#001)
  const irdiPattern = /^\d{4}-\d#\d{2}-[A-Z]{3}\d{3}#\d{3}$/;

  return uriPattern.test(value) || irdiPattern.test(value);
}

/**
 * Renders an input field for reference identifiers.
 */
export const ReferenceField: React.FC<ReferenceFieldProps> = ({
  path,
  schema,
  label,
  required,
  showSemantic = true,
}) => {
  const { control } = useFormContext();
  const { showSemantic: semanticEnabled } = useFormOptions();
  const basePath = path.replace(/\.value$/, '');

  const key = path.endsWith('.first') ? 'first' : path.endsWith('.second') ? 'second' : 'value';
  const target = schema.referenceTargets?.[key];
  const kind = target?.kind;
  const help = kind === 'list-index'
    ? 'Enter a list position in digits. The first item is 0.'
    : kind === 'id-short'
      ? 'Enter the idShort of the target within this model path.'
      : kind === 'fragment'
        ? 'Enter the fragment within the referenced file.'
        : 'Enter a URI/IRI or IRDI to reference another element.';

  return (
    <div className="aas-field aas-field-reference">
      <label className="aas-label" htmlFor={path}>
        <span className="aas-label-text">{label}</span>
        {required && <span className="aas-required">*</span>}
        {schema.idShort && schema.idShort !== label && (
          <code className="aas-id-short">{schema.idShort}</code>
        )}
      </label>

      {showSemantic && semanticEnabled && (
        <SemanticField name={`${basePath}.semanticId`} given={schema.semanticId} elementType={schema.modelType} valueType={schema.valueType} />
      )}

      <DescriptionText description={schema.description} schema={schema} path={path} />

      <Controller
        name={path}
        control={control}
        defaultValue={schema[key] ?? ''}
        rules={{
          required: required ? `${label} is required` : false,
          validate: (value) => {
            if (!value) return true;
            if (kind === 'list-index') return /^[0-9]+$/.test(value) || help;
            if (kind === 'id-short') {
              return (/^[a-zA-Z][a-zA-Z0-9_-]{0,127}$/.test(value) && !value.endsWith('-')) || help;
            }
            if (kind === 'fragment') return value.trim() === value || help;
            if (!isValidReference(value)) {
              return 'Please enter a valid URI/IRI or IRDI';
            }
            return true;
          },
        }}
        render={({ field, fieldState }) => (
          <>
            <input
              {...field}
              id={path}
              type="text"
              inputMode={kind === 'list-index' ? 'numeric' : 'text'}
              aria-describedby={`${path}-reference-help`}
              placeholder={kind === 'list-index' ? '0' : kind ? undefined : 'https://example.com/asset'}
              className={`aas-input ${fieldState.error ? 'aas-input-error' : ''}`}
            />
            {fieldState.error && (
              <span className="aas-error-message">
                {fieldState.error.message}
              </span>
            )}
          </>
        )}
      />

      <p className="aas-help-text" id={`${path}-reference-help`}>
        {help}
        {target && <><br /><span style={{ overflowWrap: 'anywhere' }}>{target.prefix.join(' → ')}</span></>}
      </p>

    </div>
  );
};

export default ReferenceField;
