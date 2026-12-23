import { useEffect, useMemo, useRef } from 'react';
import { createPortal } from 'react-dom';
import ConceptLookup from '../../semantic/ConceptLookup';
import { useFormOptions } from '../AASRenderer/FormOptionsContext';
import './SemanticLookupModal.css';

interface SemanticLookupModalProps {
  onClose: () => void;
  onApply: (semanticId: string) => void;
  currentSemanticId?: string | null;
  /** The identifier the template or the opened file gave this element. */
  givenSemanticId?: string | null;
  elementType?: string | null;
  valueType?: string | null;
}

/**
 * The concept lookup of the Classic Editor. The browser's own dialog keeps the
 * focus inside, closes on Escape and returns the focus to the button.
 */
export function SemanticLookupModal({
  onClose,
  onApply,
  currentSemanticId,
  givenSemanticId,
  elementType,
  valueType,
}: SemanticLookupModalProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  const { templateFile } = useFormOptions();
  const project = useMemo(
    () => (templateFile ? { file: templateFile } : undefined),
    [templateFile]
  );
  const field = useMemo(() => ({ elementType, valueType }), [elementType, valueType]);
  useEffect(() => {
    const el = dialog.current!;
    const opener = document.activeElement;
    el.showModal();
    return () => {
      el.close();
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus();
    };
  }, []);
  // Outside the form, so that Enter in the search does not submit it.
  return createPortal(
    <dialog
      ref={dialog}
      className="semantic-dialog"
      aria-label="Semantic dictionary lookup"
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      // React passes events on to the form around this field, although it is not in the page there.
      onSubmit={(event) => event.stopPropagation()}
    >
      <header>
        <h2>Semantic dictionary lookup</h2>
        <button type="button" className="semantic-btn semantic-btn-ghost" onClick={onClose}>
          Close
        </button>
      </header>
      <ConceptLookup
        project={project}
        current={currentSemanticId}
        given={givenSemanticId}
        field={field}
        onApply={(identifier) => {
          onApply(identifier);
          onClose();
        }}
      />
    </dialog>,
    document.body
  );
}

export default SemanticLookupModal;
