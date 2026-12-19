/**
 * RangeField component for rendering Range elements.
 *
 * Provides input fields for minimum and maximum values.
 */

import React from 'react';
import { useFormContext, Controller } from 'react-hook-form';
import type { UIElementSchema } from '../../types/ui-schema';
import DescriptionText from './DescriptionText';
import { compareEnds, integerLimits, numberForForm } from '../../utils/exactNumbers';

interface RangeFieldProps {
  /** Form path for the range element */
  path: string;
  /** Element schema */
  schema: UIElementSchema;
  /** Display label */
  label: string;
  /** Whether the field is required */
  required: boolean;
}

/**
 * Renders min/max input fields for Range element.
 */
export const RangeField: React.FC<RangeFieldProps> = ({
  path,
  schema,
  label,
  required,
}) => {
  const { control, watch } = useFormContext();

  const valueType = schema.valueType || 'xs:double';
  // xs:long, xs:short and xs:byte are integer types without "int" in the name.
  const isInteger = integerLimits(valueType) !== null || valueType.includes('int');
  const step = isInteger ? '1' : 'any';
  const unit = schema.unit;

  // Watch values for validation
  const minValue = watch(`${path}.min`);
  const maxValue = watch(`${path}.max`);

  return (
    <div className="aas-field aas-field-range">
      <label className="aas-label">
        <span className="aas-label-text">{label}</span>
        {required && <span className="aas-required">*</span>}
        {schema.idShort && schema.idShort !== label && (
          <code className="aas-id-short">{schema.idShort}</code>
        )}
        {unit && <span className="aas-unit">({unit})</span>}
      </label>

      <DescriptionText description={schema.description} schema={schema} path={path} />

      <div className="aas-range-fields">
        <div className="aas-range-min">
          <label className="aas-sublabel" htmlFor={`${path}.min`}>
            Minimum
          </label>
          <Controller
            name={`${path}.min`}
            control={control}
            defaultValue={schema.min ?? ''}
            rules={{
              required: required ? 'Minimum value is required' : false,
              validate: (value) => {
                // Integers and decimals digit by digit: wide integers differ
                // past 2^53. Doubles as the doubles they are written as.
                if ((compareEnds(valueType, value, maxValue) ?? 0) > 0) {
                  return 'Minimum must be less than or equal to maximum';
                }
                return true;
              },
            }}
            render={({ field, fieldState }) => (
              <>
                <input
                  {...field}
                  id={`${path}.min`}
                  type="number"
                  step={step}
                  placeholder="Min"
                  className={`aas-input ${fieldState.error ? 'aas-input-error' : ''}`}
                  onChange={(e) => {
                    const value = e.target.value;
                    field.onChange(value === '' ? '' : numberForForm(value));
                  }}
                />
                {fieldState.error && (
                  <span className="aas-error-message">
                    {fieldState.error.message}
                  </span>
                )}
              </>
            )}
          />
        </div>

        <span className="aas-range-separator">to</span>

        <div className="aas-range-max">
          <label className="aas-sublabel" htmlFor={`${path}.max`}>
            Maximum
          </label>
          <Controller
            name={`${path}.max`}
            control={control}
            defaultValue={schema.max ?? ''}
            rules={{
              required: required ? 'Maximum value is required' : false,
              validate: (value) => {
                if ((compareEnds(valueType, value, minValue) ?? 0) < 0) {
                  return 'Maximum must be greater than or equal to minimum';
                }
                return true;
              },
            }}
            render={({ field, fieldState }) => (
              <>
                <input
                  {...field}
                  id={`${path}.max`}
                  type="number"
                  step={step}
                  placeholder="Max"
                  className={`aas-input ${fieldState.error ? 'aas-input-error' : ''}`}
                  onChange={(e) => {
                    const value = e.target.value;
                    field.onChange(value === '' ? '' : numberForForm(value));
                  }}
                />
                {fieldState.error && (
                  <span className="aas-error-message">
                    {fieldState.error.message}
                  </span>
                )}
              </>
            )}
          />
        </div>
      </div>
    </div>
  );
};

export default RangeField;
