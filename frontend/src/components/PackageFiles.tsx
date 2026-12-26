// SPDX-License-Identifier: MPL-2.0
import { useId, useState } from 'react';
import { attachmentTypes, type PackageFiles } from '../hooks/usePackageFiles';
import type { SubmodelUISchema } from '../types/ui-schema';

export function FilePicker({ label, select }: { label: string; select: (file: File) => void }) {
  const [error, setError] = useState('');
  const id = useId();
  return (
    <div className="classic-file-picker">
      <label className="aas-sublabel" htmlFor={id}>{label}</label>
      <input type="file" id={id} accept={attachmentTypes}
        aria-describedby={error ? id + '-error' : undefined}
        onChange={event => {
          const file = event.target.files?.[0];
          event.target.value = '';
          if (!file) return;
          try {
            select(file);
            setError('');
          } catch (reason) {
            setError(reason instanceof Error ? reason.message : 'Select the file again.');
          }
        }} />
      {error && <span className="aas-error-message" role="alert" id={id + '-error'}>{error}</span>}
    </div>
  );
}

export function PackageFilesPanel({ schema, store }: {
  schema: SubmodelUISchema;
  store: PackageFiles;
}) {
  const issues = schema.fileIssues ?? [];
  if (!issues.length && !store.files.length) return null;
  const bytes = store.files.reduce((sum, item) => sum + item.file.size, 0);
  return (
    <section className="classic-package-files" aria-labelledby="selected-parts">
      <h3 id="selected-parts">Package files</h3>
      <p role="status">{store.files.length} selected · {Math.ceil(bytes / 1024)} KiB</p>
      <p>These files are sent only for AASX verification and download. Drafts keep paths only.
        Select files again after reopening or switching revisions.</p>
      {store.files.map(item => (
        <div key={item.path} className="classic-file-entry">
          <strong>{item.file.name}</strong>
          <code>{item.path}</code>
          <button type="button" className="btn btn-secondary" aria-label={'Remove selected file ' + item.path}
            onClick={() => store.remove(item.path)}>Remove file</button>
        </div>
      ))}
      {!!issues.length && (
        <details open>
          <summary>Source file issues ({issues.length})</summary>
          <p>These references came from the original template. Verify the edited package to check the current paths.</p>
          {issues.map(issue => (
            <div className="classic-file-entry" key={issue.path}>
              <code>{issue.path}</code>
              {issue.storedType ? (
                <p>The stored file is {issue.storedType}. Check the type in the file field.</p>
              ) : store.files.some(item => item.path === issue.path) ? (
                <span>File selected</span>
              ) : issue.path.startsWith('/') && issue.expectedTypes.length <= 1 ? (
                <FilePicker label={'Supply ' + issue.path.split('/').pop()} select={file =>
                  store.stage(file, { path: issue.path, contentType: issue.expectedTypes[0], source: true })
                } />
              ) : (
                <p>Correct this path or conflicting media types in the source or file field.</p>
              )}
            </div>
          ))}
        </details>
      )}
    </section>
  );
}
