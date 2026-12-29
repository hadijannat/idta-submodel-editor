/**
 * FileField component for rendering File elements.
 *
 * Allows users to specify file path/URL and content type.
 */

import React from 'react';
import { useFormContext, Controller, useWatch } from 'react-hook-form';
import { PackageFilesContext } from '../../hooks/usePackageFiles';
import { AttachmentChoice } from './AttachmentChoice';
import type { UIElementSchema } from '../../types/ui-schema';
import DescriptionText from './DescriptionText';

interface FileFieldProps {
  /** Form path for the file element */
  path: string;
  /** Element schema */
  schema: UIElementSchema;
  /** Display label */
  label: string;
  /** Whether the field is required */
  required: boolean;
}

/**
 * Common MIME types for suggestions.
 */
const COMMON_MIME_TYPES = [
  'application/pdf',
  'application/json',
  'application/xml',
  'image/png',
  'image/jpeg',
  'image/svg+xml',
  'text/plain',
  'text/csv',
  'application/octet-stream',
];

/**
 * Renders fields for File element (path/URL and content type).
 */
export const FileField: React.FC<FileFieldProps> = ({
  path,
  schema,
  label,
  required,
}) => {
  const { control, setValue } = useFormContext();
  const store = React.useContext(PackageFilesContext);
  const currentPath = useWatch({ control, name: path + '.value', defaultValue: schema.value ?? '' });
  const selected = store?.files.find(item => item.path === currentPath);
  const remove = React.useRef<HTMLButtonElement>(null);
  const focusNew = React.useRef(false);
  React.useLayoutEffect(() => {
    if (selected && focusNew.current) {
      focusNew.current = false;
      remove.current?.focus();
    }
  }, [selected]);

  return (
    <div className="aas-field aas-field-file">
      <label className="aas-label">
        <span className="aas-label-text">{label}</span>
        {required && <span className="aas-required">*</span>}
        {schema.idShort && schema.idShort !== label && (
          <code className="aas-id-short">{schema.idShort}</code>
        )}
      </label>

      <DescriptionText description={schema.description} schema={schema} path={path} />

      <div className="aas-file-fields">
        <div className="aas-file-path">
          <label className="aas-sublabel" htmlFor={`${path}.value`}>
            File Path / URL
          </label>
          <Controller
            name={`${path}.value`}
            control={control}
            defaultValue={schema.value ?? ''}
            rules={{
              required: required ? 'File path is required' : false,
            }}
            render={({ field, fieldState }) => (
              <>
                <input
                  {...field}
                  value={field.value ?? ''}
                  readOnly={!!selected}
                  id={`${path}.value`}
                  type="text"
                  placeholder="e.g., /files/document.pdf or https://..."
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
        </div>

        <div className="aas-file-content-type">
          <label className="aas-sublabel" htmlFor={`${path}.contentType`}>
            Content Type
          </label>
          <Controller
            name={`${path}.contentType`}
            control={control}
            defaultValue={schema.contentType ?? ''}
            render={({ field }) => (
              <>
                <input
                  {...field}
                  value={field.value ?? ''}
                  readOnly={!!selected}
                  id={`${path}.contentType`}
                  type="text"
                  list={`${path}-mime-types`}
                  placeholder="e.g., application/pdf"
                  className="aas-input"
                />
                <datalist id={`${path}-mime-types`}>
                  {COMMON_MIME_TYPES.map((type) => (
                    <option key={type} value={type} />
                  ))}
                </datalist>
              </>
            )}
          />
        </div>
      </div>

      {store && (
        selected ? (
          <div className="classic-file-entry">
            <span role="status">{selected.file.name} selected · {Math.ceil(selected.file.size / 1024)} KiB</span>
            <button ref={remove} type="button" className="btn btn-secondary" aria-label={'Remove attachment for ' + label}
              onClick={() => store.remove(selected.path)}>Remove attachment</button>
          </div>
        ) : (
          <AttachmentChoice label={label} path={path} store={store} onAttach={item => {
            focusNew.current = true;
            setValue(path + '.value', item.path, { shouldDirty: true, shouldValidate: true });
            setValue(path + '.contentType', item.contentType, { shouldDirty: true, shouldValidate: true });
          }} />
        )
      )}
      <p className="aas-help-text">
        Specify the path or URL to the file and its MIME content type.
        {store && ' Attach up to 8 MiB per file and 20 MiB in total. Drafts save the path only.'}
      </p>
    </div>
  );
};

export default FileField;
