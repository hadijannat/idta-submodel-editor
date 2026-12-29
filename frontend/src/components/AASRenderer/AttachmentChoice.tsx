// SPDX-License-Identifier: MPL-2.0
import { useId, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useFormContext } from 'react-hook-form';
import type { PackageFiles } from '../../hooks/usePackageFiles';
import { FilePicker } from '../PackageFiles';
import './AttachmentChoice.css';

type Proposal = ReturnType<PackageFiles['propose']>;
type Reference = Pick<Proposal, 'path' | 'contentType'>;
interface Pending {
  original: Reference;
  proposal: Proposal;
  file: File;
}

interface Props {
  label: string;
  path: string;
  store: PackageFiles;
  onAttach: (reference: Reference) => void;
}

function ReferenceDetails({ title, reference }: { title: string; reference: Reference }) {
  return (
    <div>
      <h3>{title}</h3>
      <dl>
        <dt>Path or URL</dt>
        <dd><bdi dir="ltr">{reference.path || 'Unspecified'}</bdi></dd>
        <dt>Content type</dt>
        <dd><bdi dir="ltr">{reference.contentType || 'Unspecified'}</bdi></dd>
      </dl>
    </div>
  );
}

function Review({ label, item, onAccept, onCancel }: {
  label: string;
  item: Pending;
  onAccept: () => void;
  onCancel: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const title = useId();
  const advice = useId();
  useLayoutEffect(() => {
    const node = dialog.current!;
    const opener = document.activeElement;
    node.showModal();
    return () => {
      if (node.open) node.close();
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus();
    };
  }, []);
  return createPortal(
    <dialog ref={dialog} className="attachment-choice" aria-labelledby={title} aria-describedby={advice}
      onCancel={event => {
        if (event.target !== event.currentTarget) return;
        event.preventDefault();
        onCancel();
      }}>
      <h2 id={title}>Change the file reference for {label}?</h2>
      <p><bdi>{item.file.name}</bdi> · {item.file.size.toLocaleString()} bytes</p>
      <div className="attachment-comparison">
        <ReferenceDetails title="Current reference" reference={item.original} />
        <ReferenceDetails title="Proposed reference" reference={item.proposal} />
      </div>
      <p id={advice}>
        This changes only this field. Check that the selected file belongs here.
        Other references and the source template stay unchanged. Verify the AASX before sharing.
      </p>
      <div className="attachment-actions">
        <button type="button" onClick={onCancel}>Keep current reference</button>
        <button type="button" onClick={() => {
          // Release the native modal before React replaces the file input.
          // WebKit can otherwise leave the new focus target inert.
          dialog.current?.close();
          onAccept();
        }}>Use new reference</button>
      </div>
    </dialog>,
    document.body,
  );
}

/** A file handle is staged only after the user accepts every changed reference. */
export function AttachmentChoice({ label, path, store, onAttach }: Props) {
  const { getValues, watch } = useFormContext();
  const { files, propose } = store;
  const [pending, setPending] = useState<Pending | null>(null);
  const [error, setError] = useState('');
  useLayoutEffect(() => {
    if (!pending) return;
    const subscription = watch(() => setPending(null));
    return () => subscription.unsubscribe();
  }, [pending, watch]);
  useLayoutEffect(() => {
    setPending(null);
    setError('');
  }, [files, path, propose]);
  function current(): Reference {
    return {
      path: getValues(path + '.value') ?? '',
      contentType: getValues(path + '.contentType') ?? '',
    };
  }
  function select(file: File) {
    setPending(null);
    setError('');
    const original = current();
    const proposal = propose(file, original);
    if ((original.path && original.path !== proposal.path)
      || (original.contentType && original.contentType !== proposal.contentType)) {
      if (typeof HTMLDialogElement === 'undefined' || !HTMLDialogElement.prototype.showModal) {
        throw new Error('Use a browser supporting dialogs to review the changed reference.');
      }
      setPending({ original, proposal, file });
    } else {
      onAttach(proposal.attach());
    }
  }
  function confirm() {
    if (!pending) return;
    setPending(null);
    const before = current();
    if (before.path !== pending.original.path || before.contentType !== pending.original.contentType) {
      setError('The reference changed. Choose the file again.');
      return;
    }
    try {
      onAttach(pending.proposal.attach());
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Choose the file again.');
    }
  }
  return (
    <>
      <FilePicker label={'Attach a file for ' + label} select={select} />
      {error && <span className="aas-error-message" role="alert">{error}</span>}
      {pending && <Review label={label} item={pending} onAccept={confirm} onCancel={() => setPending(null)} />}
    </>
  );
}
