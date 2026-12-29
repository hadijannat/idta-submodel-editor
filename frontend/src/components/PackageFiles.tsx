// SPDX-License-Identifier: MPL-2.0
import { useId, useState } from 'react';
import { attachmentTypes, sourceFileChoice, type PackageFiles } from '../hooks/usePackageFiles';
import type { SubmodelUISchema } from '../types/ui-schema';

export function FilePicker({ label, select, accept = attachmentTypes }: {
  label: string;
  select: (file: File) => void;
  accept?: string;
}) {
  const [error, setError] = useState('');
  const id = useId();
  return (
    <div className="classic-file-picker">
      <label className="aas-sublabel" htmlFor={id}>{label}</label>
      <input type="file" id={id} accept={accept}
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

const reasons = {
  path: 'Choose a simple absolute package path, such as /aasx/files/spec.pdf.',
  extension: 'This extension is unsupported. Use a supported file format and matching reference.',
  media: 'The declared media type cannot be supplied at this path. Check the type and extension.',
  alias: 'This name overlaps another package path. Give each distinct file a unique name.',
  conflict: 'One path has conflicting media types. Reconcile all references to this file.',
};

type FileIssue = NonNullable<SubmodelUISchema['fileIssues']>[number];

function SourceAction({ issue, existing, store }: {
  issue: FileIssue;
  existing: string[];
  store: PackageFiles;
}) {
  const { path, expectedTypes, storedType } = issue;
  if (storedType) {
    return <p>The package stores {storedType}. Check the reference in the file field or source template.</p>;
  }
  if (store.files.some(item => item.path === path)) {
    return <span>File selected. Verify the edited package to check its contents.</span>;
  }
  const choice = sourceFileChoice(issue, existing);
  if ('block' in choice) {
    return <p>{reasons[choice.block]} Edit the field if available, or ask the template owner.</p>;
  }
  if (issue.fromEditedSubmodel) {
    return <p>Check current references before selecting a file. The edited form may no longer use this path.</p>;
  }
  return <FilePicker label={'Supply ' + path.split('/').pop()} accept={choice.accept}
    select={file => store.stage(file, { path, contentType: expectedTypes[0], source: true })} />;
}

function ThumbnailReview({ proposal, accepted, decide }: {
  proposal: NonNullable<SubmodelUISchema['thumbnailProposal']>;
  accepted: boolean;
  decide: (accepted: boolean) => void;
}) {
  return (
    <>
      <p>The existing thumbnail passed verification as {proposal.storedType} ({proposal.bytes} bytes).
        The exported model can use that type. The original template and image bytes stay unchanged.</p>
      <details>
        <summary>Thumbnail SHA-256</summary>
        <code>{proposal.sha256}</code>
      </details>
      <label>
        <input type="checkbox" checked={accepted} onChange={event => decide(event.target.checked)} />
        Use {proposal.storedType} for this thumbnail in exports from this template version.
      </label>
    </>
  );
}

export function PackageFilesPanel({ schema, store, thumbnailDecision, onThumbnailChange }: {
  schema: SubmodelUISchema;
  store: PackageFiles;
  thumbnailDecision?: unknown;
  onThumbnailChange: (digest: string | undefined) => void;
}) {
  const source = schema.fileIssues ?? [];
  const { result, inspect } = store.review;
  const fixed = source.filter(issue => !issue.fromEditedSubmodel);
  const known = new Set(fixed.map(issue => issue.path));
  const issues = result.state === 'ready'
    ? [...fixed, ...result.issues.filter(issue => !known.has(issue.path))]
    : source;
  const reviewable = source.some(issue => issue.fromEditedSubmodel);
  const { templateSha256: digest, thumbnailProposal: proposal } = schema;
  const available = !!digest && proposal && !schema.incompleteSource && issues.some(issue =>
    issue.path === proposal.path && issue.storedType === proposal.storedType
  );
  const stale = thumbnailDecision != null && (!available || thumbnailDecision !== digest);
  if (!source.length && !store.files.length && !stale) return null;
  const bytes = store.files.reduce((sum, item) => sum + item.file.size, 0);
  return (
    <section className="classic-package-files" aria-labelledby="selected-parts">
      <h3 id="selected-parts">Package files</h3>
      {stale && (
        <div role="alert" className="classic-file-entry">
          <p>The old thumbnail decision is invalid for this source. Clear it before exporting.</p>
          <button type="button" className="btn btn-secondary" onClick={() => onThumbnailChange(undefined)}>
            Clear thumbnail decision
          </button>
        </div>
      )}
      <p role="status">{store.files.length} selected · {Math.ceil(bytes / 1024)} KiB</p>
      <p>These files are sent only for AASX verification and download. Drafts keep paths only.
        Select files again after reopening or switching revisions.</p>
      {store.files.map(item => (
        <div key={item.path} className="classic-file-entry">
          <strong>{item.file.name}</strong>
          <code>{item.path}</code>
          {result.state === 'ready' && !result.issues.some(issue =>
            issue.path === item.path && !issue.storedType &&
            (!issue.expectedTypes.length || issue.expectedTypes.includes(item.contentType))
          ) && (
            <p role="alert">This selection no longer matches an unresolved reference. Remove it before export.</p>
          )}
          <button type="button" className="btn btn-secondary" aria-label={'Remove selected file ' + item.path}
            onClick={() => store.remove(item.path)}>Remove selected file</button>
        </div>
      ))}
      {reviewable && (
        <div className="classic-file-entry">
          <button type="button" className="btn btn-secondary" disabled={result.state === 'checking'}
            onClick={inspect}>Check current references</button>
          <p>This sends the form without selected files. Verify the package separately to check file contents.</p>
          {result.state === 'checking' && <p role="status">Checking this version…</p>}
          {result.state === 'error' && <p role="alert">{result.message}</p>}
          {result.state === 'changed' && <p role="status">The form changed. Check the references again.</p>}
          {result.state === 'ready' && (
            <p role="status">{result.issues.length
              ? 'Unresolved references before adding selected files · ' + result.issues.length
              : 'No unresolved file references in the edited form.'}</p>
          )}
        </div>
      )}
      {!!issues.length && (
        <details open>
          <summary>{result.state === 'ready' ? 'File review' : 'Source file issues'} ({issues.length})</summary>
          {result.state !== 'ready' && <p>These references came from the original template.</p>}
          {issues.map(issue => (
            <div className="classic-file-entry" key={issue.path}>
              <code>{issue.path}</code>
              {issue.referenceCount !== undefined && issue.referenceCount > 1 && (
                <span>This file supplies all {issue.referenceCount} references to this path.</span>
              )}
              {!!issue.expectedTypes.length && (
                <span>Declared type · <code>{issue.expectedTypes.join(', ')}</code></span>
              )}
              {available && !stale && proposal.path === issue.path ? (
                <ThumbnailReview
                  proposal={proposal}
                  accepted={thumbnailDecision === digest}
                  decide={accept => onThumbnailChange(accept ? digest : undefined)}
                />
              ) : <SourceAction issue={issue} existing={schema.supplementaryFiles} store={store} />}
            </div>
          ))}
        </details>
      )}
    </section>
  );
}
